(()=>{
 const SELECTOR='img[src*="sso-stage-primalgen"], img[src*="s3-accelerate.amazonaws.com"]';
 let active=false,observer=null,timer=null,found=0,queued=0,completed=0,failed=0,error='',generation=0,busy=false;
 const queue=[],seen=new Set(),logs=[];
 function log(...args){const text=args.map(x=>String(x)).join(' ');logs.push(new Date().toLocaleTimeString()+' '+text);if(logs.length>40)logs.shift();console.info('[BinAI]',...args);}
 const state=()=>({active,found,queued,completed,failed,error,logs});
 function reviewerVisible(){
  const body=document.body?.innerText||'';
  const title=body.includes('Service Events to Review') || (window !== window.top && document.querySelector(SELECTOR) !== null);
  const selected=[...document.querySelectorAll('select')].some(s=>(s.selectedOptions?.[0]?.textContent||'').includes('Overloaded Container'));
  // Dropdown text is not always included in innerText, so it is diagnostic only.
  log('Page check: title='+title,'overloadedSelect='+selected,'url='+location.href);
  return title;
 }
 function stop(reason=''){
  active=false;generation++;queue.length=0;clearTimeout(timer);observer?.disconnect();observer=null;
  document.removeEventListener('load',schedule,true);if(reason){error=reason;log('STOP',reason);}else log('STOP requested');
 }
 function scan(){
  if(!active)return;
  if(!reviewerVisible()){stop('Reviewer heading not found; stopped to avoid other screens.');return;}
  const imgs=[...document.querySelectorAll(SELECTOR)];found=imgs.length;
  log('SCAN matched='+imgs.length,'allImages='+document.images.length);
  for(const img of imgs){
   if(!img.complete || img.naturalWidth<150 || img.naturalHeight<120){log('SKIP not loaded/small',img.currentSrc?.slice(0,90));continue;}
   const url=img.currentSrc||img.src;
   if(!url?.startsWith('https://')){log('SKIP URL',url?.slice(0,90));continue;}
   const cardId=img.parentElement?.id||img.closest('td')?.querySelector('div[id]')?.id||'';
   const key=cardId+'|'+url;
   if(seen.has(key))continue;
   seen.add(key);queue.push({card_id:cardId,image_url:url,key});queued++;
   log('QUEUED card='+cardId,'host='+new URL(url).hostname);
  }
  drain();
 }
 function schedule(){clearTimeout(timer);timer=setTimeout(scan,500);}
 async function drain(){
  if(busy)return;busy=true;
  while(active&&queue.length){
   const item=queue.shift(),current=generation;
   try{
    log('SENDING',item.card_id);
    const r=await chrome.runtime.sendMessage({type:'ANALYZE_IMAGE',...item});
    if(!r?.ok)throw Error(r?.error||'No response from background worker');
    completed++;error='';log('SUCCESS',item.card_id,r.status,r.cached?'cached':'new');
   }catch(e){failed++;error=String(e.message||e);log('FAILED',item.card_id,error);seen.delete(item.key);}
   if(current!==generation)break;
  }
  busy=false;
 }
 function start(){
  log('START clicked');
  if(!reviewerVisible()){error='Open Service Events to Review first.';log('START rejected:',error);return state();}
  stop();error='';seen.clear();queued=completed=failed=0;active=true;
  observer=new MutationObserver(schedule);
  observer.observe(document.documentElement,{childList:true,subtree:true,attributes:true,attributeFilter:['src','srcset']});
  document.addEventListener('load',schedule,true);
  log('START accepted; scanning grid');scan();return state();
 }
 chrome.runtime.onMessage.addListener((msg,sender,reply)=>{
  if(msg?.action==='START_REVIEW')reply(start());
  else if(msg?.action==='STOP_REVIEW'){stop();reply(state());}
  else if(msg?.action==='STATUS')reply(state());
 });
 log('Content script loaded',location.href);
})();
