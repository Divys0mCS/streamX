'use client';

import {useEffect,useState,type FormEvent} from 'react';
import {api} from './api';

type Message={id:number;author_id:string;author:string;text:string;sent_at:string;reports:number};
type Page={items:Message[];before:number|null};

export function Chat({room,revision,ownId,host,pending,send}:{
  room:string;revision:number;ownId:string;host:boolean;pending:boolean;send:(text:string)=>boolean;
}){
  const [page,setPage]=useState<Page|null>(null);
  const [cursor,setCursor]=useState<number|null>(null);
  const [review,setReview]=useState(false);
  const [draft,setDraft]=useState('');
  const [error,setError]=useState('');
  const [feedback,setFeedback]=useState('');
  useEffect(()=>{
    let active=true;
    const query=new URLSearchParams();
    if(cursor)query.set('before',String(cursor));
    if(review)query.set('review','true');
    void api<Page>('/'+room+'/chat?'+query).then(result=>{
      if(active){setPage(result);setError('');}
    }).catch((reason:Error)=>{if(active){setPage(null);setError(reason.message);}});
    return ()=>{active=false;};
  },[room,revision,cursor,review]);

  async function action(message:number,remove:boolean,reason?:string){
    setError('');setFeedback('');
    try{
      await api('/'+room+'/chat/'+message+(remove?'':'/report'),remove?'DELETE':'POST',reason?{reason}:undefined);
      setFeedback(remove?'Message removed.':'Report sent to the host.');
    }catch(problem){setError(problem instanceof Error?problem.message:'Chat action failed.');}
  }
  function submit(event:FormEvent){
    event.preventDefault();
    const text=draft.trim();
    if(text&&send(text)){setDraft('');setCursor(null);setReview(false);}
  }
  return <section aria-label="Room chat" className="account-panel">
    <h3>Room chat</h3>
    {host&&<button type="button" aria-pressed={review} onClick={()=>{setPage(null);setReview(!review);setCursor(null);}}>{review?'Show chat':'Review reported messages'}</button>}
    {error&&<p role="alert">{error}</p>}
    {feedback&&<p role="status">{feedback}</p>}
    <ol aria-live="polite" aria-label={review?'Reported messages':'Chat messages'}>
      {[...(page?.items??[])].reverse().map(message=><li key={message.id}>
        <strong>{message.author}</strong> <time dateTime={message.sent_at}>{new Date(message.sent_at).toLocaleTimeString()}</time>
        <p style={{overflowWrap:'anywhere'}}>{message.text}</p>
        {host&&message.reports>0&&<p>Reports: {message.reports}</p>}
        {host&&<button type="button" onClick={()=>void action(message.id,true)}>Remove message</button>}
        {ownId&&message.author_id!==ownId&&<form onSubmit={event=>{
          event.preventDefault();
          void action(message.id,false,String(new FormData(event.currentTarget).get('reason')));
        }}>
          <label>Report reason <select name="reason"><option value="abuse">Abuse</option><option value="spam">Spam</option><option value="other">Other</option></select></label>
          <button type="submit">Report message</button>
        </form>}
      </li>)}
    </ol>
    {page?.items.length===0&&<p>{review?'No reported messages.':'No messages on this page.'}</p>}
    {cursor!==null&&<button type="button" onClick={()=>{setCursor(null);setPage(null);}}>Newest messages</button>}
    {page?.before&&<button type="button" onClick={()=>{setCursor(page.before);setPage(null);}}>Older messages</button>}
    <form onSubmit={submit}>
      <label>Chat message <input required maxLength={240} value={draft} onChange={event=>setDraft(event.target.value)}/></label>
      <button type="submit" disabled={pending||!draft.trim()}>Send message</button>
    </form>
  </section>;
}
