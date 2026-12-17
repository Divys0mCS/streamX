'use client';
import Link from 'next/link';
import {useEffect,useRef,useState} from 'react';
import {currentUser} from '../lib/account';

type Source = 'local_mp4'|'remote_mp4'|'local_hls'|'remote_hls';
type Playback = {id:string;source_type:Source;expires_at:string;reference:string;attribution:string;speed:boolean};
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
  const hls=kind.endsWith('_hls');
  const expected=kind.startsWith('local_')
    ?'/playback-api/'+x.id+(hls?'/hls/index.m3u8':'/media')
    :'http://127.0.0.1:8175/'+(hls?'signal-hls/index.m3u8':'signal-demo.mp4');
  if(x.reference!==expected||x.player!==(hls?'hls':'native_mp4')) throw new Error('Unsupported playback source');
  const capabilities=x.capabilities as {speed?:unknown}|undefined;
  return {id:x.id,source_type:kind,expires_at:x.expires_at,reference:x.reference,attribution:x.attribution,speed:capabilities?.speed===true};
}

export function Player({playable}:{playable:string}) {
  const [session,setSession]=useState<Playback|null>(null);
  const [status,setStatus]=useState('');
  const [pending,setPending]=useState(false);
  const [signIn,setSignIn]=useState(false);
  const video=useRef<HTMLVideoElement>(null);
  useEffect(()=>{
    if(!session)return;
    const current=session;
    let active=true;
    let checking=false;
    let expiry=Date.parse(current.expires_at);
    let timer:number;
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
    async function check(){
      if(!active||checking)return;
      if(Date.now()>=expiry){stop('Playback session expired. Start playback again.');return;}
      checking=true;
      try {
        const signal=AbortSignal.any([abort.signal,AbortSignal.timeout(6000)]);
        const base='/playback-api/'+current.id;
        const response=await fetch(base,{cache:'no-store',signal});
        if(!response.ok){stop('Playback session is no longer available.');return;}
        if(expiry-Date.now()>90000)return;
        const csrf=await fetch('/account-api/csrf',{cache:'no-store',signal});
        if(!csrf.ok){stop('Playback session is no longer available.');return;}
        const {token}=await csrf.json();
        const renewed=await fetch(base+'/renew',{method:'POST',headers:{'X-CSRF-Token':token},signal});
        if(!renewed.ok){stop('Playback session is no longer available.');return;}
        const updated=descriptor(await renewed.json());
        if(updated.id!==current.id||updated.reference!==current.reference)throw new Error('Playback source changed');
        if(!active)return;
        expiry=Date.parse(updated.expires_at);
        scheduleExpiry();
      } catch {stop('Playback authorization could not be verified.');}
      finally {checking=false;}
    }
    scheduleExpiry();
    const verify=window.setInterval(()=>void check(),15000);
    window.addEventListener('streamx-account',check);
    return ()=>{active=false;abort.abort();window.clearTimeout(timer);window.clearInterval(verify);window.removeEventListener('streamx-account',check);};
  },[session]);

  useEffect(()=>{
    const element=video.current;
    if(!element||!session)return;
    const current=session;
    let active=true;
    let destroy:(()=>void)|undefined;
    let retry:number|undefined;
    async function attach(){
      if(!current.source_type.endsWith('_hls')||element!.canPlayType('application/vnd.apple.mpegurl')){
        element!.src=current.reference;
        return;
      }
      const {default:Hls}=await import('hls.js');
      if(!active)return;
      if(!Hls.isSupported()){
        setStatus('This browser does not support HLS playback.');
        return;
      }
      const hls=new Hls({enableWorker:false, maxBufferLength:20, backBufferLength:30});
      destroy=()=>hls.destroy();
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

  async function start(){
    setPending(true);setStatus('');setSignIn(false);
    try{
      if(!await currentUser()){setSignIn(true);return;}
      const csrf=await fetch('/account-api/csrf',{cache:'no-store'});
      if(!csrf.ok)throw new Error('Unable to verify playback request.');
      const {token}=await csrf.json();
      const response=await fetch('/playback-api',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':token},body:JSON.stringify({playable_id:playable})});
      if(response.status===401){setSignIn(true);return;}
      if(!response.ok)throw new Error(response.status===404?'Playback unavailable for this title.':'Unable to start playback.');
      setStatus('Loading media…');
      setSession(descriptor(await response.json()));
    }catch(e){setStatus(e instanceof Error?e.message:'Playback service unavailable.');}
    finally{setPending(false);}
  }
  async function end(){
    if(!session)return;
    video.current?.pause();
    try{
      const csrf=await fetch('/account-api/csrf',{cache:'no-store'});
      if(!csrf.ok)throw new Error();
      const {token}=await csrf.json();
      const response=await fetch('/playback-api/'+session.id,{method:'DELETE',headers:{'X-CSRF-Token':token}});
      if(!response.ok&&response.status!==404&&response.status!==401)throw new Error();
      setStatus('Playback session ended.');
    }catch{setStatus('Player closed. Session revocation could not be confirmed.');}
    finally{setSession(null);}
  }
  return <section className="shelves playback"><h1>Playback</h1>
    {signIn&&<p>Sign in to play. <Link className="button" href={'/login?next='+encodeURIComponent('/watch/'+playable)}>Sign in</Link></p>}
    {status&&<p role="status">{status}</p>}
    {session?<><p>{labels[session.source_type]}</p>
      <video key={session.id} ref={video} aria-label={session.source_type.endsWith('_hls')?'HLS player':'MP4 player'}
        controls playsInline preload="metadata"
        crossOrigin={session.source_type.startsWith('remote_')?'anonymous':undefined}
        onLoadedData={()=>setStatus('')}
        onPlaying={()=>setStatus('')}
        onWaiting={()=>setStatus('Buffering…')}
        onError={()=>setStatus('Media could not be played. The source may be unavailable.')}/>
      {session.speed&&<label>Playback speed <select defaultValue="1" onChange={event=>{
        if(video.current)video.current.playbackRate=Number(event.currentTarget.value);
      }}>
        <option value="0.75">0.75×</option><option value="1">Normal</option>
        <option value="1.25">1.25×</option><option value="1.5">1.5×</option><option value="2">2×</option>
      </select></label>}
      {session.attribution&&<p>{session.attribution}</p>}
      <button className="button" onClick={()=>void end()}>End playback session</button>
    </>:<button className="button" disabled={pending} onClick={()=>void start()}>{pending?'Checking playback…':'Start playback'}</button>}
    <Link href="/movies">Browse movies</Link>
  </section>;
}
