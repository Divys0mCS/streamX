'use client';
import Link from 'next/link';
import {useEffect,useRef,useState,type FormEvent} from 'react';
import {Player} from '../player';
import {clockMs,playbackState,positionAt,type PlaybackState} from './sync';
import {api} from './api';
import {Chat} from './chat';

type Role='host'|'participant';
type Room={id:string;playable_id:string;role:Role};
type Participant={id:string;display_name:string;role:Role;online:boolean;removed:boolean;muted:boolean;blocked:boolean};
type Created=Room&{invitation:string};

function participants(message:unknown,room:string):Participant[]|null{
  if(!message||typeof message!=='object')return null;
  const event=message as {version?:number;type?:string;room?:Room;participants?:unknown[]};
  if(event.version!==1||event.type!=='snapshot'||event.room?.id!==room||!Array.isArray(event.participants)||event.participants.length>48)return null;
  return event.participants.every((value):value is Participant=>!!value&&typeof value==='object'&&
    'id' in value&&typeof value.id==='string'&&'display_name' in value&&typeof value.display_name==='string'&&
    'online' in value&&typeof value.online==='boolean'&&'role' in value&&(value.role==='host'||value.role==='participant'))
    ?event.participants:null;
}

function Presence({room,port,driftMs,setInvite}:{room:Room;port:number;driftMs:number;setInvite:(code:string)=>void}){
  const {id,role,playable_id}=room;
  const [status,setStatus]=useState('Connecting…');
  const [members,setMembers]=useState<Participant[]>([]);
  const [attempt,setAttempt]=useState(0);
  const [state,setState]=useState<PlaybackState|null>(null);
  const [offset,setOffset]=useState<number|null>(null);
  const [pending,setPending]=useState(false);
  const [notice,setNotice]=useState('');
  const [chatRevision,setChatRevision]=useState<number|null>(null);
  const [ownId,setOwnId]=useState('');
  const [chatPending,setChatPending]=useState(false);
  const socketRef=useRef<WebSocket|null>(null);
  const latest=useRef<PlaybackState|null>(null);
  const inFlight=useRef(false);

  useEffect(()=>{
    const target=new URL('/api/v1/rooms/'+id+'/socket',window.location.href);
    target.protocol=window.location.protocol==='https:'?'wss:':'ws:';
    target.port=String(port);
    const socket=new WebSocket(target);
    socketRef.current=socket;
    let sent=0;
    let bestRtt=Infinity;
    const ping=()=>{
      if(socket.readyState===WebSocket.OPEN){
        sent=Math.round(clockMs());
        socket.send(JSON.stringify({version:1,type:'ping',echo:sent}));
      }
    };
    const timer=window.setInterval(ping,15000);
    socket.onopen=()=>{setStatus('Connected');ping();};
    socket.onmessage=event=>{
      try{
        const message=JSON.parse(event.data);
        if(message.version!==1)return;
        if(message.type==='pong'){
          const received=clockMs();
          const rtt=received-sent;
          if(message.echo===sent&&Number.isSafeInteger(message.server_at_ms)&&rtt>=0&&rtt<=bestRtt+50){
            bestRtt=Math.min(bestRtt,rtt);
            setOffset(message.server_at_ms-(sent+rtt/2));
          }
          return;
        }
        const list=participants(message,id);
        if(list){
          setMembers(list);
          if(Number.isSafeInteger(message.chat_revision))
            setChatRevision(previous=>Math.max(previous??0,message.chat_revision));
        }
        if(message.type==='chat_result'){
          setChatPending(false);
          if(!message.accepted)setNotice('Chat rate limit reached. Try again shortly.');
          return;
        }
        if(!list&&message.type!=='playback_result')return;
        const next=playbackState(message.playback);
        if(next&&(!latest.current||next.sequence>latest.current.sequence)){
          latest.current=next;
          setState(next);
        }
        if(message.type==='playback_result'){
          inFlight.current=false;setPending(false);
          if(!message.accepted)setNotice(message.reason==='stale'?'Room playback changed. Try again.':
            message.reason==='out_of_range'?'Choose a position inside the video.':'Only the host controls room playback.');
        }
      }catch{/* Ignore invalid updates. */}
    };
    socket.onclose=()=>{
      setStatus('Disconnected');setMembers([]);setState(null);setOffset(null);setChatRevision(null);setChatPending(false);
      latest.current=null;inFlight.current=false;setPending(false);window.clearInterval(timer);
    };
    return ()=>{
      window.clearInterval(timer);
      socket.onopen=null;socket.onmessage=null;socket.onclose=null;
      socketRef.current=null;socket.close();
    };
  },[id,port,attempt]);

  function send(action:'play'|'pause'|'seek',positionMs?:number){
    const socket=socketRef.current;
    const current=latest.current;
    if(role!=='host'||inFlight.current||!current||socket?.readyState!==WebSocket.OPEN)return;
    setNotice('');setPending(true);inFlight.current=true;
    socket.send(JSON.stringify({version:1,type:'playback_command',action,
      base_sequence:current.sequence,...(positionMs===undefined?{}:{position_ms:positionMs})}));
  }
  useEffect(()=>{
    let active=true;
    void fetch('/account-api/me',{cache:'no-store'}).then(response=>response.ok?response.json():null)
      .then(user=>{if(active&&typeof user?.id==='string')setOwnId(user.id);}).catch(()=>{});
    return ()=>{active=false;};
  },[]);

  async function manage(path:string,method:string,body?:Record<string,string|boolean>){
    try{
      setNotice('');
      const result=await api<{invitation:string;invitation_expires_at:string}|undefined>('/'+id+path,method,body);
      if(path==='/invitation'){
        setInvite(result?.invitation??'');
        setNotice(result?'Invitation expires at '+new Date(result.invitation_expires_at).toLocaleTimeString()+'.':'Invitation revoked.');
      }
      if(path.endsWith('/remove'))setInvite('');
    }catch(error){setNotice(error instanceof Error?error.message:'Room request failed.');}
  }

  function sendChat(text:string){
    const socket=socketRef.current;
    if(socket?.readyState!==WebSocket.OPEN||chatPending)return false;
    setNotice('');setChatPending(true);
    socket.send(JSON.stringify({version:1,type:'chat_send',text}));
    return true;
  }

  return <section aria-label="Participants">
    <h2>Participants</h2><p role="status">{status}</p>
    {status==='Disconnected'&&<button type="button" onClick={()=>{setStatus('Connecting…');setAttempt(attempt+1);}}>Reconnect</button>}
    {role==='host'&&<div className="chips">
      <button type="button" onClick={()=>void manage('/invitation','POST')}>New invitation</button>
      <button type="button" onClick={()=>void manage('/invitation','DELETE')}>Revoke invitation</button>
    </div>}
    <ul>{members.map(member=><li key={member.id}>
      <span>{member.display_name} · {member.role} · {member.removed?'Removed':member.online?'Online':'Offline'}</span>
      {ownId&&member.id!==ownId&&!member.removed&&<div className="chips">
        <button type="button" aria-pressed={member.muted} onClick={()=>void manage('/members/'+member.id+'/preference','POST',{muted:!member.muted,blocked:member.blocked})}>{member.muted?'Unmute':'Mute'} {member.display_name}</button>
        <button type="button" aria-pressed={member.blocked} onClick={()=>void manage('/members/'+member.id+'/preference','POST',{muted:member.muted,blocked:!member.blocked})}>{member.blocked?'Unblock':'Block'} {member.display_name}</button>
      </div>}
      {role==='host'&&member.role==='participant'&&<button type="button" onClick={()=>void manage('/members/'+member.id+'/'+(member.removed?'restore':'remove'),'POST')}>{member.removed?'Allow rejoining for':'Remove'} {member.display_name}</button>}
    </li>)}</ul>
    {chatRevision!==null&&<Chat room={id} revision={chatRevision} ownId={ownId} host={role==='host'} pending={chatPending} send={sendChat}/>}
    {state&&<p>Room playback · {state.playing?'Playing':'Paused'} · Revision {state.sequence}</p>}
    {notice&&<p role="status">{notice}</p>}
    {role==='host'&&<div className="account-panel" aria-label="Room playback controls">
      <button type="button" disabled={!state||pending} onClick={()=>send('play')}>Play for everyone</button>
      <button type="button" disabled={!state||pending} onClick={()=>send('pause')}>Pause for everyone</button>
      <form onSubmit={event=>{
        event.preventDefault();
        const value=Number(new FormData(event.currentTarget).get('position'));
        if(Number.isFinite(value))send('seek',Math.round(value*1000));
      }}>
        <label>Seek position in seconds <input name="position" type="number" min="0" max="86400" step="0.01" required
          placeholder={state?String(Math.floor(positionAt(state,clockMs()+(offset??0)))):undefined}/></label>
        <button disabled={!state||pending}>Seek for everyone</button>
      </form>
    </div>}
    <Player playable={playable_id} synchronization={{state:offset===null?null:state,offsetMs:offset??0,driftMs}}/>
  </section>;
}

