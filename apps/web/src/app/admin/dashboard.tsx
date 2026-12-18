'use client';

import {useEffect,useState,type FormEvent} from 'react';
import {TmdbCredit} from '../tmdb-credit';
import {request} from '../../lib/account';

type Entry={id:string;name:string;published:boolean;kind:string;slug:string};
type Inventory={items:Entry[];has_next:boolean;industries:{id:string;name:string}[]};
type Source={id:string;kind:string;provider:string;enabled:boolean;rights:string;holder:string;origin:string;license:string;attribution:string;validation:string;verified_at:string|null;expired:boolean;territory:string|null};
type Detail=Entry&{synopsis:string;industry:string;sources:Source[];playables:{id:string;label:string}[];
  has_next:boolean;provider:{id:number;kind:'movie'|'tv';refreshed_at:string;metadata:Record<string,unknown>}|null};
type Rendition={height:number;width:number;target_video_kbps:number;duration_ms:number;size:number;audio_tracks:number;subtitle_tracks:number;validated:boolean};
type RenditionSet={hls?:{segments:number;audio_tracks:number;subtitle_tracks:number};renditions:Rendition[];thumbnail:{size:number};skipped_subtitle_tracks:number};
type Job={id:string;status:string;progress:number;attempts:number;error:string|null;source_id:string|null;rendition_heights:number[]|null;renditions:RenditionSet|null};
type JobPage={items:Job[];has_next:boolean};
type Results={items:{id:number;name:string}[];pages:number};

async function admin<T>(path:string,method='GET',body?:BodyInit,extra?:Record<string,string>):Promise<T>{
  const headers=new Headers(extra);
  if(method!=='GET'){
    headers.set('X-CSRF-Token',(await request<{token:string}>('csrf')).token);
    if(typeof body==='string')headers.set('Content-Type','application/json');
  }
  const response=await fetch('/admin-api/'+path,{method,body,headers,cache:'no-store'});
  const data=await response.json().catch(()=>null);
  if(!response.ok)throw new Error(data?.error?.message??'The request could not be completed.');
  return data as T;
}

