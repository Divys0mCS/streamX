'use client';
import Link from 'next/link';
import {useEffect,useState,type FormEvent} from 'react';
import {request} from '../../../lib/account';

type Channel={id:string;slug:string;name:string;published:boolean;status:string;broadcast_id:string|null;archive_until:string|null;replay_job_id:string|null};
type Program={id:string;name:string;starts_at:string;ends_at:string};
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
  const [archives,setArchives]=useState<Channel[]>([]);
  const [selected,setSelected]=useState<Channel|null>(null);
  const [credential,setCredential]=useState<Credential|null>(null);
  const [message,setMessage]=useState('');
  const [busy,setBusy]=useState(false);
  const [programs,setPrograms]=useState<Program[]>([]);
  useEffect(()=>{
    let active=true;
    void Promise.all([call<Channel[]>('channels'),call<Channel[]>('replays')])
      .then(([items,replays])=>{if(active){setChannels(items);setArchives(replays);}})
      .catch((error:Error)=>{if(active)setMessage(error.message);});
    return ()=>{active=false;};
  },[]);

  useEffect(()=>{
    if(!selected)return;
    let active=true;
    void call<Program[]>('channels/'+selected.id+'/programs').then(rows=>{if(active)setPrograms(rows);})
      .catch((error:Error)=>{if(active)setMessage(error.message);});
    return ()=>{active=false;};
  },[selected]);

  async function mutate(action:()=>Promise<void>){
    setBusy(true);setMessage('');
    try{await action();const [items,replays]=await Promise.all([call<Channel[]>('channels'),call<Channel[]>('replays')]);
      setChannels(items);setArchives(replays);}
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
      <button type="button" onClick={()=>{setPrograms([]);setSelected(channel);setCredential(null);}}>{channel.name}</button> · {channel.status}
      {channel.broadcast_id&&['scheduled','live'].includes(channel.status)&&
        <button type="button" disabled={busy} onClick={()=>void mutate(async()=>{
          await call('broadcasts/'+channel.broadcast_id,'DELETE');setCredential(null);setMessage('Broadcast stopped. Refresh to check replay availability.');
        })}>Revoke and stop {channel.name}</button>}
    </li>)}</ul>
    <button type="button" disabled={busy} onClick={()=>void mutate(async()=>{})}>Refresh channels</button>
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
          rights_note:data.get('rights'),authorized:data.get('authorized')==='on',archive_replay:data.get('archive')==='on'}));
        setMessage('Broadcast scheduled.');
      });
    }}>
      <label>Rights note <input name="rights" required minLength={3} maxLength={300}/></label>
      <label><input name="authorized" type="checkbox" required/> I confirm this stream is authorized.</label>
      <label><input name="archive" type="checkbox"/> Retain a private replay excerpt for approval</label>
      <button disabled={busy}>Schedule broadcast</button>
    </form>}
    {selected&&<section className="account-panel" aria-label="Edit program guide"><h2>Program guide</h2>
      <p>Times are interpreted in your local browser timezone.</p>
      <ul>{programs.map(program=><li key={program.id}>{program.name} · {new Date(program.starts_at).toLocaleString()} – {new Date(program.ends_at).toLocaleString()}
        <button type="button" disabled={busy} onClick={()=>void mutate(async()=>{
          await call('channels/'+selected.id+'/programs/'+program.id,'DELETE');
          setPrograms(rows=>rows.filter(row=>row.id!==program.id));
        })}>Remove {program.name}</button>
      </li>)}</ul>
      <form onSubmit={event=>{
        event.preventDefault();
        const data=new FormData(event.currentTarget);
        void mutate(async()=>{
          const item=await call<Program>('channels/'+selected.id+'/programs','POST',{
            name:data.get('name'),starts_at:new Date(String(data.get('start'))).toISOString(),
            ends_at:new Date(String(data.get('end'))).toISOString(),
          });
          setPrograms(rows=>[...rows,item].sort((a,b)=>a.starts_at.localeCompare(b.starts_at)));
        });
      }}>
        <label>Program name <input name="name" required maxLength={120}/></label>
        <label>Starts at <input name="start" type="datetime-local" required/></label>
        <label>Ends at <input name="end" type="datetime-local" required/></label>
        <button disabled={busy}>Add program</button>
      </form>
    </section>}
    {archives.map(channel=><form key={channel.broadcast_id}
      className="account-panel" aria-label={'Approve replay for '+channel.name} onSubmit={event=>{
        event.preventDefault();
        const data=new FormData(event.currentTarget);
        void mutate(async()=>{
          const replay=await call<{job_id:string}>('broadcasts/'+channel.broadcast_id+'/replay','POST',{
            playable_id:data.get('playable'),rights_holder:data.get('holder'),license:data.get('license'),
            origin:data.get('origin'),confirmed:data.get('confirm')==='on',
          });
          setMessage('Replay queued as media job '+replay.job_id+'.');
        });
      }}>
      <h2>Replay approval · {channel.name}</h2>
      <p>Expires {new Date(channel.archive_until!).toLocaleString()}. Use an existing VOD playable ID.</p>
      <label>VOD playable ID <input name="playable" required maxLength={36}/></label>
      <label>Replay rights holder <input name="holder" required maxLength={180}/></label>
      <label>Replay license <input name="license" required maxLength={80}/></label>
      <label>Replay origin <input name="origin" required maxLength={180}/></label>
      <label><input name="confirm" type="checkbox" required/> I confirm rights to publish this as VOD.</label>
      <button disabled={busy}>Approve and queue replay</button>
    </form>)}
    {credential&&<section aria-label="One-time publisher credential" className="account-panel">
      <p>Use the private RTMP endpoint from setup with this stream path. Expires {new Date(credential.publish_before).toLocaleTimeString()}.</p>
      <label>Publisher stream path <input readOnly value={credential.broadcast_id+'?key='+credential.stream_key}/></label>
      <button type="button" onClick={()=>setCredential(null)}>Hide credential</button>
    </section>}
  </section>;
}
