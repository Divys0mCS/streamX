'use client';
import type HlsController from 'hls.js';
import Link from 'next/link';
import {useEffect,useRef,useState} from 'react';
import {currentUser} from '../../lib/account';

type Channel={id:string;name:string;slug:string;status:string;broadcast_id:string|null};
type Program={id:string;name:string;starts_at:string;ends_at:string};
type Selection={channel:string;broadcast:string};
const retryDelays=[500,1000,2000,4000];

export function LiveTv(){
  const [channels,setChannels]=useState<Channel[]|null>(null);
  const [discoveryError,setDiscoveryError]=useState(false);
  const [status,setStatus]=useState('');
  const [selection,setSelection]=useState<Selection|null>(null);
  const [attempt,setAttempt]=useState(0);
  const [level,setLevel]=useState(0);
  const [atEdge,setAtEdge]=useState(false);
  const [paused,setPaused]=useState(true);
  const [guide,setGuide]=useState<Channel|null>(null);
  const [programs,setPrograms]=useState<Program[]|null>(null);
  const [guideStamp,setGuideStamp]=useState(0);
  const [guideError,setGuideError]=useState(false);
  const video=useRef<HTMLVideoElement>(null);
  const hls=useRef<HlsController|null>(null);

  useEffect(()=>{
    let active=true;
    let loading=false;
    async function refresh(){
      if(loading)return;
      loading=true;
      try{
        const response=await fetch('/live-api/channels',{cache:'no-store',signal:AbortSignal.timeout(4000)});
        if(!response.ok)throw new Error();
        const result:Channel[]=await response.json();
        if(active){setChannels(result);setDiscoveryError(false);}
      }catch{if(active)setDiscoveryError(true);}
      finally{loading=false;}
    }
    void refresh();
    const interval=window.setInterval(()=>void refresh(),2500);
    return ()=>{active=false;window.clearInterval(interval);};
  },[]);

  useEffect(()=>{
    if(!guide)return;
    let active=true;
    const load=async()=>{
      try{
        const response=await fetch('/live-api/channels/'+guide.id+'/guide',{cache:'no-store',signal:AbortSignal.timeout(4000)});
        if(!response.ok)throw new Error();
        const result:Program[]=await response.json();
        if(active){setPrograms(result);setGuideStamp(Date.now());setGuideError(false);}
      }catch{if(active)setGuideError(true);}
    };
    void load();
    const timer=window.setInterval(()=>void load(),15000);
    return ()=>{active=false;window.clearInterval(timer);};
  },[guide]);

  const available=channels?.find(channel=>channel.id===selection?.channel);
  const ended=!!selection&&channels!==null&&(!available||available.status!=='live'||available.broadcast_id!==selection.broadcast);
  const reference=selection&&!ended?'/live-api/broadcasts/'+selection.broadcast+'/live.m3u8':'';

  useEffect(()=>{
    const element=video.current;
    if(!element||!reference)return;
    let active=true;
    let controller:HlsController|null=null;
    let retries=0;
    let timer:number|undefined;
    let native=false;
    let pending=false;
    const retry=()=>{
      if(!active||pending)return;
      if(retries>=retryDelays.length){setStatus('Connection lost. Retry live playback.');return;}
      pending=true;
      setStatus('Reconnecting to the live stream…');
      timer=window.setTimeout(()=>{
        if(!active)return;
        pending=false;
        if(native){element.src=reference;element.load();}
        else controller?.startLoad(-1);
        void element.play().catch(()=>{});
      },retryDelays[retries++]);
    };
    const online=()=>{if(element.readyState<3)retry();};
    const playing=()=>{
      window.clearTimeout(timer);
      pending=false;retries=0;
      setStatus('Live playback');
    };
    const nativeError=()=>{if(native)retry();};
    element.addEventListener('playing',playing);
    element.addEventListener('error',nativeError);
    window.addEventListener('online',online);

    const attach=async()=>{
      const {default:Hls}=await import('hls.js');
      if(!active)return;
      if(!Hls.isSupported()){
        if(element.canPlayType('application/vnd.apple.mpegurl')){native=true;element.src=reference;}
        else setStatus('This browser does not support live HLS playback.');
        return;
      }
      const player=new Hls({enableWorker:false,liveSyncDurationCount:2,liveMaxLatencyDurationCount:65,maxBufferLength:12,backBufferLength:120});
      hls.current=controller=player;
      player.on(Hls.Events.LEVEL_SWITCHED,(_,data)=>setLevel(player.levels[data.level]?.height??0));
      player.on(Hls.Events.ERROR,(_,data)=>{
        if(!active||!data.fatal)return;
        const code=data.response?.code;
        if(code===401||code===403){player.stopLoad();setStatus('Sign in to watch live TV.');return;}
        if(data.type===Hls.ErrorTypes.NETWORK_ERROR){retry();return;}
        if(data.type===Hls.ErrorTypes.MEDIA_ERROR&&retries<retryDelays.length){
          retries++;setStatus('Recovering live playback…');player.recoverMediaError();
        }else{player.stopLoad();setStatus('Live playback is unavailable. Retry live playback.');}
      });
      player.loadSource(reference);
      player.attachMedia(element);
    };
    void attach().catch(()=>{if(active)setStatus('Unable to load the live player.');});
    return ()=>{
      active=false;window.clearTimeout(timer);
      window.removeEventListener('online',online);
      element.removeEventListener('playing',playing);
      element.removeEventListener('error',nativeError);
      controller?.destroy();hls.current=null;element.pause();element.removeAttribute('src');element.load();
    };
  },[reference,attempt]);

  function edge(){
    const element=video.current;
    if(!element||!element.seekable.length)return null;
    const last=element.seekable.length-1;
    return Math.max(element.seekable.start(last),hls.current?.liveSyncPosition??element.seekable.end(last)-2);
  }

  async function watch(channel:Channel){
    try{
      if(!await currentUser()){setStatus('Sign in to watch live TV.');return;}
      const id=channel.broadcast_id;
      if(!id||!/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(id))throw new Error();
      setStatus('Loading live stream…');setAtEdge(false);setLevel(0);setPaused(true);
      setSelection({channel:channel.id,broadcast:id});setAttempt(value=>value+1);
    }catch{setStatus('Unable to open the live stream.');}
  }

  function resume(){
    const element=video.current;
    if(!element)return;
    if(element.seekable.length&&element.currentTime<element.seekable.start(0))
      element.currentTime=element.seekable.start(0);
    void element.play().catch(()=>{});
  }

  const stamp=guideStamp;
  const clock=new Intl.DateTimeFormat(undefined,{month:'short',day:'numeric',hour:'numeric',minute:'2-digit',timeZoneName:'short'});
  return <section className="shelves playback"><h1>Live TV</h1>
    {discoveryError&&<p role="status">Channel status is temporarily unavailable. Retrying…</p>}
    {ended?<p role="status">This broadcast has ended or is no longer available.</p>:status&&<p role="status">{status} {status.startsWith('Sign in')&&<Link href="/login?next=/live-tv">Sign in</Link>}</p>}
    {reference&&<div>
      <p>{atEdge?'LIVE':'Live stream · behind live edge'}{level>0&&' · '+level+'p'}</p>
      <video key={reference} ref={video} controls playsInline aria-label="Live HLS player"
        onLoadedData={()=>setStatus(previous=>previous==='Loading live stream…'?'Live stream ready. Press Play.':previous)}
        onPlay={()=>setPaused(false)} onPause={()=>setPaused(true)}
        onTimeUpdate={()=>{const target=edge();setAtEdge(target!==null&&video.current!.currentTime>=target-2);}}
        onWaiting={()=>setStatus(previous=>previous.startsWith('Live playback')?'Buffering live stream…':previous)}/>
      <button type="button" onClick={()=>{if(paused)resume();else video.current?.pause();}}>{paused?'Resume':'Pause'}</button>
      <button type="button" onClick={()=>{
        const element=video.current;
        if(element?.seekable.length)element.currentTime=Math.max(element.seekable.start(0),element.currentTime-10);
      }}>Rewind 10 seconds</button>
      <button type="button" onClick={()=>{const target=edge();if(video.current&&target!==null){video.current.currentTime=target;void video.current.play().catch(()=>{});}}}>Go live</button>
      <button type="button" onClick={()=>{setStatus('Loading live stream…');setAttempt(value=>value+1);}}>Retry live playback</button>
      <button type="button" onClick={()=>{setSelection(null);setStatus('');}}>Close player</button>
    </div>}
    {channels===null&&!discoveryError&&<p>Loading channels…</p>}
    {channels?.length===0&&<p>No published live channels.</p>}
    <ul>{channels?.map(channel=><li key={channel.id}>
      <h2>{channel.name}</h2>
      <button type="button" onClick={()=>{setPrograms(null);setGuideError(false);setGuide(channel);}}>Guide for {channel.name}</button><p>{channel.status==='live'?'LIVE':channel.status}</p>
      {channel.status==='live'&&<button type="button" onClick={()=>void watch(channel)}>Watch {channel.name}</button>}
    </li>)}</ul>
    {guide&&<section aria-label="Program guide"><h2>{guide.name} program guide</h2>
      {guideError?<p role="status">The program guide is unavailable.</p>:programs===null?<p>Loading schedule…</p>:
        programs.length===0?<p>No programs scheduled in the guide window.</p>:<ul>{programs.map(program=><li key={program.id}>
          <strong>{program.name}</strong> · {Date.parse(program.starts_at)<=stamp&&stamp<Date.parse(program.ends_at)?'Now':'Upcoming'}<br/>
          <time dateTime={program.starts_at}>{clock.format(new Date(program.starts_at))}</time> – <time dateTime={program.ends_at}>{clock.format(new Date(program.ends_at))}</time>
        </li>)}</ul>}
      <button type="button" onClick={()=>setGuide(null)}>Close guide</button>
    </section>}
  </section>;
}
