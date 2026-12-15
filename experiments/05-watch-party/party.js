"use strict";
const el = id => document.getElementById(id);
const video = document.querySelector("video");
const now = () => performance.now()/1000;
const show = (id, text) => { el(id).textContent = text; };
const ms = value => (value*1000).toFixed(1)+" ms";
let socket, session, state, clock, retry, watchdog, attempts=0, stopped=false;
let lastSeek=-Infinity, adjusting=false, waiting=true, blocked=false, pendingPlay=false;
let pendingCommand=null;
let dragging=false, lastAction="", joining=false;
const corrections=[];
const samples=[], probes=new Map();
video.volume=.12;

function log(type, data={}, direction="") {
  const item=document.createElement("li"), button=document.createElement("button");
  const stamp=document.createElement("time");
  stamp.textContent=new Date().toTimeString().slice(0,8);
  button.className="entry";
  button.append(stamp, direction+" "+type);
  // Credentials stay only in this page's session memory, never in the inspector.
  const safe=JSON.stringify(data,(key,value)=>key==="token"?undefined:value,2);
  button.onclick=()=>{
    document.querySelector(".entry[aria-pressed=true]")?.setAttribute("aria-pressed","false");
    button.setAttribute("aria-pressed","true");
    show("json",safe);
  };
  item.append(button);
  const list=el("events");
  list.prepend(item);
  if(list.children.length>80) list.lastChild.remove();
  if(el("json").textContent==="Select an event" || type==="playback.state") button.click();
}
el("clear").onclick=()=>{el("events").replaceChildren();show("json","Select an event");};

function media() {
  if (video.canPlayType("application/vnd.apple.mpegurl") && location.search!=="?engine=hlsjs") {
    show("engine","Native HLS");
    video.src="/index.m3u8";
  } else {
    const script=document.createElement("script");
    script.src="/hls.min.js";
    script.onerror=()=>show("error","Install the pinned HLS.js package.");
    script.onload=()=>{
      if(!window.Hls || Hls.version!=="1.6.13" || !Hls.isSupported()) {
        show("error","No supported HLS engine."); return;
      }
      show("engine","HLS.js "+Hls.version);
      const hls=new Hls({maxBufferLength:6,maxMaxBufferLength:8});
      hls.on(Hls.Events.ERROR,(_,d)=>{if(d.fatal) show("error","Media failed: "+d.details);});
      hls.attachMedia(video);
      hls.loadSource("/index.m3u8");
    };
    document.head.append(script);
  }
}
video.onerror=()=>show("error","Media unavailable. Check packaging and reload.");
video.onwaiting=()=>{waiting=true;log("media.waiting");};
video.onplaying=video.oncanplay=()=>{waiting=false;};
el("sound").onclick=()=>{video.muted=!video.muted;show("sound",video.muted?"Unmute":"Mute");};

function send(type,payload={}) {
  if(socket?.readyState!==WebSocket.OPEN || socket.bufferedAmount>16384) return null;
  const event={v:1,event_id:crypto.randomUUID(),type,payload};
  socket.send(JSON.stringify(event));
  log(type,event,"OUT");
  return event.event_id;
}
function probe() {
  const sent=now(), id=send("clock.sync.request");
  if(id) probes.set(id,sent);
  if(probes.size>12) probes.delete(probes.keys().next().value);
}
function status(label) {
  show("status",label);
  el("status").classList.toggle("online",label==="Connected");
}
function controls() {
  const online=socket?.readyState===WebSocket.OPEN;
  const host=online && !pendingCommand && state && session?.id===state.host_id;
  el("lobby").hidden=!!session;
  el("membership").hidden=!session;
  el("join").disabled=el("create").disabled=!online || joining;
  for(const id of ["play","seek","restart"]) el(id).disabled=!host;
  show("play",state?.playing?"Pause":"Play");
}

function reset() {
  pendingCommand=null;
  session=state=null;
  joining=false;
  video.pause();
  video.playbackRate=1;
  adjusting=blocked=dragging=false;
  el("unlock").hidden=true;
  for(const id of ["revision","room","expected","drift"]) show(id,"—");
  show("sync","Idle");
  el("people").replaceChildren();
  controls();
}

function apply(next) {
  if(!session || next.room_id!==session.room || !newer(state,next)) return;
  const changed=!state || state.revision!==next.revision;
  state=next;
  show("revision",state.revision);
  show("room",state.room_id);
  show("role",session.id===state.host_id?"Host":"Guest");
  show("count",state.count);
  el("people").replaceChildren(...state.participants.map(id=>{
    const row=document.createElement("li"), short=document.createElement("code");
    short.textContent=id.slice(0,8);
    row.append(short,id===state.host_id?"Host":"Guest",id===session.id?" · You":"");
    return row;
  }));
  if(!state.participants.includes(state.host_id)) show("error","Host offline. Playback paused for up to 15 s.");
  else if(el("error").textContent.startsWith("Host offline")) show("error","");
  if(changed) {
    lastSeek=-Infinity;
    if(el("error").textContent==="host_only") show("error","");
  }
  controls();
  update();
}

