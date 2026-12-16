import Link from 'next/link';
import {notFound} from 'next/navigation';
import {Cards,Hero} from '../cards';
import {Filters} from '../filters';
import {filterTitles,label,parse,titles} from '../../lib/catalogue';

const catalogues = {
 bollywood:['Bollywood','Hindi-language film industry selections and stories from Mumbai.'],
 hollywood:['Hollywood','Explore films from the American studio tradition.'],
 movies:['Movies','Explore the film catalogue across industries.'],
 series:['Web series','Discover episodic stories made for streaming.'],
 'tv-shows':['TV shows','Browse fictional television programmes across industries.'],
 search:['Search','Find titles by name, synopsis, genre, industry or original language.'],
} as const;
const placeholders:Record<string,[string,string]>={
 'live-tv':['Live TV','Live television integration is planned for Phase 4.'],
 watchlist:['Watchlist','Saving titles will be available with account support.'],
 profile:['Profile','Profiles and viewing preferences will be available with accounts.'],
 login:['Log in','Authentication is planned for P1.3.'],
 register:['Create an account','Registration is planned for P1.3.'],
};
type Props={params:Promise<{route:string[]}>;searchParams:Promise<Record<string,string|string[]|undefined>>};
export default async function Route({params,searchParams}:Props){
 const [path,slug,...rest]=(await params).route;
 if(rest.length) notFound();
 if(path==='watch'&&slug) return <div className="shelves"><h1>Playback</h1><p>Protected playback is planned for P1.5 and P1.6.</p><Link href="/movies">Browse movies</Link></div>;
 if(slug){
  const t=titles.find(t=>t.slug===slug && ((path==='movies'&&t.type==='movie')||(path==='series'&&t.type==='series')||(path==='tv-shows'&&t.type==='tv')));
  if(!t) notFound();
  return <><Hero title={t} caption={label(t.type)}/><div className="shelves"><h2>About this title</h2><p>Original audio {label(t.language)} · Available audio {t.audio.map(label).join(', ')} · Subtitles {t.subtitles.map(label).join(', ')}</p><p>{label(t.country)} · {t.classification}{t.minutes&&` · ${t.minutes} min`}</p>{t.type!=='movie'&&<section><h2>Season 1</h2><p>Episode 1 · Pilot</p><p>Fictional season and episode preview</p></section>}<Link className="button" href={'/watch/'+t.id}>Playback availability</Link></div></>;
 }
 if(Object.hasOwn(placeholders,path)){
  const [heading,description]=placeholders[path];
  return <div className="shelves"><h1>{heading}</h1><p>{description}</p>{path==='profile'&&<div className="chips"><Link href="/login">Log in</Link><Link href="/register">Register</Link></div>}</div>;
 }
 if(!Object.hasOwn(catalogues,path)) notFound();
 const [heading,description]=catalogues[path as keyof typeof catalogues];
 const industry=path==='bollywood'||path==='hollywood'?path:undefined;
 const base=titles.filter(t=>industry?t.industry===industry&&t.type==='movie':path==='movies'?t.type==='movie':path==='series'?t.type==='series':path==='tv-shows'?t.type==='tv':true);
 const query=parse(await searchParams);
 const result=filterTitles(base,query);
 return <><div className="shelves catalogue"><div className="catalogue-heading"><p className="eyebrow">Discover</p><h1>{heading}</h1><p>{description}</p></div>
 {industry&&<Hero title={base[0]} caption={'Featured in '+heading}/>}
 <section aria-label="Catalogue results"><h2>{path==='search'?'Find a title':`Browse ${heading}`}</h2>
 <Filters key={path+query.q} path={path} query={query}/><p role="status">{result.length} {result.length===1?'title':'titles'}{query.q&&` for “${query.q}”`} · Ratings and popularity are fixture values.</p>
 {result.length?<Cards titles={result}/>:<div className="empty"><h3>No matching titles</h3><p>Try removing a filter or changing your search.</p></div>}</section>
 {industry&&!query.selected.length&&!Object.values(query.filters).some(Boolean)&&<><section><h2>Trending {heading}</h2><Cards titles={base.slice(0,3)}/></section><section><h2>Latest releases</h2><Cards titles={filterTitles(base,{...query,sort:'latest'}).slice(0,3)}/></section></>}</div></>;
}
