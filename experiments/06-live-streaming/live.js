"use strict";
const $=id=>document.getElementById(id),video=document.querySelector('video');
let nativeFailed=false;
let session="",hls=null,edge=0,info=null,retries=0,playingAt=0,attached=0,last=0,progress=0;
function log(id,msg){
 const el=$(id);
 el.textContent=(new Date().toISOString().slice(11,19)+"  "+msg+"\n"+el.textContent).split("\n").slice(0,30).join("\n");
}
new PerformanceObserver(list=>{
 for(const x of list.getEntries()) if(x.name.includes('/media/')) log('requests',x.name.split('/').pop()+'  '+Math.round(x.duration)+' ms');
}).observe({type:'resource',buffered:true});
for(const e of ['playing','waiting','pause','seeking','ended','stalled','error']){
 video.addEventListener(e,()=>{
 log('events',e);
 if(e==='playing'&&!playingAt)playingAt=performance.now();
 if(e==='error'){
   $('error').textContent='Media error. Checking the stream…';
   if(session&&!hls&&window.Hls?.isSupported()){
    nativeFailed=true;
    log('events','native failed, switching to HLS.js');
    reset();
   }
 }
 });
}
function reset(){
 if(hls)hls.destroy();
 hls=null;session="";edge=0;video.pause();video.removeAttribute('src');video.load();
}
function prefersNative(){
 return !nativeFailed && video.canPlayType('application/vnd.apple.mpegurl') &&
   (location.search==='?native'||!window.Hls||!Hls.isSupported());
}
function attach(id){
 reset();session=id;attached=progress=performance.now();playingAt=0;
 const src='/media/'+id+'/live.m3u8';
 log('events','attach '+id.slice(0,6));
 const play=()=>video.play().catch(e=>log('events',e.name));
 if(prefersNative()){
 $('engine').textContent="Native HLS";video.src=src;play();return;
 }
 if(!window.Hls||Hls.version!=='1.6.13'||!Hls.isSupported()){
 $('error').textContent='Install pinned HLS.js or try /?native on an HLS browser.';return;
 }
 $('engine').textContent="HLS.js "+Hls.version;
 hls=new Hls({liveSyncDurationCount:3,lowLatencyMode:false,backBufferLength:12});
 hls.on(Hls.Events.LEVEL_UPDATED,(_,data)=>{edge=data.details.edge;});
 hls.on(Hls.Events.ERROR,(_,data)=>{
 log('events',data.details);if(data.fatal)$('error').textContent=data.details;
 });
 hls.on(Hls.Events.MANIFEST_PARSED,play);
 hls.attachMedia(video);hls.loadSource(src);
}
function metrics(){
 const ranges=r=>Array.from({length:r.length},(_,i)=>[r.start(i),r.end(i)]);
 const seek=ranges(video.seekable),end=edge||seek.at(-1)?.[1]||0;
 return {position:video.currentTime,edge:end,gap:end?end-video.currentTime:null,buffer:ranges(video.buffered)};
}
$('go').onclick=()=>{
 const end=metrics().edge;
 if(!end&&session&&!hls){attach(session);log('events','Go Live · reload');return;}
 if(end>0){video.currentTime=Math.max(0,end-3);video.play().catch(e=>log('events',e.name));log('events','Go Live');}
};
for(const action of ['start','restart','stop'])$(action).onclick=async()=>{
 try{
 const r=await fetch('/control/'+action,{method:'POST',headers:{'X-Live':'1'}});
 if(!r.ok)throw Error(action+' HTTP '+r.status);
 $('error').textContent='';
 }catch(e){$('error').textContent=e.message;}
};
async function poll(){
 try{
 const d=info=await (await fetch('/diagnostics',{cache:'no-store'})).json();
 const row=d.history.at(-1),online=d.state==='online';
 $('status').textContent=online?'● LIVE':d.state.toUpperCase();
 $('status').classList.toggle('on',online);
 $('start').disabled=online||d.state==='starting';
 $('go').disabled=!online;
 if(!online&&session){reset();log('events','offline');}
 if(d.state==='failed')$('error').textContent='Feed interrupted. Restart the publisher.';
 if(online&&session!==d.session&&(!prefersNative()||row.segments>=3)){if(attached){retries++;log('events','new session');}$('error').textContent='';attach(d.session);}
 const m=metrics();
 if(m.position!==last){progress=performance.now();last=m.position;}
 if(online&&session&&performance.now()-progress>12000&&(!video.paused||video.error||!playingAt)){
 retries++;log('events','retry '+retries);attach(d.session);
 }
 const sec=n=>n.toFixed(2)+' s';
 $('player').textContent=online?(video.paused?'Paused':'Playing'):'Idle';
 const rows={'Publisher':d.workers.publisher?.exit===null?'Running':d.state,'Uptime':sec(d.uptime),'RTMP':d.port?'127.0.0.1:'+d.port:'—','Session':d.session.slice(0,8),'Position':sec(m.position),'Live edge':m.edge?sec(m.edge):'—','Behind edge':m.edge?sec(m.gap):'—','Buffered':m.buffer.map(([a,b])=>a.toFixed(1)+'–'+b.toFixed(1)).join(', ' )||'—','Sequence':row?.sequence,'Window':row?.segments,'Latest':row?.latest,'Retained':d.retained+' · '+(d.bytes/1e6).toFixed(2)+' MB','Retries':retries};
 $('stats').replaceChildren(...Object.entries(rows).flatMap(([k,v])=>['dt','dd'].map((tag,i)=>{const x=document.createElement(tag);x.textContent=i?(v??'—'):k;return x;})));
 $('history').textContent='SEQ    COUNT    NEWEST\n'+d.history.slice(-7).reverse().map(r=>String(r.sequence).padEnd(7)+String(r.segments).padEnd(9)+r.latest).join('\n');
 $('logs').textContent=JSON.stringify(d.workers)+'\n'+d.logs.join('\n');
 }catch(e){$('error').textContent=e.message;}
 setTimeout(poll,500);
}
const script=document.createElement('script');script.src='/hls.min.js';script.onload=script.onerror=poll;document.head.append(script);
