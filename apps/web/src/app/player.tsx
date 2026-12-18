'use client';
import type HlsController from 'hls.js';
import Link from 'next/link';
import {useEffect,useRef,useState} from 'react';
import {clockMs,positionAt,type Synchronization} from './rooms/sync';
import {currentUser} from '../lib/account';

type Source = 'local_mp4'|'remote_mp4'|'local_hls'|'remote_hls';
type Playback = {id:string;source_type:Source;expires_at:string;reference:string;attribution:string;speed:boolean;events:boolean;adaptive:boolean};
const uuid=/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;
const labels:Record<Source,string>={
  local_mp4:'Protected local MP4',remote_mp4:'Authorized remote MP4',
  local_hls:'Protected local HLS',remote_hls:'Authorized remote HLS',
};

function descriptor(value:unknown):Playback {
  if (!value||typeof value!=='object') throw new Error('Invalid playback response');
  const x=value as Record<string,unknown>;
  const kind=x.source_type;
  if(typeof x.id!=='string'||!uuid.test(x.id)||typeof x.expires_at!=='string'||!Number.isFinite(Date.parse(x.expires_at))||
    typeof x.attribution!=='string'||typeof x.reference!=='string'||
    (kind!=='local_mp4'&&kind!=='remote_mp4'&&kind!=='local_hls'&&kind!=='remote_hls')) throw new Error('Invalid playback response');
  const adaptive=x.player==='adaptive_hls'&&kind==='local_mp4';
  const hls=kind.endsWith('_hls');
  const expected=kind.startsWith('local_')
    ?'/playback-api/'+x.id+(adaptive?'/abr/master.m3u8':hls?'/hls/index.m3u8':'/media')
    :'http://127.0.0.1:8175/'+(hls?'signal-hls/index.m3u8':'signal-demo.mp4');
  if(x.reference!==expected||x.player!==(adaptive?'adaptive_hls':hls?'hls':'native_mp4')) throw new Error('Unsupported playback source');
  const capabilities=x.capabilities as {speed?:unknown;events?:unknown}|undefined;
  return {adaptive,id:x.id,source_type:kind,expires_at:x.expires_at,reference:x.reference,attribution:x.attribution,speed:capabilities?.speed===true,events:capabilities?.events===true};
}

type SavedProgress={revision:string|null;position_ms:number;duration_ms:number;completed:boolean;next_playable_id:string|null};
type Sample={position_ms:number;completed:boolean};
type Tracker={
  path:string;token:string;saved:SavedProgress;
  busy:Promise<void>|null;queued:Sample|null;blocked:boolean;started:boolean;
};

function savedProgress(value:unknown):SavedProgress {
  const x=value as SavedProgress;
  if(!x||!Number.isSafeInteger(x.position_ms)||!Number.isSafeInteger(x.duration_ms)||
    x.duration_ms<=0||x.position_ms<0||x.position_ms>x.duration_ms||typeof x.completed!=='boolean'||
    (x.revision!==null&&(typeof x.revision!=='string'||!uuid.test(x.revision)))||
    (x.next_playable_id!==null&&(typeof x.next_playable_id!=='string'||!uuid.test(x.next_playable_id))))throw new Error('Invalid viewing progress');
  return x;
}

function sendProgress(tracker:Tracker,sample:Sample,keepalive=false){
  return fetch(tracker.path,{method:'PUT',keepalive,cache:'no-store',
    headers:{'Content-Type':'application/json','X-CSRF-Token':tracker.token},
    body:JSON.stringify({...sample,revision:tracker.saved.revision,write_id:crypto.randomUUID()})});
}

