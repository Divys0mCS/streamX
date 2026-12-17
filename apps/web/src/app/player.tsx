'use client';
import Link from 'next/link';
import {useEffect,useRef,useState} from 'react';
import {currentUser} from '../lib/account';

type Playback = {id:string;source_type:'local_mp4'|'remote_mp4';expires_at:string;reference:string;attribution:string};
const uuid=/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;

function descriptor(value:unknown):Playback {
  if (!value||typeof value!=='object') throw new Error('Invalid playback response');
  const x=value as Record<string,unknown>;
  if(typeof x.id!=='string'||!uuid.test(x.id)||typeof x.expires_at!=='string'||!Number.isFinite(Date.parse(x.expires_at))||
    typeof x.attribution!=='string'||typeof x.reference!=='string'||x.player!=='native_mp4') throw new Error('Invalid playback response');
  if(x.source_type==='local_mp4'&&x.reference==='/playback-api/'+x.id+'/media') return {id:x.id,source_type:x.source_type,expires_at:x.expires_at,reference:x.reference,attribution:x.attribution};
  if(x.source_type==='remote_mp4'&&x.reference==='http://127.0.0.1:8175/signal-demo.mp4') return {id:x.id,source_type:x.source_type,expires_at:x.expires_at,reference:x.reference,attribution:x.attribution};
  throw new Error('Unsupported playback source');
}

export function Player({playable}:{playable:string}) {
  const [session,setSession]=useState<Playback|null>(null);
  const [status,setStatus]=useState('');
  const [pending,setPending]=useState(false);
  const [signIn,setSignIn]=useState(false);
  const video=useRef<HTMLVideoElement>(null);
  useEffect(()=>{
    if(!session)return;
    let active=true;
    function stop(message:string){
      if(!active)return;
      video.current?.pause();
      setSession(null);
      setStatus(message);
    }
    async function check(){
      try {
        const response=await fetch('/playback-api/'+session!.id,{cache:'no-store',signal:AbortSignal.timeout(4000)});
        if(!response.ok) stop('Playback session is no longer available.');
      } catch {stop('Playback authorization could not be verified.');}
    }
    const timer=window.setTimeout(()=>stop('Playback session expired. Start playback again.'),Math.max(0,Date.parse(session.expires_at)-Date.now()));
    const verify=window.setInterval(()=>void check(),15000);
    window.addEventListener('streamx-account',check);
    return ()=>{active=false;window.clearTimeout(timer);window.clearInterval(verify);window.removeEventListener('streamx-account',check);};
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
    {session?<><p>{session.source_type==='local_mp4'?'Protected local MP4':'Authorized remote MP4'}</p>
      <video key={session.id} ref={video} aria-label="MP4 player" controls playsInline preload="metadata"
        crossOrigin={session.source_type==='remote_mp4'?'anonymous':undefined}
        src={session.reference} onError={()=>setStatus('Media could not be played. The source may be unavailable.')}/>
      {session.attribution&&<p>{session.attribution}</p>}
      <button className="button" onClick={()=>void end()}>End playback session</button>
    </>:<button className="button" disabled={pending} onClick={()=>void start()}>{pending?'Checking playback…':'Start playback'}</button>}
    <Link href="/movies">Browse movies</Link>
  </section>;
}
