'use client';

import Link from 'next/link';
import {useEffect,useState} from 'react';
import {AccountError,request} from '../lib/account';

type Saved={id:string;name:string;slug:string;content_type:string};
type History=Saved&{playable_id:string;position_ms:number;duration_ms:number;completed:boolean;season:number|null;episode:number|null};
type Page<T>={items:T[];has_next:boolean};
type Result<T>={state:'loading'}|{state:'anonymous'}|{state:'error'}|{state:'ready';value:T};

function useLibrary<T>(path:string){
  const [result,setResult]=useState<Result<T>>({state:'loading'});
  const [refresh,setRefresh]=useState(0);
  useEffect(()=>{
    let revision=0;
    const load=async()=>{
      const run=++revision;
      setResult({state:'loading'});
      try{
        const value=await request<T>('library/'+path);
        if(run===revision)setResult({state:'ready',value});
      }catch(error){
        if(run===revision)setResult({state:error instanceof AccountError&&error.status===401?'anonymous':'error'});
      }
    };
    void load();
    window.addEventListener('streamx-account',load);
    window.addEventListener('streamx-library',load);
    return ()=>{
      revision++;
      window.removeEventListener('streamx-account',load);
      window.removeEventListener('streamx-library',load);
    };
  },[path,refresh]);
  return {result,retry:()=>setRefresh(value=>value+1)};
}

async function update(path:string,method:'PUT'|'DELETE'){
  const {token}=await request<{token:string}>('csrf');
  await request('library/'+path,{method,headers:{'X-CSRF-Token':token}});
  window.dispatchEvent(new Event('streamx-library'));
}

function titleLink(item:Saved){
  const section=item.content_type==='series'?'series':item.content_type==='tv'?'tv-shows':'movies';
  return '/'+section+'/'+item.slug;
}

export function WatchlistButton({id}:{id:string}){
  const {result,retry}=useLibrary<{saved:boolean}>('watchlist/'+id);
  const [pending,setPending]=useState(false);
  const [error,setError]=useState('');
  if(result.state==='anonymous')return <p><Link href="/login">Sign in to save this title</Link></p>;
  if(result.state==='loading')return <p role="status">Checking watchlist…</p>;
  if(result.state==='error')return <p>Watchlist unavailable. <button onClick={retry}>Retry</button></p>;
  const saved=result.value.saved;
  return <div className="library-actions">
    <button className="button" type="button" disabled={pending} onClick={async()=>{
      setPending(true);setError('');
      try{await update('watchlist/'+id,saved?'DELETE':'PUT');}
      catch{setError('Watchlist could not be updated. Try again.');}
      finally{setPending(false);}
    }}>{saved?'Remove from watchlist':'Add to watchlist'}</button>
    {error&&<p role="alert">{error}</p>}
  </div>;
}

function ListState({state,retry}:{state:'loading'|'anonymous'|'error';retry:()=>void}){
  if(state==='anonymous')return <p><Link href="/login">Sign in</Link> to see your library.</p>;
  if(state==='error')return <p role="alert">Library unavailable. <button onClick={retry}>Retry</button></p>;
  return <p role="status">Loading your library…</p>;
}

function Pager({page,next,setPage}:{page:number;next:boolean;setPage:(page:number)=>void}){
  return page>1||next?<div className="library-actions">
    {page>1&&<button onClick={()=>setPage(page-1)}>Previous page</button>}
    <span>Page {page}</span>
    {next&&page<100&&<button onClick={()=>setPage(page+1)}>Next page</button>}
  </div>:null;
}

export function WatchlistPage(){
  const [page,setPage]=useState(1);
  const {result,retry}=useLibrary<Page<Saved>>('watchlist?page='+page);
  return <section className="shelves"><h1>Watchlist</h1>
    {result.state==='ready'?<>
      {result.value.items.length?<ul className="library-list">{result.value.items.map(item=>
        <li key={item.id}><Link href={titleLink(item)}>{item.name}</Link><WatchlistButton id={item.id}/></li>)}</ul>:<p>No saved titles on this page.</p>}
      <Pager page={page} next={result.value.has_next} setPage={setPage}/>
    </>:<ListState state={result.state} retry={retry}/>}
  </section>;
}

export function HistoryList({mode='all',manage=false}:{mode?:'all'|'continue';manage?:boolean}){
  const [page,setPage]=useState(1);
  const [pending,setPending]=useState(false);
  const [error,setError]=useState('');
  const {result,retry}=useLibrary<Page<History>>('history?mode='+mode+'&page='+page+'&size='+(manage?20:5));
  if(result.state==='anonymous'&&!manage)return null;
  const heading=manage?'Viewing history':mode==='continue'?'Continue Watching':'Recently Watched';
  return <section aria-label={heading}><h2>{heading}</h2>
    {result.state==='ready'?<>
      {result.value.items.length?<ul className="library-list">{result.value.items.map(item=>
        <li key={item.playable_id}>
          <Link href={titleLink(item)}>{item.name}{item.season!==null&&' · S'+item.season+' E'+item.episode}</Link>
          <progress aria-label={'Progress for '+item.name} max={item.duration_ms} value={item.position_ms}/>
          <div className="library-actions"><span>{item.completed?'Completed':Math.floor(item.position_ms/1000)+' s watched'}</span>
            <Link href={'/watch/'+item.playable_id}>{item.completed?'Watch again':'Resume'}</Link>
            {manage&&<button disabled={pending} onClick={async()=>{
              setPending(true);setError('');
              try{await update('history/'+item.playable_id,'DELETE');}
              catch{setError('History entry could not be removed. Try again.');}
              finally{setPending(false);}
            }}>Remove from history</button>}
          </div>
        </li>)}</ul>:<p>{mode==='continue'?'No unfinished viewing on this page.':'No viewing history on this page.'}</p>}
      {manage&&<Pager page={page} next={result.value.has_next} setPage={setPage}/>}
    </>:<ListState state={result.state} retry={retry}/>}
    {error&&<p role="alert">{error}</p>}
  </section>;
}
