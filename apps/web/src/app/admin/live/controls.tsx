'use client';
import Link from 'next/link';
import {useEffect,useState,type FormEvent} from 'react';
import {request} from '../../../lib/account';

type Channel={id:string;slug:string;name:string;published:boolean;status:string;broadcast_id:string|null};
type Credential={broadcast_id:string;stream_key:string;publish_before:string};

async function call<T>(path:string,method='GET',body?:object):Promise<T>{
  const headers=new Headers();
  if(method!=='GET')headers.set('X-CSRF-Token',(await request<{token:string}>('csrf')).token);
  if(body)headers.set('Content-Type','application/json');
  const response=await fetch('/admin-api/live/'+path,{method,headers,body:body?JSON.stringify(body):undefined,
    cache:'no-store',signal:AbortSignal.timeout(10000)});
  if(response.status===204)return undefined as T;
  const value=await response.json().catch(()=>null);
  if(!response.ok)throw new Error(response.status===401?'Sign in as an administrator.':
    response.status===403?'Administrator access required.':value?.error?.message??'Live administration unavailable.');
  return value as T;
}

export function LiveAdmin(){
  const [channels,setChannels]=useState<Channel[]>([]);
  const [selected,setSelected]=useState<Channel|null>(null);
  const [credential,setCredential]=useState<Credential|null>(null);
  const [message,setMessage]=useState('');
  const [busy,setBusy]=useState(false);
  useEffect(()=>{
    let active=true;
    void call<Channel[]>('channels').then(items=>{if(active)setChannels(items);})
      .catch((error:Error)=>{if(active)setMessage(error.message);});
    return ()=>{active=false;};
  },[]);

  async function mutate(action:()=>Promise<void>){
    setBusy(true);setMessage('');
    try{await action();setChannels(await call<Channel[]>('channels'));}
    catch(error){setMessage(error instanceof Error?error.message:'Action failed.');}
    finally{setBusy(false);}
  }

  function save(event:FormEvent<HTMLFormElement>){
    event.preventDefault();
    const data=new FormData(event.currentTarget);
    void mutate(async()=>{
      const updated=await call<Channel>('channels'+(selected?'/'+selected.id:''),'POST',{
        name:data.get('name'),slug:data.get('slug'),published:data.get('published')==='on'});
      setSelected(updated);setMessage('Channel saved.');
    });
  }

  return <section className="shelves"><h1>Live channel administration</h1>
    <Link href="/admin">Back to administration</Link>
    {message&&<p role="status">{message}</p>}
    <ul>{channels.map(channel=><li key={channel.id}>
      <button type="button" onClick={()=>{setSelected(channel);setCredential(null);}}>{channel.name}</button> · {channel.status}
      {channel.broadcast_id&&['scheduled','live'].includes(channel.status)&&
        <button type="button" disabled={busy} onClick={()=>void mutate(async()=>{
          await call('broadcasts/'+channel.broadcast_id,'DELETE');setCredential(null);setMessage('Broadcast stopped.');
        })}>Revoke and stop {channel.name}</button>}
    </li>)}</ul>
    <button type="button" onClick={()=>{setSelected(null);setCredential(null);}}>New channel</button>
    <form key={selected?.id??'new'} className="account-panel" onSubmit={save}>
      <label>Channel name <input name="name" required maxLength={100} defaultValue={selected?.name}/></label>
      <label>Channel slug <input name="slug" required maxLength={48} pattern="[a-z0-9]+(-[a-z0-9]+)*" defaultValue={selected?.slug}/></label>
      <label><input name="published" type="checkbox" defaultChecked={selected?.published}/> Published in Live TV</label>
      <button disabled={busy}>Save channel</button>
    </form>
    {selected&&<form className="account-panel" onSubmit={event=>{
      event.preventDefault();
      const data=new FormData(event.currentTarget);
      void mutate(async()=>{
        setCredential(await call<Credential>('channels/'+selected.id+'/broadcast','POST',{
          rights_note:data.get('rights'),authorized:data.get('authorized')==='on'}));
        setMessage('Broadcast scheduled.');
      });
    }}>
      <label>Rights note <input name="rights" required minLength={3} maxLength={300}/></label>
      <label><input name="authorized" type="checkbox" required/> I confirm this stream is authorized.</label>
      <button disabled={busy}>Schedule broadcast</button>
    </form>}
    {credential&&<section aria-label="One-time publisher credential" className="account-panel">
      <p>Use the private RTMP endpoint from setup with this stream path. Expires {new Date(credential.publish_before).toLocaleTimeString()}.</p>
      <label>Publisher stream path <input readOnly value={credential.broadcast_id+'?key='+credential.stream_key}/></label>
      <button type="button" onClick={()=>setCredential(null)}>Hide credential</button>
    </section>}
  </section>;
}