export function Player({playable,synchronization}:{playable:string;synchronization?:Synchronization}) {
  const [session,setSession]=useState<Playback|null>(null);
  const [status,setStatus]=useState('');
  const [pending,setPending]=useState(false);
  const [signIn,setSignIn]=useState(false);
  const hlsControl=useRef<HlsController|null>(null);
  const [qualities,setQualities]=useState<number[]>([]);
  const [quality,setQuality]=useState(-1);
  const [playingQuality,setPlayingQuality]=useState(0);
  const [audioTracks,setAudioTracks]=useState<string[]>([]);
  const [audio,setAudio]=useState(0);
  const [subtitles,setSubtitles]=useState<string[]>([]);
  const [subtitle,setSubtitle]=useState(-1);
  const video=useRef<HTMLVideoElement>(null);
  const roomMode=!!synchronization;
  const roomConnected=!!synchronization?.state;
  const [authorizationHold,setAuthorizationHold]=useState(false);
  const mediaInterrupted=useRef(false);
  const [activationNeeded,setActivationNeeded]=useState(false);
  const autoplayBlocked=useRef(false);
  const tracker=useRef<Tracker|null>(null);
  const requestedPosition=useRef(0);
  const [offer,setOffer]=useState<{session:Playback;position:number}|null>(null);
  const [progressMessage,setProgressMessage]=useState('');
  const [next,setNext]=useState<string|null>(null);
  const [finished,setFinished]=useState(false);

  function capture(ended=false):Sample|null{
    const state=tracker.current;
    const element=video.current;
    if(!state||state.blocked||!state.started||!element||!Number.isFinite(element.currentTime))return null;
    const position_ms=Math.min(state.saved.duration_ms,Math.max(0,Math.round(element.currentTime*1000)));
    const completed=(ended||element.ended)&&position_ms>=state.saved.duration_ms*0.95;
    return {position_ms,completed};
  }
  async function save(ended=false){
    const state=tracker.current;
    const sample=capture(ended);
    if(!state||!sample)return;
    state.queued=sample;
    if(state.busy)return state.busy;
    state.busy=(async()=>{
      while(state.queued&&!state.blocked){
        const update=state.queued;
        state.queued=null;
        if(update.position_ms===state.saved.position_ms&&update.completed===state.saved.completed)continue;
        try{
          const response=await sendProgress(state,update);
          if(response.status===409){
            state.blocked=true;
            if(tracker.current===state)setProgressMessage('History changed on another device. Reopen playback to save again.');
            break;
          }
          if(!response.ok)throw new Error('Progress unavailable');
          state.saved=savedProgress(await response.json());
          if(tracker.current===state)setProgressMessage('');
        }catch{
          if(tracker.current===state)setProgressMessage('Progress could not be saved. Playback can continue.');
        }
      }
    })();
    try{await state.busy;}finally{state.busy=null;}
  }

  function open(value:Playback,position:number){
    requestedPosition.current=position;
    setAuthorizationHold(false);mediaInterrupted.current=false;
    setOffer(null);
    setStatus('Loading media…');
    setQualities([]);setQuality(-1);setPlayingQuality(0);
    setAudioTracks([]);setAudio(0);setSubtitles([]);setSubtitle(-1);
    setSession(value);
  }

  // Keep event samples tied to the current video and serialize them within a tab.
  useEffect(()=>{
    if(!session)return;
    const timer=window.setInterval(()=>{if(video.current&&!video.current.paused)void save();},15000);
    const exit=()=>{
      const state=tracker.current;
      const sample=capture();
      if(state&&sample&&!state.busy&&(sample.position_ms!==state.saved.position_ms||sample.completed!==state.saved.completed))
        void sendProgress(state,sample,true).catch(()=>{});
    };
    window.addEventListener('pagehide',exit);
    return ()=>{
      window.clearInterval(timer);
      window.removeEventListener('pagehide',exit);
    };
    // Playback event handlers read only the current media/tracker refs.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  },[session]);

  useEffect(()=>{
    if(!session)return;
    const current=session;
    let active=true;
    let checking=false;
    let expiry=Date.parse(current.expires_at);
    let timer:number;
    let retryCheck:number|undefined;
    const abort=new AbortController();
    function stop(message:string){
      if(!active)return;
      video.current?.pause();
      setSession(null);
      setStatus(message);
    }
    function scheduleExpiry(){
      window.clearTimeout(timer);
      timer=window.setTimeout(()=>stop('Playback session expired. Start playback again.'),Math.max(0,expiry-Date.now()));
    }
    function unavailable(){
      if(!active)return;
      if(!roomMode){stop('Playback authorization could not be verified.');return;}
      video.current?.pause();
      setAuthorizationHold(true);
      setStatus('Waiting to verify playback authorization…');
      window.clearTimeout(retryCheck);
      retryCheck=window.setTimeout(()=>void check(),2000);
    }
    function acceptStatus(response:Response){
      if(response.ok)return true;
      if(roomMode&&(response.status>=500||response.status===429))unavailable();
      else stop('Playback session is no longer available.');
      return false;
    }
    async function check(){
      if(!active||checking)return;
      if(Date.now()>=expiry){stop('Playback session expired. Start playback again.');return;}
      checking=true;
      try {
        const signal=AbortSignal.any([abort.signal,AbortSignal.timeout(6000)]);
        const base='/playback-api/'+current.id;
        const response=await fetch(base,{cache:'no-store',signal});
        if(!acceptStatus(response)||!active)return;
        if(expiry-Date.now()>90000){
          window.clearTimeout(retryCheck);setAuthorizationHold(false);
          setStatus(previous=>previous==='Waiting to verify playback authorization…'?'':previous);
          return;
        }
        const csrf=await fetch('/account-api/csrf',{cache:'no-store',signal});
        if(!acceptStatus(csrf))return;
        const {token}=await csrf.json();
        const renewed=await fetch(base+'/renew',{method:'POST',headers:{'X-CSRF-Token':token},signal});
        if(!acceptStatus(renewed))return;
        const updated=descriptor(await renewed.json());
        if(updated.id!==current.id||updated.reference!==current.reference){stop('Playback source changed.');return;}
        if(!active)return;
        expiry=Date.parse(updated.expires_at);
        scheduleExpiry();
        window.clearTimeout(retryCheck);setAuthorizationHold(false);
        setStatus(previous=>previous==='Waiting to verify playback authorization…'?'':previous);
      } catch {unavailable();}
      finally {checking=false;}
    }
    scheduleExpiry();
    const verify=window.setInterval(()=>void check(),15000);
    window.addEventListener('streamx-account',check);
    if(roomMode)window.addEventListener('online',check);
    return ()=>{
      active=false;abort.abort();window.clearTimeout(timer);window.clearTimeout(retryCheck);window.clearInterval(verify);
      window.removeEventListener('streamx-account',check);window.removeEventListener('online',check);
    };
  },[session,roomMode]);

  useEffect(()=>{
    const element=video.current;
    if(!element||!session)return;
    const current=session;
    let active=true;
    let destroy:(()=>void)|undefined;
    let retry:number|undefined;
    async function attach(){
      const nativeHls=element!.canPlayType('application/vnd.apple.mpegurl');
      if(!current.adaptive&&(!current.source_type.endsWith('_hls')||nativeHls)){
        element!.src=current.reference;
        return;
      }
      const {default:Hls}=await import('hls.js');
      if(!active)return;
      if(!Hls.isSupported()){
        if(nativeHls){element!.src=current.reference;return;}
        setStatus('This browser does not support HLS playback.');
        return;
      }
      const hls=new Hls({enableWorker:false, maxBufferLength:20, backBufferLength:30});
      hlsControl.current=hls;
      destroy=()=>{hlsControl.current=null;hls.destroy();};
      if(current.adaptive){
        hls.on(Hls.Events.MANIFEST_PARSED,(_,data)=>setQualities(data.levels.map(level=>level.height)));
        hls.on(Hls.Events.LEVEL_SWITCHED,(_,data)=>setPlayingQuality(hls.levels[data.level]?.height??0));
        hls.on(Hls.Events.AUDIO_TRACKS_UPDATED,(_,data)=>setAudioTracks(data.audioTracks.map(track=>track.name)));
        hls.on(Hls.Events.AUDIO_TRACK_SWITCHED,(_,data)=>setAudio(data.id));
        hls.on(Hls.Events.SUBTITLE_TRACKS_UPDATED,(_,data)=>setSubtitles(data.subtitleTracks.map(track=>track.name)));
      }
      let networkRetry=false;
      let mediaRetry=false;
      hls.on(Hls.Events.ERROR,(_,error)=>{
        if(!active||!error.fatal)return;
        if(error.type===Hls.ErrorTypes.NETWORK_ERROR&&!networkRetry){
          networkRetry=true;
          setStatus('Reconnecting to the stream…');
          retry=window.setTimeout(()=>{if(active)hls.startLoad();},800);
        }else if(error.type===Hls.ErrorTypes.MEDIA_ERROR&&!mediaRetry){
          mediaRetry=true;
          setStatus('Recovering playback…');
          hls.recoverMediaError();
        }else{
          if(error.type===Hls.ErrorTypes.NETWORK_ERROR)mediaInterrupted.current=true;
          hls.stopLoad();
          setStatus('Media could not be played. End the session to try again.');
        }
      });
      hls.loadSource(current.reference);
      hls.attachMedia(element!);
    }
    void attach().catch(()=>{if(active)setStatus('The player could not be loaded.');});
    return ()=>{
      active=false;
      window.clearTimeout(retry);
      destroy?.();
      element.pause();
      element.removeAttribute('src');
      element.load();
    };
  },[session]);

  useEffect(()=>{
    if(!roomConnected||!session||authorizationHold||!mediaInterrupted.current)return;
    const element=video.current;
    if(!element)return;
    mediaInterrupted.current=false;
    if(hlsControl.current)hlsControl.current.startLoad();
    else element.load();
  },[roomConnected,session,authorizationHold]);
  const roomState=synchronization?.state;
  const offset=synchronization?.offsetMs??0;
  const drift=synchronization?.driftMs??400;
  const correction=synchronization?.onCorrection;
  useEffect(()=>{
    const element=video.current;
    if(!roomMode||!session||!element)return;
    let active=true;
    let starting=false;
    function reconcile(){
      if(!active||!element)return;
      if(!roomState||authorizationHold){element.pause();return;}
      if(element.readyState<1||!Number.isFinite(element.duration))return;
      if(element.playbackRate!==1)element.playbackRate=1;
      const target=Math.min(element.duration,positionAt(roomState,clockMs()+offset));
      const deviation=Math.abs(element.currentTime-target)*1000;
      if(!element.seeking&&deviation>drift){
        correction?.(deviation);
        element.currentTime=target;
      }
      if(!roomState.playing||target>=element.duration){
        if(!element.paused)element.pause();
      }else if(element.paused&&!element.seeking&&!starting&&!autoplayBlocked.current){
        starting=true;
        void element.play().catch((error:unknown)=>{
          if(active&&error instanceof DOMException&&error.name==='NotAllowedError'){
            autoplayBlocked.current=true;
            setActivationNeeded(true);
          }
        }).finally(()=>{starting=false;});
      }
    }
    element.addEventListener('loadedmetadata',reconcile);
    element.addEventListener('seeked',reconcile);
    reconcile();
    const timer=window.setInterval(reconcile,350);
    return ()=>{
      active=false;
      window.clearInterval(timer);
      element.removeEventListener('loadedmetadata',reconcile);
      element.removeEventListener('seeked',reconcile);
    };
  },[roomMode,roomState,offset,drift,session,correction,authorizationHold]);

  async function start(){
    setPending(true);setStatus('');setSignIn(false);setFinished(false);setNext(null);setProgressMessage('');
    tracker.current=null;
    autoplayBlocked.current=false;setActivationNeeded(false);
    try{
      if(!await currentUser()){setSignIn(true);return;}
      const csrf=await fetch('/account-api/csrf',{cache:'no-store'});
      if(!csrf.ok)throw new Error('Unable to verify playback request.');
      const {token}=await csrf.json();
      const response=await fetch('/playback-api',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':token},body:JSON.stringify({playable_id:playable})});
      if(response.status===401){setSignIn(true);return;}
      if(!response.ok)throw new Error(response.status===404?'Playback unavailable for this title.':'Unable to start playback.');
      const created=descriptor(await response.json());
      if(created.events){
        try{
          const path='/playback-api/'+created.id+'/progress';
          const saved=await fetch(path,{cache:'no-store',signal:AbortSignal.timeout(4000)});
          if(!saved.ok)throw new Error('Viewing progress unavailable');
          const data=savedProgress(await saved.json());
          tracker.current={path,token,saved:data,busy:null,queued:null,blocked:false,started:false};
          setNext(data.next_playable_id);
          if(!roomMode&&data.position_ms>0){
            setOffer({session:created,position:data.completed?0:data.position_ms});
            return;
          }
        }catch{
          setProgressMessage('Viewing progress is unavailable for this source.');
        }
      }
      open(created,0);
    }catch(e){setStatus(e instanceof Error?e.message:'Playback service unavailable.');}
    finally{setPending(false);}
  }
  async function end(){
    if(!session)return;
    video.current?.pause();
    await save();
    try{
      const csrf=await fetch('/account-api/csrf',{cache:'no-store'});
      if(!csrf.ok)throw new Error();
      const {token}=await csrf.json();
      const response=await fetch('/playback-api/'+session.id,{method:'DELETE',headers:{'X-CSRF-Token':token}});
      if(!response.ok&&response.status!==404&&response.status!==401)throw new Error();
      setStatus('Playback session ended.');
    }catch{setStatus('Player closed. Session revocation could not be confirmed.');}
    finally{tracker.current=null;setSession(null);}
  }
  return <section className="shelves playback"><h1>Playback</h1>
    {signIn&&<p>Sign in to play. <Link className="button" href={'/login?next='+encodeURIComponent('/watch/'+playable)}>Sign in</Link></p>}
    {status&&<p role="status">{status}</p>}
    {progressMessage&&<p role="status">{progressMessage}</p>}
    {offer&&<div className="library-actions">
      {offer.position>0&&<button className="button" onClick={()=>open(offer.session,offer.position)}>Resume</button>}
      <button className="button" onClick={()=>open(offer.session,0)}>Start Over</button>
    </div>}
    {session?<><p>{session.adaptive?'Protected adaptive HLS':labels[session.source_type]}</p>
      <video key={session.id} ref={video} aria-label={session.adaptive||session.source_type.endsWith('_hls')?'HLS player':'MP4 player'}
        controls playsInline preload="metadata"
        crossOrigin={session.source_type.startsWith('remote_')?'anonymous':undefined}
        onLoadedMetadata={event=>{
          const element=event.currentTarget;
          if(requestedPosition.current>0){
            element.currentTime=Math.min(requestedPosition.current/1000,Math.max(0,element.duration-.1));
            requestedPosition.current=0;
          }
        }}
        onLoadedData={()=>setStatus('')}
        onPlaying={()=>{
          if(tracker.current)tracker.current.started=true;
          setFinished(false);setStatus('');
        }}
        onPause={()=>void save()}
        onSeeked={()=>void save()}
        onEnded={()=>{setFinished(true);void save(true);}}
        onWaiting={()=>setStatus('Buffering…')}
        onError={()=>{mediaInterrupted.current=true;setStatus('Media could not be played. The source may be unavailable.');}}/>
      {qualities.length>1&&<label>Quality <select value={quality} onChange={event=>{
        const value=Number(event.currentTarget.value);
        if(hlsControl.current){hlsControl.current.nextLevel=value;setQuality(value);}
      }}><option value={-1}>Auto</option>{qualities.map((height,index)=>
        <option key={height} value={index}>{height}p</option>)}</select></label>}
      {playingQuality>0&&<p>Playing quality {playingQuality}p</p>}
      {audioTracks.length>1&&<label>Audio <select value={audio} onChange={event=>{
        const value=Number(event.currentTarget.value);
        if(hlsControl.current){hlsControl.current.audioTrack=value;setAudio(value);}
      }}>{audioTracks.map((name,index)=><option key={name} value={index}>{name}</option>)}</select></label>}
      {subtitles.length>0&&<label>Subtitles <select value={subtitle} onChange={event=>{
        const value=Number(event.currentTarget.value);
        if(hlsControl.current){hlsControl.current.subtitleTrack=value;setSubtitle(value);}
      }}><option value={-1}>Off</option>{subtitles.map((name,index)=>
        <option key={name} value={index}>{name}</option>)}</select></label>}
      {roomMode&&roomState?.playing&&activationNeeded&&<button type="button" onClick={()=>{
        const element=video.current;
        if(element)void element.play().then(()=>{
          autoplayBlocked.current=false;setActivationNeeded(false);
        }).catch(()=>setActivationNeeded(true));
      }}>Enable synchronized playback</button>}
      {!roomMode&&session.speed&&<label>Playback speed <select defaultValue="1" onChange={event=>{
        if(video.current)video.current.playbackRate=Number(event.currentTarget.value);
      }}>
        <option value="0.75">0.75×</option><option value="1">Normal</option>
        <option value="1.25">1.25×</option><option value="1.5">1.5×</option><option value="2">2×</option>
      </select></label>}
      {!roomMode&&finished&&next&&<Link className="button" href={'/watch/'+next}>Next episode</Link>}
      {session.attribution&&<p>{session.attribution}</p>}
      <button className="button" onClick={()=>void end()}>End playback session</button>
    </>:!offer&&<button className="button" disabled={pending} onClick={()=>void start()}>{pending?'Checking playback…':'Start playback'}</button>}
    <Link href="/movies">Browse movies</Link>
  </section>;
}