function receive(event) {
  const arrival=now(), p=event.payload;
  log(event.type,event,"IN");
  if (pendingCommand && pendingCommand===event.request_id) pendingCommand=null;
  switch(event.type) {
    case "clock.sync.response": {
      const sent=probes.get(event.request_id);
      if(sent===undefined) return;
      probes.delete(event.request_id);
      clock=estimate(samples,sent,arrival,event.server_time);
      show("offset",clock.offset.toFixed(3)+" s");
      show("rtt",ms(clock.rtt));
      break;
    }
    case "heartbeat.ping":
      send("heartbeat.pong",{ping_id:event.event_id});
      arm(socket);
      attempts=0;
      break;
    case "room.snapshot":
      session={room:p.room_id,id:p.participant_id,token:p.token};
      delete p.token;
      joining=false;
      show("error","");
      apply(p);
      break;
    case "room.participant_joined":
    case "room.participant_left":
    case "playback.state":
      apply(p);
      break;
    case "room.leave":
      reset();
      show("error",p.reason==="host_left"?"Host left. Room closed.":"");
      break;
    case "error":
      joining=false;
      show("error",p.code);
      if(p.code==="session_active" && session) socket.close(4002);
      else if(["room_not_found","session_expired"].includes(p.code)) reset();
      controls();
  }
}
function arm(ws) {
  clearTimeout(watchdog);
  watchdog=setTimeout(()=>ws.close(4001),14000);
}
function connect() {
  stopped=false;
  status("Connecting");
  const ws=new WebSocket("ws://"+location.host+"/ws");
  socket=ws;
  ws.onopen=()=>{
    status("Connected");
    arm(ws);
    controls();
    probe();
    for(const delay of [150,350,700]) setTimeout(()=>{if(ws===socket) probe();},delay);
    if(session) send("room.join",{room_id:session.room,token:session.token});
  };
  ws.onmessage=e=>{if(!stopped) receive(JSON.parse(e.data));};
  ws.onclose=e=>{
    clearTimeout(watchdog);
    pendingCommand=null;
    clock=state=null;
    joining=false;
    samples.length=0;
    probes.clear();
    video.pause();
    video.playbackRate=1;
    show("sync","Offline");
    for(const id of ["offset","rtt","expected","drift"]) show(id,"—");
    log("connection.closed",{code:e.code});
    controls();
    if(stopped || attempts>=6) {
      status("Offline");
      el("reconnect").hidden=false;
      return;
    }
    const delay=Math.round(Math.min(4000,500*2**attempts++)*(.5+Math.random()*.5));
    status("Retry "+attempts);
    log("connection.retry",{delay});
    retry=setTimeout(connect,delay);
  };
}
el("reconnect").onclick=()=>{el("reconnect").hidden=true;attempts=0;connect();};
function admit(type,payload) {
  joining=!!send(type,payload);
  controls();
}
el("create").onclick=()=>admit("room.create",{});
document.querySelector("form").onsubmit=e=>{
  e.preventDefault();
  admit("room.join",{room_id:el("code").value.trim().toUpperCase()});
};
el("leave").onclick=()=>{
  stopped=true;
  clearTimeout(retry);
  send("room.leave");
  socket.close(1000);
  reset();
  // Let onclose finish cleanup before offering a new socket.
  el("reconnect").hidden=socket.readyState!==WebSocket.CLOSED;
};
function command(kind,extra={}) {
  if(!pendingCommand && state && session.id===state.host_id) {
    pendingCommand=send("playback."+kind,{revision:state.revision,...extra});
    controls();
  }
}
el("play").onclick=()=>command(state.playing?"pause":"play");
el("restart").onclick=()=>command("seek",{position:0});
el("seek").oninput=()=>{dragging=true;};
el("seek").onchange=()=>{dragging=false;command("seek",{position:Number(el("seek").value)});};

function start() {
  if(pendingPlay || blocked) return;
  pendingPlay=true;
  video.play().catch(error=>{
    if(error.name==="AbortError") return;
    blocked=true;
    el("unlock").hidden=false;
    log("media.play_failed",{reason:error.name});
  }).finally(()=>{pendingPlay=false;});
}
el("unlock").onclick=()=>{blocked=false;el("unlock").hidden=true;if(state?.playing) start();};

function update() {
  const t=now(), actual=video.currentTime;
  show("actual",actual.toFixed(3)+" s");
  if(!dragging) el("seek").value=actual;
  const ready=video.readyState>=2 && !video.seeking;
  show("buffer",video.seeking?"Seeking":waiting || !ready?"Buffering":"Ready");
  if(!state || !clock) return;
  const expected=position(state,t+clock.offset);
  const drift=actual-expected;
  show("expected",expected.toFixed(3)+" s");
  show("drift",ms(drift));
  const active=state.playing && expected<60;
  if(!active && !video.paused) video.pause();
  if(active && video.paused && !video.ended && !blocked) start();
  if(!active && blocked) {
    blocked=false;
    el("unlock").hidden=true;
  }
  const action=correction(drift,active,adjusting,ready && (!waiting || !active) && !blocked,t-lastSeek);
  if(action!==lastAction) {
    if(["fast","slow","seek"].includes(action)) {
      const sample={action,actual,expected,drift,revision:state.revision};
      corrections.push(sample);
      if(corrections.length>80) corrections.shift();
      log("correct."+action,sample);
    }
    lastAction=action;
  }
  adjusting=action==="fast" || action==="slow";
  const rate=action==="fast"?1.05:action==="slow" ? 0.95 : 1;
  if(video.playbackRate!==rate) video.playbackRate=rate;
  if(action==="seek") {
    lastSeek=t;
    video.currentTime=expected;
  }
  show("sync",blocked?"Needs click":({wait:"Waiting",normal:"In sync",hold:"Paused",seek:"Aligning",fast:"1.05×",slow:"0.95×"})[action]);
}
media();
connect();
setInterval(probe,3000);
setInterval(update,100);
