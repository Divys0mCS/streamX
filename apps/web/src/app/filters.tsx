'use client';
import {useRouter} from 'next/navigation';
import {useState,useTransition} from 'react';
import {fields,genres,key,label,options,sortOptions,type Field,type parse} from '../lib/catalogue';

export function Filters({path,query}:{path:string;query:ReturnType<typeof parse>}){
 const router=useRouter();
 const [pending,start]=useTransition();
 const [text,setText]=useState(query.q);
 function change(update:Record<string,string>){
  const parameters=new URLSearchParams(window.location.search);
  for (const [name, value] of Object.entries(update)) {
   if (value) parameters.set(name, value);
   else parameters.delete(name);
  }
  const target=parameters.toString();
  start(()=>router.push('/'+path+(target?'?'+target:''),{scroll:false}));
 }
 function toggle(g:string){
  change({genres:(query.selected.includes(g)?query.selected.filter(item=>item!==g):[...query.selected,g]).join(',')});
 }
 return <div className="filter" aria-busy={pending}>
 {path==='search'&&<form onSubmit={e=>{e.preventDefault();change({q:text});}}><label htmlFor="query">Search catalogue</label><div className="search"><input id="query" maxLength={120} value={text} onChange={e=>setText(e.target.value)} placeholder="Title, genre or keyword"/><button className="button">Search</button></div></form>}
 <div className="chips" aria-label="Genres">{genres.map(g=><button type="button" key={g} aria-pressed={query.selected.includes(key(g))} disabled={pending} onClick={()=>toggle(key(g))}>{g}</button>)}</div>
 <details><summary>Advanced filters</summary><div className="selects">{(Object.keys(fields) as Field[]).map(f=><label key={f}>{fields[f]}<select aria-label={fields[f]} disabled={pending} value={query.filters[f]} onChange={e=>change({[f]:e.target.value})}><option value="">Any</option>{options(f).map(v=><option key={v} value={v}>{label(v)}</option>)}</select></label>)}</div></details>
 <div className="toolbar"><label>Sort by <select aria-label="Sort by" disabled={pending} value={query.sort} onChange={e=>change({sort:e.target.value})}>{Object.entries(sortOptions).map(([v,name])=><option key={v} value={v}>{name}</option>)}</select></label>
 <button onClick={()=>{setText('');start(()=>router.push('/'+path,{scroll:false}));}}>Clear all</button>{pending&&<span role="status">Updating catalogue…</span>}</div>
 <div className="chips">{query.selected.map(g=><button key={g} onClick={()=>toggle(g)}>Remove {label(g)} ×</button>)}{(Object.keys(fields) as Field[]).filter(f=>query.filters[f]).map(f=><button key={f} onClick={()=>change({[f]:''})}>Remove {fields[f]}: {label(query.filters[f])} ×</button>)}</div>
 </div>;
}
