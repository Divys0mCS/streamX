import Link from 'next/link';
import {Cards,Hero} from './cards';
import {genres,key,titles} from '../lib/catalogue';
const rows = [
 ['Trending now','/movies',titles.slice(1,6)],
 ['Popular Bollywood','/bollywood',titles.filter(t=>t.type==='movie'&&t.industry==='bollywood')],
 ['Popular Hollywood','/hollywood',titles.filter(t=>t.type==='movie'&&t.industry==='hollywood')],
 ['Web series','/series',titles.filter(t=>t.type==='series')],
 ['TV shows','/tv-shows',titles.filter(t=>t.type==='tv')],
 ['Recently added','/search?sort=added',[...titles].sort((a,b)=>b.added.localeCompare(a.added)).slice(0,5)],
] as const;
export default function Home(){
 return <><Hero title={titles[0]} caption="Featured film"/><div className="shelves">
 {rows.map(([name,href,items])=><section key={name}><div className="section-title"><h2>{name}</h2><Link href={href}>Explore ↗</Link></div><Cards titles={items}/></section>)}
 <section><h2>Discover by genre</h2><div className="chips">{genres.map(g=><Link key={g} href={'/search?genres='+key(g)}>{g}</Link>)}</div></section>
 <div className="foundations"><section><h2>Continue watching</h2><p>Viewing history will be available when playback and accounts are connected.</p></section><section><h2>Watchlist</h2><p>Saved titles will appear here after account support is available.</p></section></div>
 </div></>;
}
