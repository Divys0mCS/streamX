'use client';
import Link from 'next/link';
import {useEffect,useState,type FormEvent} from 'react';
import {request} from '../../lib/account';

type Role='host'|'participant';
type Room={id:string;playable_id:string;role:Role};
type Participant={id:string;display_name:string;role:Role;online:boolean};
type Created=Room&{invitation:string};

async function api<T>(path='',method='GET',body?:Record<string,string>):Promise<T>{
  const headers=new Headers();
  if(method!=='GET'){
    const {token}=await request<{token:string}>('csrf');
    headers.set('X-CSRF-Token',token);
    if(body)headers.set('Content-Type','application/json');
  }
  const result=await fetch('/room-api'+path,{method,headers,cache:'no-store',
    body:body?JSON.stringify(body):undefined,signal:AbortSignal.timeout(10000)});
  const data=result.status===204?undefined:await result.json().catch(()=>undefined);
  if(!result.ok)throw new Error(result.status===401?'Sign in to use private rooms.':
    typeof data?.error?.message==='string'?data.error.message:'Room request failed.');
  return data as T;
}

function participants(message:unknown,room:string):Participant[]|null{
  if(!message||typeof message!=='object')return null;
  const event=message as {version?:number;type?:string;room?:Room;participants?:unknown[]};
  if(event.version!==1||event.type!=='snapshot'||event.room?.id!==room||!Array.isArray(event.participants)||event.participants.length>12)return null;
  return event.participants.every((value):value is Participant=>!!value&&typeof value==='object'&&
    'id' in value&&typeof value.id==='string'&&'display_name' in value&&typeof value.display_name==='string'&&
    'online' in value&&typeof value.online==='boolean'&&'role' in value&&(value.role==='host'||value.role==='participant'))
    ?event.participants:null;
}

function Presence({id,port}:{id:string;port:number}){
  const [status,setStatus]=useState('Connecting…');
  const [members,setMembers]=useState<Participant[]>([]);
  const [attempt,setAttempt]=useState(0);
  useEffect(()=>{
    const target=new URL('/api/v1/rooms/'+id+'/socket',window.location.href);
    target.protocol=window.location.protocol==='https:'?'wss:':'ws:';
    target.port=String(port);
    const socket=new WebSocket(target);
    const ping=()=>{if(socket.readyState===WebSocket.OPEN)socket.send(JSON.stringify({version:1,type:'ping'}));};
    const timer=window.setInterval(ping,15000);
    socket.onopen=()=>setStatus('Connected');
    socket.onmessage=event=>{
      try{const list=participants(JSON.parse(event.data),id);if(list)setMembers(list);}catch{/* Ignore invalid updates. */}
    };
    socket.onclose=()=>{setStatus('Disconnected');setMembers([]);window.clearInterval(timer);};
    return ()=>{
      window.clearInterval(timer);
      socket.onopen=null;socket.onmessage=null;socket.onclose=null;
      socket.close();
    };
  },[id,port,attempt]);
  return <section aria-label="Participants">
    <h2>Participants</h2><p role="status">{status}</p>
    {status==='Disconnected'&&<button type="button" onClick={()=>{setStatus('Connecting…');setAttempt(attempt+1);}}>Reconnect</button>}
    <ul>{members.map(member=><li key={member.id}>{member.display_name} · {member.role} · {member.online?'Online':'Offline'}</li>)}</ul>
  </section>;
}

export function Rooms({playable,port}:{playable:string|null;port:number}){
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
    <p>Invite people to a private room. Each participant controls their own playback.</p>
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
      <Presence key={current.id} id={current.id} port={port}/>
      <p><Link href={'/watch/'+current.playable_id} target="_blank" rel="noopener">Open playback in a new tab</Link></p>
      <button className="button" disabled={busy} onClick={()=>void change(async()=>{
        const path='/'+current.id;
        await api(path+(current.role==='host'?'':'/leave'),current.role==='host'?'DELETE':'POST');
        setRooms(existing=>existing.filter(room=>room.id!==current.id));select(null);setInvite('');
      })}>{current.role==='host'?'Close room':'Leave room'}</button>
    </section>}
  </div>;
}
