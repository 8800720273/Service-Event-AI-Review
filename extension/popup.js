const status=document.getElementById('status'), logs=document.getElementById('logs');
async function command(action){
 try{
  const [tab]=await chrome.tabs.query({active:true,currentWindow:true});
  if(!tab?.id || new URL(tab.url||'about:blank').hostname!=='bwa.stage.3rdeyecam.com')throw Error('Select the BWA STAGE browser tab first.');
  const r=await chrome.tabs.sendMessage(tab.id,{action});
  if(!r)throw Error('No content script. Reload BWA STAGE after installing the extension.');
  status.textContent=`${r.active?'Running':'Stopped'} | Found ${r.found} | Queued ${r.queued} | Success ${r.completed} | Failed ${r.failed}`+(r.error?'\n'+r.error:'');
  logs.textContent=(r.logs||[]).slice(-8).join('\n')||'No logs yet.';
  if(action==='START_REVIEW'&&r.active)setTimeout(()=>window.close(),350);
 }catch(e){status.textContent=e.message;console.error('[BinAI popup]',e);}
}
for(const [id,action] of [['start','START_REVIEW'],['stop','STOP_REVIEW'],['refresh','STATUS']])document.getElementById(id).addEventListener('click',()=>command(action));
command('STATUS');