export function Rooms({playable,port,driftMs}:{playable:string|null;port:number;driftMs:number}){
  const [rooms,setRooms]=useState<Room[]>([]);
  const [current,select]=useState<Room|null>(null);
  const [invite,setInvite]=useState('');
  const [code,setCode]=useState('');
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  useEffect(()=>{
    let active=true;
    api<Room[]>().then(list=>{if(active)setRooms(list);}).catch((reason:Error)=>{if(active)setError(reason.message);});
    return ()=>{active=false;};
  },[]);
  async function change(action:()=>Promise<void>){
    setBusy(true);setError('');
    try{await action();}catch(reason){setError(reason instanceof Error?reason.message:'Room request failed.');}
    finally{setBusy(false);}
  }
  function show(room:Room){
    select(room);
    setRooms(existing=>existing.some(item=>item.id===room.id)?existing:[room,...existing]);
  }
  function join(event:FormEvent){
    event.preventDefault();
    void change(async()=>{const room=await api<Room>('/join','POST',{invitation:code.trim()});setInvite('');setCode('');show(room);});
  }
  return <div className="shelves"><h1>Private watch parties</h1>
    <p>Invite people to a private room. The host controls the room timeline. Each viewer has their own player and media connection.</p>
    {error&&<p role="alert">{error} <Link href="/login">Sign in</Link></p>}
    {playable?<button className="button" type="button" disabled={busy} onClick={()=>void change(async()=>{
      const room=await api<Created>('','POST',{playable_id:playable});setInvite(room.invitation);show(room);
    })}>Create private room</button>:<p><Link href="/movies">Choose a playable title to host a room</Link></p>}
    <form className="account-panel" onSubmit={join}>
      <label>Invitation code <input required minLength={43} maxLength={43} value={code} onChange={event=>setCode(event.target.value)}/></label>
      <button className="button" disabled={busy}>Join room</button>
    </form>
    <section aria-label="Your rooms"><h2>Your rooms</h2>
      {rooms.length===0&&<p>No open rooms.</p>}
      <ul>{rooms.map(room=><li key={room.id}><button type="button" onClick={()=>{setInvite('');select(room);}}>Open room {room.id.slice(0,8)} · {room.role}</button></li>)}</ul>
    </section>
    {current&&<section aria-label="Current room">
      <h2>Room {current.id.slice(0,8)}</h2>
      {invite&&<label>Share this invitation code <input readOnly value={invite} onFocus={event=>event.currentTarget.select()}/></label>}
      <Presence key={current.id} room={current} port={port} driftMs={driftMs} setInvite={setInvite}/>
      <button className="button" disabled={busy} onClick={()=>void change(async()=>{
        const path='/'+current.id;
        await api(path+(current.role==='host'?'':'/leave'),current.role==='host'?'DELETE':'POST');
        setRooms(existing=>existing.filter(room=>room.id!==current.id));select(null);setInvite('');
      })}>{current.role==='host'?'Close room':'Leave room'}</button>
    </section>}
  </div>;
}
