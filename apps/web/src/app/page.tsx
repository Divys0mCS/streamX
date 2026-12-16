import Link from 'next/link';
import {Cards,Hero} from './cards';
import {list,references} from '../lib/catalogue-api';

export const dynamic='force-dynamic';
const rows=[
 ['Popular Bollywood','/bollywood',{industry:'bollywood',type:'movie'}],
 ['Popular Hollywood','/hollywood',{industry:'hollywood',type:'movie'}],
 ['Web series','/series',{type:'series'}], ['TV shows','/tv-shows',{type:'tv'}],
 ['Recently added','/search?sort=added',{sort:'added'}],
] as const;

export default async function Home(){
 const [refs,top,shelves]=await Promise.all([
  references(),list(new URLSearchParams({page_size:'6'})),
  Promise.all(rows.map(async ([name,href,filter])=>({name,href,items:(await list(new URLSearchParams({...filter,page_size:'5'}))).items}))),
 ]);
 const [featured,...trending]=top.items;
 return <>{featured?<Hero title={featured} refs={refs} caption="Featured · demonstration catalogue"/>:<div className="shelves"><h1>Explore streamX</h1><p>The public catalogue is empty.</p></div>}
 <div className="shelves">
 {[{name:'Trending now',href:'/movies',items:trending},...shelves].map(({name,href,items})=><section key={name}><div className="section-title"><h2>{name}</h2><Link href={href}>Explore ↗</Link></div>
 {items.length?<Cards titles={items} refs={refs}/>:<p>No published titles.</p>}</section>)}
 <section><h2>Discover by genre</h2><div className="chips">{refs.genres.map(g=><Link key={g.slug} href={'/search?genres='+g.slug}>{g.name}</Link>)}</div></section>
 <div className="foundations"><section><h2>Continue watching</h2><p>Viewing history will be available once playback progress is supported.</p></section><section><h2>Watchlist</h2><p>Saving titles is planned for P1.7.</p></section></div>
 </div></>;
}
