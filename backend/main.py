import base64
import csv
import hashlib
import json
import logging
import os
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s [BinAI API] %(message)s')
logger = logging.getLogger('bin_ai')
app = FastAPI(title='BWA Bin AI Debug POC')
app.add_middleware(CORSMiddleware, allow_origin_regex=r'chrome-extension://[a-p]{32}', allow_methods=['GET','POST','OPTIONS'], allow_headers=['Content-Type'])
MODEL=os.getenv('LM_STUDIO_MODEL','qwen/qwen3-vl-30b')
ENDPOINT=os.getenv('LM_STUDIO_URL','http://127.0.0.1:1234/v1/chat/completions')
CSV_PATH=Path(__file__).with_name('bin_results.csv')
HEADERS=['event_id','image_hash','image_url','status','confidence','reason','timestamp_utc']
ALLOWED={'bwa.stage.3rdeyecam.com','sso-stage-primalgen.s3-accelerate.amazonaws.com'}
LOCK=threading.Lock()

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

def rows():
    if not CSV_PATH.exists():return []
    with CSV_PATH.open(newline='',encoding='utf-8') as f:return list(csv.DictReader(f))

def write(row):
    with CSV_PATH.open('a',newline='',encoding='utf-8') as f:
        writer=csv.DictWriter(f,fieldnames=HEADERS)
        if f.tell()==0:writer.writeheader()
        writer.writerow(row)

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
    with LOCK:
        saved=rows()
        existing=next((r for r in saved if r.get('event_id', r.get('card_id'))==card and r['image_hash']==digest),None)
        cached=next((r for r in saved if r['image_hash']==digest),None)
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
    record={'event_id':card,'image_hash':digest,'image_url':req.image_url,'status':status,'confidence':confidence,'reason':reason,'timestamp_utc':datetime.now(timezone.utc).isoformat()}
    with LOCK:
        if not any(r.get('event_id', r.get('card_id'))==card and r['image_hash']==digest for r in rows()):
            write(record)
            logger.info('CSV SAVED card=%s status=%s',card,status)
    return {'card_id':card,'status':status,'cached':bool(cached)}