export function Dashboard(){
  const [jobs,setJobs]=useState<JobPage>();
  const [jobPage,setJobPage]=useState(1);
  const [jobError,setJobError]=useState(false);
  const [inventory,setInventory]=useState<Inventory>();
  const [page,setPage]=useState(1);
  const [revision,setRevision]=useState(0);
  const [results,setResults]=useState<Results>();
  const [query,setQuery]=useState(''); const [kind,setKind]=useState<'movie'|'tv'>('movie');
  const [feed,setFeed]=useState('search'); const [searchPage,setSearchPage]=useState(1);
  const [industry,setIndustry]=useState('');
  const [region,setRegion]=useState('US');
  const [seasonPage,setSeasonPage]=useState(1);
  const [detail,setDetail]=useState<Detail>();
  const [playablePage,setPlayablePage]=useState(1);
  const [status,setStatus]=useState('');
  const [busy,setBusy]=useState(false);

  useEffect(()=>{
    let active=true;
    void admin<Inventory>('inventory?page='+page).then(data=>{if(active)setInventory(data);})
      .catch(error=>{if(active)setStatus(error.message);});
    return ()=>{active=false;};
  },[page,revision]);

  useEffect(()=>{
    let active=true;
    let loading=false;
    async function refresh(){
      if(loading)return;
      loading=true;
      try{
        const result=await admin<JobPage>('jobs?page='+jobPage);
        if(active){setJobs(result);setJobError(false);}
      }catch{if(active)setJobError(true);}
      finally{loading=false;}
    }
    void refresh();
    const timer=setInterval(()=>{if(document.visibilityState==='visible')void refresh();},4000);
    return ()=>{active=false;clearInterval(timer);};
  },[jobPage,revision]);

  function jobAction(id:string,action:'retry'|'cancel'){
    void act(async()=>{
      await admin('jobs/'+id+'/'+action,'POST','{}');
      setRevision(n=>n+1);
      setStatus(action==='cancel'?'Job cancelled.':'Job queued for retry.');
    });
  }

  async function act(action:()=>Promise<void>){
    setBusy(true);setStatus('');
    try{await action();}catch(error){setStatus(error instanceof Error?error.message:'Administration unavailable.');}
    finally{setBusy(false);}
  }
  async function open(id:string,next=1){
    setDetail(await admin<Detail>('titles/'+id+'?page='+next));
    setPlayablePage(next);
  }
  async function find(next:number){
    await act(async()=>{
      const filter=new URLSearchParams({kind,feed,query,page:String(next)});
      setResults(await admin<Results>('tmdb?'+filter));
      setSearchPage(next);
    });
  }
  async function importTitle(id:number,mediaKind:'movie'|'tv',selectedIndustry:string){
    await act(async()=>{
      const result=await admin<{id:string;more_seasons:boolean}>('tmdb','POST',JSON.stringify({
        kind:mediaKind,provider_id:id,industry:selectedIndustry,region,season_page:seasonPage,
      }));
      await open(result.id);
      setRevision(n=>n+1);
      setStatus(result.more_seasons?'Metadata saved. Select the next season page to import more.':'Metadata saved.');
    });
  }
  function edit(event:FormEvent<HTMLFormElement>){
    event.preventDefault();if(!detail)return;
    const data=new FormData(event.currentTarget);
    const id=detail.id;
    void act(async()=>{
      await admin('titles/'+id,'PATCH',JSON.stringify({
        name:data.get('name'),synopsis:data.get('synopsis'),industry:data.get('industry'),published:data.get('published')==='on',
      }));
      await open(id,playablePage);setRevision(n=>n+1);setStatus('Catalogue changes saved.');
    });
  }
  function upload(event:FormEvent<HTMLFormElement>){
    event.preventDefault();if(!detail)return;
    const data=new FormData(event.currentTarget);
    const file=data.get('file');
    if(!(file instanceof File)||file.size===0||file.size>128*1024*1024){setStatus('Select an MP4 up to 128 MiB.');return;}
    const rights=JSON.stringify({rights_holder:data.get('holder'),license:data.get('license'),
      origin:data.get('origin'),attribution:data.get('attribution'),confirmed:data.get('confirmed')==='on'})
      .replace(/[^\x20-\x7e]/g,c=>'\\u'+c.charCodeAt(0).toString(16).padStart(4,'0'));
    void act(async()=>{
      await admin('uploads/'+data.get('playable')+'?backend='+data.get('backend')+'&transcode='+(data.get('transcode')==='on'),'PUT',file,{
        'Content-Type':'video/mp4','X-StreamX-Provenance':rights,
      });
      setJobPage(1);setRevision(n=>n+1);setStatus('Upload queued for validation.');
    });
  }

  const industries=inventory?.industries??[];
  const industryOptions=industries.map(item=><option key={item.id} value={item.id}>{item.name}</option>);
  return <main className="shelves admin-dashboard"><h1>Administration</h1>
    {status&&<p role="status">{status}</p>}
    <section aria-label="Media jobs"><h2>Media jobs</h2>
      {jobError?<p>Could not refresh job status.</p>:jobs?.items.length?<ul>{jobs.items.map(job=><li key={job.id}>
        <span>{job.id.slice(0,8)} · {job.status==='dead'?'Failed':job.status} · Attempt {job.attempts} of 3</span>
        <progress value={job.progress} max={100} aria-label={'Job progress '+job.id.slice(0,8)}/>
        {job.rendition_heights&&<p>Requested profiles · {job.rendition_heights.map(h=>h+'p').join(', ')}</p>}
        {job.renditions&&<details><summary>Validated renditions</summary>
          {job.renditions.hls&&<p>Adaptive HLS ready · {job.renditions.hls.segments} segments per rendition · {job.renditions.hls.audio_tracks} audio · {job.renditions.hls.subtitle_tracks} subtitles</p>}
          <ul>{job.renditions.renditions.map(row=><li key={row.height}>
            {row.width}×{row.height} · {row.target_video_kbps} kbps target · {(row.duration_ms/1000).toFixed(2)} s · {Math.round(row.size/1024)} KiB · {row.audio_tracks} audio · {row.subtitle_tracks} subtitles
          </li>)}</ul>
          <p>JPEG thumbnail · {Math.round(job.renditions.thumbnail.size/1024)} KiB</p>
          {job.renditions.skipped_subtitle_tracks>0&&<p>{job.renditions.skipped_subtitle_tracks} unsupported subtitle tracks skipped.</p>}
        </details>}
        {job.error&&<p>{job.error}</p>}
        {job.status==='dead'&&<button disabled={busy} onClick={()=>jobAction(job.id,'retry')}>Retry job</button>}
        {['queued','running','dead'].includes(job.status)&&
          <button disabled={busy} onClick={()=>jobAction(job.id,'cancel')}>{job.status==='dead'?'Discard failed job':'Cancel job'}</button>}
      </li>)}</ul>:<p>{jobs?'No media jobs on this page.':'Loading media jobs…'}</p>}
      {jobPage>1&&<button onClick={()=>setJobPage(jobPage-1)}>Previous jobs</button>}
      {jobs?.has_next&&<button onClick={()=>setJobPage(jobPage+1)}>More jobs</button>}
      {detail&&<button disabled={busy} onClick={()=>void act(()=>open(detail.id,playablePage))}>Refresh selected sources</button>}
    </section>
    <section><h2>Catalogue inventory</h2>
     {inventory?<><ul>{inventory.items.map(item=><li key={item.id}>
       <button disabled={busy} onClick={()=>void act(()=>open(item.id))}>{item.name}</button> {item.published?'Published':'Private'}
     </li>)}</ul>
     {page>1&&<button onClick={()=>setPage(page-1)}>Previous titles</button>}
     {inventory.has_next&&<button onClick={()=>setPage(page+1)}>More titles</button>}</>:<p>Inventory unavailable or loading.</p>}
    </section>
    <section><h2>TMDB metadata</h2>
      <TmdbCredit/>
      <form className="account-panel" onSubmit={event=>{event.preventDefault();void find(1);}}>
        <label>Media type<select value={kind} onChange={e=>{setKind(e.target.value==='tv'?'tv':'movie');setResults(undefined);}}><option value="movie">Movies</option><option value="tv">TV series</option></select></label>
        <label>Feed<select value={feed} onChange={e=>setFeed(e.target.value)}><option value="search">Search</option><option value="trending">Trending</option><option value="popular">Popular</option></select></label>
        <label>Title search<input value={query} maxLength={120} onChange={e=>setQuery(e.target.value)}/></label>
        <button disabled={busy}>Find titles</button>
      </form>
      <label>Import industry<select value={industry} onChange={e=>setIndustry(e.target.value)}><option value="">Choose an industry</option>{industryOptions}</select></label>
      <label>Provider region<input maxLength={2} value={region} onChange={e=>setRegion(e.target.value.toUpperCase())}/></label>
      <label>Season page<input type="number" min={1} max={60} value={seasonPage} onChange={e=>setSeasonPage(Number(e.target.value))}/></label>
      {results&&<><ul>{results.items.map(item=><li key={item.id}>{item.name} <button disabled={busy||!industry}
        onClick={()=>void importTitle(item.id,kind,industry)}>Import</button></li>)}</ul>
      {searchPage>1&&<button disabled={busy} onClick={()=>void find(searchPage-1)}>Previous results</button>}
      {searchPage<results.pages&&<button disabled={busy} onClick={()=>void find(searchPage+1)}>Next results</button>}</>}
    </section>
    {detail&&<section><h2>Manage {detail.name}</h2>
      {detail.provider&&<><button disabled={busy} onClick={()=>detail.provider&&void importTitle(detail.provider.id,detail.provider.kind,detail.industry)}>Refresh TMDB metadata</button>
      <details><summary>Imported credits and regional availability · JustWatch</summary>
        <pre>{JSON.stringify(detail.provider.metadata,null,2)}</pre></details></>}
      <form key={JSON.stringify([detail.id,detail.name,detail.synopsis,detail.industry,detail.published])} className="account-panel" onSubmit={edit}>
        <label>Title<input name="name" defaultValue={detail.name} maxLength={180} required/></label>
        <label>Description<textarea name="synopsis" defaultValue={detail.synopsis} maxLength={8000}/></label>
        <label>Industry<select name="industry" defaultValue={detail.industry}>{industryOptions}</select></label>
        <label><input name="published" type="checkbox" defaultChecked={detail.published}/> Published</label>
        <button disabled={busy}>Save catalogue changes</button>
      </form>
      <h3>Media and provenance</h3>
      {detail.sources.length?<ul>{detail.sources.map(source=><li key={source.id}>
        {source.kind} · {source.provider} · {source.validation} · {source.enabled?'Enabled':'Disabled'} · {source.rights}
        {source.expired?' · Expired':''}{source.territory?' · '+source.territory:''}
        <p>{source.holder} · {source.license} · {source.origin} · {source.attribution}</p>
        <button disabled={busy||!source.enabled} onClick={()=>void act(async()=>{
          await admin('sources/'+source.id,'DELETE');await open(detail.id,playablePage);setStatus('Source revoked.');
        })}>Revoke source</button>
      </li>)}</ul>:<p>No registered sources.</p>}
      {playablePage>1&&<button disabled={busy} onClick={()=>void act(()=>open(detail.id,playablePage-1))}>Previous episodes</button>}
      {detail.has_next&&<button disabled={busy} onClick={()=>void act(()=>open(detail.id,playablePage+1))}>More episodes</button>}
      {detail.playables.length>0&&<form className="account-panel" onSubmit={upload}>
        <h3>Register authorized MP4</h3>
        <label>Playable<select name="playable">{detail.playables.map(item=><option key={item.id} value={item.id}>{item.label}</option>)}</select></label>
        <label>Storage<select name="backend"><option value="local">Private local</option><option value="s3">Private S3</option></select></label>
        <label>MP4<input type="file" name="file" accept="video/mp4,.mp4" required/></label>
        <label>Rights holder<input name="holder" maxLength={180} required/></label>
        <label>License<input name="license" maxLength={80} required/></label>
        <label>Origin<input name="origin" maxLength={180} required/></label>
        <label>Attribution<input name="attribution" maxLength={1000}/></label>
        <label><input name="confirmed" type="checkbox" required/> I confirm authorization for playback</label>
        <label><input type="checkbox" name="transcode"/> Generate adaptive HLS and bitrate renditions</label>
        <button disabled={busy}>Queue validation</button>
      </form>}
    </section>}
  </main>;
}
