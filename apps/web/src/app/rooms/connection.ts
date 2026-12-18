import {clockMs} from './sync';

export type SyncMetrics={corrections:number;maxDriftMs:number};
type Frame={version:number;type:string;echo?:number;server_at_ms?:number;delivery?:number};
const terminal=new Set([1008,1009,4401,4404]);

export function connectRoom(id:string,port:number|null,callbacks:{
  socket:(socket:WebSocket|null)=>void;
  frame:(frame:Frame)=>boolean;
  offset:(milliseconds:number)=>void;
  state:(status:string,detail?:string)=>void;
  reset:()=>void;
  metrics:()=>SyncMetrics;
}):()=>void{
  const target=new URL('/api/v1/rooms/'+id+'/socket',window.location.href);
  target.protocol=window.location.protocol==='https:'?'wss:':'ws:';
  if(port!==null)target.port=String(port);
  let disposed=false;
  let current:WebSocket|null=null;
  let retry=0;
  let timer:number|undefined;
  let heartbeat:number|undefined;
  let watchdog:number|undefined;
  let recovered=false;

  function clear(){
    window.clearTimeout(timer);
    window.clearInterval(heartbeat);
    window.clearInterval(watchdog);
  }

  function open(){
    if(disposed)return;
    callbacks.state(retry?'Reconnecting…':'Connecting…');
    const socket=new WebSocket(target);
    current=socket;
    let sent=0;
    let bestRtt=Infinity;
    let lastReply=clockMs();
    let lastDelivery=0;
    let opened=false;
    let ready=false;
    let clockReady=false;
    let snapshotReady=false;
    const valid=()=>!disposed&&current===socket;

    function ping(){
      if(!valid()||socket.readyState!==WebSocket.OPEN)return;
      sent=Math.round(clockMs());
      const metric=callbacks.metrics();
      socket.send(JSON.stringify({version:1,type:'ping',echo:sent,refresh:true,
        drift_ms:metric.maxDriftMs,corrections:metric.corrections}));
    }

    function connected(){
      if(!ready&&clockReady&&snapshotReady){
        ready=true;
        retry=0;
        callbacks.socket(socket);
        callbacks.state('Connected',recovered?'Room state restored.':undefined);
      }
    }

    socket.onopen=()=>{if(valid()){opened=true;lastReply=clockMs();ping();}};
    heartbeat=window.setInterval(ping,15000);
    watchdog=window.setInterval(()=>{
      if(valid()&&clockMs()-lastReply>(ready?38000:12000))socket.close(4000);
    },1000);
    socket.onmessage=event=>{
      if(!valid())return;
      try{
        const frame=JSON.parse(event.data) as Frame;
        if(frame.version!==1)return;
        if(frame.type==='pong'){
          const received=clockMs();
          const rtt=received-sent;
          if(frame.echo===sent&&typeof frame.server_at_ms==='number'&&Number.isSafeInteger(frame.server_at_ms)&&rtt>=0){
            lastReply=received;
            if(rtt<=bestRtt+50){
              bestRtt=Math.min(bestRtt,rtt);
              callbacks.offset(frame.server_at_ms-(sent+rtt/2));
              clockReady=true;
              connected();
            }
          }
          return;
        }
        if(frame.type==='snapshot'){
          const delivery=frame.delivery;
          if(typeof delivery!=='number'||!Number.isSafeInteger(delivery)||delivery<=lastDelivery)return;
          if(!callbacks.frame(frame))return;
          if(ready&&delivery!==lastDelivery+1)callbacks.state('Connected','Missed updates recovered from the room snapshot.');
          lastDelivery=delivery;
          snapshotReady=true;
          connected();
        }else callbacks.frame(frame);
      }catch{/* Reject invalid frames without changing room state. */}
    };
    socket.onclose=event=>{
      if(!valid())return;
      clear();
      current=null;
      callbacks.socket(null);
      callbacks.reset();
      recovered=true;
      if(terminal.has(event.code)){
        callbacks.state('Disconnected',event.code===4401?'Sign in again to rejoin.':'Room access ended.');
        return;
      }
      callbacks.state('Reconnecting…','Playback is paused while the connection is restored.');
      void (async()=>{
        // Browsers hide pre-upgrade close codes. Check authorization separately before retrying.
        if(!opened){
          try{
            const response=await fetch('/room-api/'+id+'/status',{cache:'no-store',signal:AbortSignal.timeout(2000)});
            if(disposed)return;
            if([401,403,404].includes(response.status)){
              callbacks.state('Disconnected',response.status===401?'Sign in again to rejoin.':'Room access ended.');
              return;
            }
          }catch{/* A missing API is retryable. */}
        }
        if(disposed)return;
        if(retry>=8){callbacks.state('Disconnected','Automatic retry limit reached.');return;}
        const delay=Math.min(8000,500*2**retry)*(0.8+Math.random()*0.2);
        retry+=1;
        timer=window.setTimeout(open,delay);
      })();
    };
  }

  const offline=()=>{current?.close(4000);};
  window.addEventListener('offline',offline);
  open();
  return ()=>{
    window.removeEventListener('offline',offline);
    disposed=true;
    clear();
    if(current){current.onopen=null;current.onmessage=null;current.onclose=null;current.close();}
    callbacks.socket(null);
  };
}
