const ALLOWED=new Set(['https://bwa.stage.3rdeyecam.com','https://sso-stage-primalgen.s3-accelerate.amazonaws.com']);
const API='http://127.0.0.1:8000/analyze';
function log(...args){console.info('[BinAI background]',...args);}
async function analyze(job){
 const url=new URL(job.image_url);log('RECEIVED',job.card_id,url.origin);
 if(!ALLOWED.has(url.origin))throw Error('Image origin not allowed: '+url.origin);
 const image=await fetch(url.href,{credentials:url.origin==='https://bwa.stage.3rdeyecam.com'?'include':'omit'});
 log('IMAGE FETCH',image.status,url.hostname);
 if(!image.ok)throw Error('Image fetch HTTP '+image.status);
 const mime=(image.headers.get('content-type')||'').split(';')[0].toLowerCase();
 if(!['image/jpeg','image/png','image/webp'].includes(mime))throw Error('Unsupported MIME '+mime);
 const blob=await image.blob();log('IMAGE BYTES',blob.size);
 if(!blob.size||blob.size>8*1024*1024)throw Error('Invalid image size');
 const bytes=new Uint8Array(await blob.arrayBuffer());let binary='';
 for(let i=0;i<bytes.length;i+=8192)binary+=String.fromCharCode(...bytes.subarray(i,i+8192));
 log('POST /analyze',job.card_id);
 const response=await fetch(API,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({card_id:job.card_id,image_url:job.image_url,image_base64:btoa(binary),mime_type:mime})});
 const body=await response.json();log('BACKEND RESPONSE',response.status,body.status||body.detail||'');
 if(!response.ok)throw Error('Backend HTTP '+response.status+': '+(typeof body.detail==='string'?body.detail:JSON.stringify(body.detail)));
 return body;
}
chrome.runtime.onMessage.addListener((msg,sender,reply)=>{
 if(msg?.type!=='ANALYZE_IMAGE')return false;
 if(!sender.tab?.url?.startsWith('https://bwa.stage.3rdeyecam.com/')){reply({ok:false,error:'Unexpected sender tab'});return false;}
 analyze(msg).then(r=>reply({ok:true,...r})).catch(e=>{console.error('[BinAI background] ERROR',e);reply({ok:false,error:e.message||String(e)});});
 return true;
});
