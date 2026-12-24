import base64
import hashlib
import json
import logging
import os
import re
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx
import mysql.connector
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s [BinAI API] %(message)s')
logger = logging.getLogger('bin_ai')
app = FastAPI(title='BWA Bin AI Debug POC')
app.add_middleware(CORSMiddleware, allow_origin_regex=r'chrome-extension://[a-p]{32}', allow_methods=['GET','POST','OPTIONS'], allow_headers=['Content-Type'])
MODEL=os.getenv('LM_STUDIO_MODEL','qwen/qwen3-vl-30b')
ENDPOINT=os.getenv('LM_STUDIO_URL','http://127.0.0.1:1234/v1/chat/completions')
DB_CONFIG={
    'host':os.getenv('MYSQL_HOST','127.0.0.1'),
    'port':int(os.getenv('MYSQL_PORT','3306')),
    'user':os.getenv('MYSQL_USER'),
    'password':os.getenv('MYSQL_PASSWORD'),
    'database':os.getenv('MYSQL_DATABASE'),
    'connection_timeout':10,
    'charset':'utf8mb4',
    'use_unicode':True,
}
ALLOWED={'bwa.stage.3rdeyecam.com','sso-stage-primalgen.s3-accelerate.amazonaws.com'}

class ImageInput(BaseModel):
    card_id: str = ''
    image_url: str
    image_base64: str
    mime_type: str

@app.middleware('http')
async def trace_requests(request:Request, call_next):
    start=time.perf_counter()
    logger.info('INBOUND %s %s origin=%s',request.method,request.url.path,request.headers.get('origin','-'))
    try:
        response=await call_next(request)
        logger.info('OUTBOUND %s %s status=%s duration_ms=%d',request.method,request.url.path,response.status_code,(time.perf_counter()-start)*1000)
        return response
    except Exception:
        logger.exception('UNHANDLED %s %s',request.method,request.url.path)
        raise

