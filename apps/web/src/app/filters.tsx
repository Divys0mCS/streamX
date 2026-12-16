'use client';
import {useRouter} from 'next/navigation';
import {useState,useTransition} from 'react';
import {choices,fields,label,parameters,sorts,type Field,type Query,type References,type Scope} from '../lib/discovery';

export function Filters({path,query,refs,scope}:{path:string;query:Query;refs:References;scope:Scope}){
 const router=useRouter();
 const [pending,start]=useTransition();
 const [text,setText]=useState(query.q);
 const visible=(Object.keys(fields) as Field[]).filter(field=>!(field==='industry'&&scope.industry)&&!(field==='type'&&scope.type));
 function change(update:Record<string,string>){
  const params=parameters(query);
  params.delete('page');
  for (const [name,value] of Object.entries(update)) {
   if(value) params.set(name,value);
   else params.delete(name);
  }
  start(()=>router.push('/'+path+(params.size?'?'+params:''),{scroll:false}));
 }
 function toggle(genre:string){
  change({genres:(query.selected.includes(genre)?query.selected.filter(item=>item!==genre):[...query.selected,genre]).join(',')});
 }
 return <div className="filter" aria-busy={pending}>
 {path==='search'&&<form onSubmit={event=>{event.preventDefault();change({q:text});}}>
  <label htmlFor="query">Search catalogue</label><div className="search">
   <input id="query" maxLength={120} value={text} onChange={event=>setText(event.target.value)} placeholder="Title, genre or keyword"/>
   <button className="button" disabled={pending}>Search</button>
  </div></form>}
 <div className="chips" aria-label="Genres">{refs.genres.map(g=><button type="button" key={g.slug} aria-pressed={query.selected.includes(g.slug)} disabled={pending} onClick={()=>toggle(g.slug)}>{g.name}</button>)}</div>
 <details><summary>Advanced filters</summary><div className="selects">{visible.map(f=><label key={f}>{fields[f]}
  <select aria-label={fields[f]} disabled={pending} value={query.filters[f]} onChange={event=>change({[f]:event.target.value})}>
   <option value="">Any</option>{choices(f,refs).map(v=><option key={v.slug} value={v.slug}>{v.name}</option>)}
  </select></label>)}</div></details>
 <div className="toolbar"><label>Sort by <select aria-label="Sort by" disabled={pending} value={query.sort} onChange={event=>change({sort:event.target.value})}>
  {Object.entries(sorts).map(([v,name])=><option key={v} value={v}>{name}</option>)}</select></label>
  <label>Page size <select aria-label="Page size" disabled={pending} value={query.size} onChange={event=>change({page_size:event.target.value})}>
   {[...new Set([2,10,20,50,query.size])].sort((a,b)=>a-b).map(size=><option key={size}>{size}</option>)}
  </select></label>
  <button disabled={pending} onClick={()=>{setText('');start(()=>router.push('/'+path,{scroll:false}));}}>Clear all</button>
  {pending&&<span role="status">Updating catalogue…</span>}
 </div>
 <div className="chips">{query.selected.map(g=><button disabled={pending} key={g} onClick={()=>toggle(g)}>Remove {label(g,refs)} ×</button>)}
  {visible.filter(f=>query.filters[f]).map(f=><button disabled={pending} key={f} onClick={()=>change({[f]:''})}>Remove {fields[f]}: {label(query.filters[f],refs)} ×</button>)}
 </div>
 </div>;
}
