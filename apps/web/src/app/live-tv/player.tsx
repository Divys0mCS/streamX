'use client';
import Link from 'next/link';
import {useEffect,useRef,useState} from 'react';
import {currentUser} from '../../lib/account';

type Channel={id:string;name:string;slug:string;status:string;broadcast_id:string|null};

export function LiveTv(){
  const [channels,setChannels]=useState<Channel[]|null>(null);
  const [status,setStatus]=useState('');
  const [reference,setReference]=useState('');
  const video=useRef<HTMLVideoElement>(null);

  async function refresh(){
    try{
      const response=await fetch('/live-api/channels',{cache:'no-store'});
      if(!response.ok)throw new Error();
      setChannels(await response.json());
      setStatus('');
    }catch{setStatus('Live TV is temporarily unavailable.');}
  }
  useEffect(()=>{
    let active=true;
    const load=async()=>{
      try{
        const response=await fetch('/live-api/channels',{cache:'no-store',signal:AbortSignal.timeout(8000)});
        if(!response.ok)throw new Error();
        const data=await response.json();
        if(active)setChannels(data);
      }catch{if(active)setStatus('Live TV is temporarily unavailable.');}
    };
    void load();
    const interval=window.setInterval(()=>void load(),5000);
    return ()=>{active=false;window.clearInterval(interval);};
  },[]);

  useEffect(()=>{
    const element=video.current;
    if(!element||!reference)return;
    let active=true;
    let destroy:(()=>void)|undefined;
    const attach=async()=>{
      if(element.canPlayType('application/vnd.apple.mpegurl')){
        element.src=reference;
        return;
      }
      const {default:Hls}=await import('hls.js');
      if(!active)return;
      if(!Hls.isSupported()){setStatus('This browser does not support live HLS playback.');return;}
      const player=new Hls({enableWorker:false,liveSyncDurationCount:2,maxBufferLength:12,backBufferLength:12});
      destroy=()=>player.destroy();
      player.on(Hls.Events.ERROR,(_,data)=>{
        if(data.fatal&&active){setStatus('Live playback ended or is unavailable.');player.stopLoad();}
      });
      player.loadSource(reference);
      player.attachMedia(element);
    };
    void attach().catch(()=>{if(active)setStatus('Unable to load the live player.');});
    return ()=>{active=false;destroy?.();element.pause();element.removeAttribute('src');element.load();};
  },[reference]);

  async function watch(channel:Channel){
    try{
      if(!await currentUser()){setStatus('Sign in to watch live TV.');return;}
      const id=channel.broadcast_id;
      if(!id||!/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(id))throw new Error();
      setStatus('Loading live stream…');setReference('/live-api/broadcasts/'+id+'/live.m3u8');
    }catch{setStatus('Unable to open the live stream.');}
  }

  return <section className="shelves playback"><h1>Live TV</h1>
    {status&&<p role="status">{status} {status.startsWith('Sign in')&&<Link href="/login?next=/live-tv">Sign in</Link>}</p>}
    {reference&&<div>
      <video key={reference} ref={video} controls playsInline aria-label="Live HLS player"
        onLoadedData={()=>setStatus('Live stream ready. Press Play.')}
        onPlaying={()=>setStatus('Live playback')}
        onError={()=>setStatus('Live playback ended or is unavailable.')}/>
      <button type="button" onClick={()=>{setReference('');setStatus('');}}>Close player</button>
    </div>}
    <button type="button" onClick={()=>void refresh()}>Refresh channels</button>
    {channels===null&&!status&&<p>Loading channels…</p>}
    {channels?.length===0&&<p>No published live channels.</p>}
    <ul>{channels?.map(channel=><li key={channel.id}>
      <h2>{channel.name}</h2><p>{channel.status}</p>
      {channel.status==='live'&&<button type="button" onClick={()=>void watch(channel)}>Watch {channel.name}</button>}
    </li>)}</ul>
  </section>;
}