@contextmanager
def database_connection():
    missing=[name for name in ('user','password','database') if DB_CONFIG[name] is None]
    if missing:
        raise RuntimeError('Set MYSQL_USER, MYSQL_PASSWORD, and MYSQL_DATABASE before starting the backend.')
    conn=mysql.connector.connect(**DB_CONFIG)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def initialize_database():
    with database_connection() as conn, conn.cursor(dictionary=True) as cursor:
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS bin_results (
                id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
                event_id VARCHAR(100) NOT NULL,
                image_hash CHAR(64) NOT NULL,
                image_url TEXT NOT NULL,
                status ENUM('OVERLOADED','NOT_OVERLOADED','UNCERTAIN') NOT NULL,
                confidence DECIMAL(6,5) NOT NULL,
                reason VARCHAR(300) NOT NULL,
                timestamp_utc DATETIME(6) NOT NULL,
                PRIMARY KEY (id),
                UNIQUE KEY uq_bin_results_event_image (event_id,image_hash),
                KEY idx_bin_results_image_hash (image_hash)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        ''')

@app.get('/health')
def health():
    return {'ok':True,'model':MODEL}

@app.post('/analyze')
async def analyze(req:ImageInput):
    url=urlsplit(req.image_url)
    card=req.card_id[:100]
    logger.info('ANALYZE START card=%s image_host=%s mime=%s',card,url.hostname,req.mime_type)
    if url.scheme!='https' or url.hostname not in ALLOWED or url.port not in (None,443):
        logger.warning('REJECT card=%s reason=host',card)
        raise HTTPException(400,'Image URL host not allowed')
    if req.mime_type not in ('image/jpeg','image/png','image/webp'):
        logger.warning('REJECT card=%s reason=mime',card)
        raise HTTPException(400,'Unsupported MIME type')
    try:image=base64.b64decode(req.image_base64,validate=True)
    except Exception:
        logger.warning('REJECT card=%s reason=base64',card)
        raise HTTPException(400,'Invalid base64')
    if not 0<len(image)<=8*1024*1024:
        logger.warning('REJECT card=%s reason=image_size bytes=%d',card,len(image))
        raise HTTPException(400,'Image must be 1 byte to 8 MB')
    digest=hashlib.sha256(image).hexdigest()
    logger.info('IMAGE DECODED card=%s bytes=%d hash=%s',card,len(image),digest[:12])
    with database_connection() as conn, conn.cursor(dictionary=True) as cursor:
        cursor.execute(
            'SELECT status FROM bin_results WHERE event_id=%s AND image_hash=%s',
            (card,digest),
        )
        existing=cursor.fetchone()
        cursor.execute(
            'SELECT status,confidence,reason FROM bin_results WHERE image_hash=%s ORDER BY id LIMIT 1',
            (digest,),
        )
        cached=cursor.fetchone()
    if existing:
        logger.info('DUPLICATE CARD card=%s',card)
        return {'card_id':card,'status':existing['status'],'cached':True}
    if cached:
        status,confidence,reason=cached['status'],cached['confidence'],cached['reason']
        logger.info('CACHE HIT card=%s',card)
    else:
        prompt=('Classify the dumpster image. OVERLOADED means waste visibly extends above the top rim or spills out. '
                'If the bin contents or rim cannot be assessed, choose UNCERTAIN. Return ONLY a JSON object with '
                'status (OVERLOADED, NOT_OVERLOADED, UNCERTAIN), confidence (0 to 1), and reason (one sentence).')
        payload={'model':MODEL,'temperature':0,'max_tokens':250,'messages':[{'role':'user','content':[
            {'type':'text','text':prompt},{'type':'image_url','image_url':{'url':f'data:{req.mime_type};base64,{req.image_base64}'}}]}]}
        logger.info('LM STUDIO REQUEST card=%s model=%s',card,MODEL)
        try:
            async with httpx.AsyncClient(timeout=180) as client:
                response=await client.post(ENDPOINT,json=payload)
                response.raise_for_status()
            raw=response.json()['choices'][0]['message']['content']
            match=re.search(r'\{.*?\}',raw,re.S)
            if not match:raise ValueError('No JSON object in model output')
            obj=json.loads(match.group())
            status=obj['status'];confidence=float(obj['confidence']);reason=str(obj['reason'])[:300]
            if status not in ('OVERLOADED','NOT_OVERLOADED','UNCERTAIN') or not 0<=confidence<=1:raise ValueError('Invalid status or confidence')
        except (httpx.HTTPError,ValueError,KeyError,IndexError,TypeError) as exc:
            logger.exception('LM STUDIO FAILED card=%s',card)
            raise HTTPException(502,f'LM Studio classification failed: {exc}')
        logger.info('LM STUDIO RESULT card=%s status=%s confidence=%.2f',card,status,confidence)
    with database_connection() as conn, conn.cursor(dictionary=True) as cursor:
        cursor.execute(
            '''
            INSERT IGNORE INTO bin_results
                (event_id,image_hash,image_url,status,confidence,reason,timestamp_utc)
            VALUES (%s,%s,%s,%s,%s,%s,%s)
            ''',
            (
                card,digest,req.image_url,status,confidence,reason,
                datetime.now(timezone.utc).replace(tzinfo=None),
            ),
        )
        inserted=cursor.rowcount
        cursor.execute(
            'SELECT status FROM bin_results WHERE event_id=%s AND image_hash=%s',
            (card,digest),
        )
        saved=cursor.fetchone()
    if not saved:
        raise RuntimeError('Classification result was not persisted to MySQL.')
    if inserted:
        logger.info('DATABASE SAVED table=bin_results card=%s status=%s',card,status)
    else:
        logger.info('DUPLICATE CARD card=%s',card)
    return {'card_id':card,'status':saved['status'],'cached':bool(cached) or not inserted}

@app.on_event('startup')
def startup():
    initialize_database()
