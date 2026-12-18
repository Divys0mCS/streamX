import Link from 'next/link';
import {notFound} from 'next/navigation';
import {Cards,Hero} from '../cards';
import {Filters} from '../filters';
import {WatchlistButton,WatchlistPage} from '../library-ui';
import {TmdbCredit} from '../tmdb-credit';
import {Player} from '../player';
import {episodes,getTitle,list,providerMetadata,references,seasons} from '../../lib/catalogue-api';
import {label,parameters,parse,type RawQuery,type Scope} from '../../lib/discovery';

const catalogues = {
 bollywood:['Bollywood','Explore movies from the Bollywood industry.',{industry:'bollywood',type:'movie'}],
 hollywood:['Hollywood','Explore movies from the Hollywood industry.',{industry:'hollywood',type:'movie'}],
 movies:['Movies','Explore films across industries.',{type:'movie'}],
 series:['Web series','Discover episodic stories made for streaming.',{type:'series'}],
 'tv-shows':['TV shows','Browse fictional television programmes across industries.',{type:'tv'}],
 search:['Search','Find titles by name, synopsis, genre, industry or original language.',{}],
} satisfies Record<string,[string,string,Scope]>;
const placeholders:Record<string,[string,string]>={
 'live-tv':['Live TV','Live television integration is planned for Phase 4.'],
 watchlist:['Watchlist','Saving titles is planned for P1.7.'],
};
type Props={params:Promise<{route:string[]}>;searchParams:Promise<RawQuery>};
const mediaMinutes=(duration:number|null)=>duration===null?'':` · ${Math.ceil(duration/60000)} min`;

function segmentPage(value:unknown):number {
 return typeof value==='string'&&/^[1-9]\d{0,3}$/.test(value)&&Number(value)<=1000 ? Number(value) : 1;
}

async function Details({path,slug,raw}:{path:string;slug:string;raw:RawQuery}){
 const kind=path==='movies'?'movie':path==='series'?'series':path==='tv-shows'?'tv':null;
 if(!kind||!/^[-a-z0-9]{1,100}$/.test(slug)) notFound();
 const t=await getTitle(slug);
 if(!t||t.type!==kind) notFound();
 const seasonPage=segmentPage(raw.seasons_page),episodePage=segmentPage(raw.episodes_page);
 const [refs,parts]=await Promise.all([references(),t.type==='movie'?Promise.resolve([]):seasons(t.slug,seasonPage)]);
 const metadata=slug.startsWith('tmdb-')?await providerMetadata(slug):null;
 const chosen=parts.find(s=>s.id===raw.season)||parts[0];
 const entries=chosen?await episodes(chosen.id,t.slug,episodePage):[];
 const pathname=`/${path}/${slug}`;
 return <><Hero title={t} refs={refs} caption={label(t.type,refs)}/><div className="shelves">
  <section><h2>About this title</h2>
   <p>Original audio {label(t.language,refs)} · Declared audio {t.audio.map(v=>label(v,refs)).join(', ')||'None'} · Declared subtitles {t.subtitles.map(v=>label(v,refs)).join(', ')||'None'}</p>
   <p>{t.countries.map(v=>label(v,refs)).join(', ')} · {t.classification}{mediaMinutes(t.duration_ms)}</p>
   <WatchlistButton id={t.id}/>
   {t.official_destination?.startsWith('https://')&&<a href={t.official_destination} target="_blank" rel="noopener noreferrer">Official viewing destination (external)</a>}
   {t.playback_available&&t.playable_id?<><Link className="button" href={'/watch/'+t.playable_id}>Play title</Link> <Link href={'/rooms?playable='+t.playable_id}>Host a watch party</Link></>:<p>{t.type==='movie'?'Playback unavailable. This entry is published for discovery.':'Choose an episode to check playback.'}</p>}
  </section>
  {metadata&&<section><h2>Credits and provider availability</h2>
    <TmdbCredit/><p><a href={metadata.url}>Metadata on TMDB</a></p>
    {metadata.cast.length>0&&<p>Cast · {metadata.cast.join(', ')}</p>}
    {metadata.crew.length>0&&<p>Crew · {metadata.crew.join(', ')}</p>}
    {metadata.availability.filter(row=>row.categories.length>0).map(row=><div key={row.region}>
      <h3><a href={row.link}>{row.region} availability</a> · JustWatch</h3>
      {row.categories.map(([mode,names])=><p key={mode}>{mode==='flatrate'?'subscription':mode} · {names.join(', ')}</p>)}
    </div>)}
    <p>Provider listings are informational. Check the provider for current availability.</p>
  </section>}
  {t.type!=='movie'&&<section><h2>Seasons and episodes</h2>
   <div className="chips">{parts.map(s=><Link key={s.id} href={pathname+'?'+new URLSearchParams({season:s.id,seasons_page:String(seasonPage)})} aria-current={s.id===chosen?.id?'true':undefined}>{s.name}</Link>)}
   {seasonPage>1&&<Link href={pathname+'?seasons_page='+(seasonPage-1)}>Previous seasons</Link>}
   {parts.length===50&&seasonPage<1000&&<Link href={pathname+'?seasons_page='+(seasonPage+1)}>Next seasons</Link>}</div>
   {chosen?<><h3>{chosen.name}</h3>{entries.length?<ol>{entries.map(e=><li key={e.id} className="empty">
    <strong>Episode {e.number} · {e.name}</strong><p>{e.synopsis??'No episode synopsis available.'}</p><p>{e.playback_available?'Available':'Playback unavailable'}{mediaMinutes(e.duration_ms)}</p>{e.playable_id&&e.playback_available&&<><Link className="button" href={'/watch/'+e.playable_id}>Play episode {e.number}</Link> <Link href={'/rooms?playable='+e.playable_id}>Host a watch party</Link></>}</li>)}</ol>:<p>No episodes on this page.</p>}
    <div className="chips">{[episodePage>1&&episodePage-1,entries.length===50&&episodePage<1000&&episodePage+1].flatMap(n=>n?[<Link key={n} href={pathname+'?'+new URLSearchParams({season:chosen.id,seasons_page:String(seasonPage),episodes_page:String(n)})}>{n<episodePage?'Previous episodes':'Next episodes'}</Link>]:[])}</div>
    </>:<p>No seasons on this page.</p>}
  </section>}

 </div></>;
}

export default async function Route({params,searchParams}:Props){
 const [path,slug,...rest]=(await params).route;
 if(rest.length) notFound();
 if(path==='watchlist'&&!slug) return <WatchlistPage/>;
 if(path==='watch'&&slug) return /^[a-f0-9-]{36}$/.test(slug)?<Player key={slug} playable={slug}/>:notFound();
 const raw=await searchParams;
 if(slug) return <Details path={path} slug={slug} raw={raw}/>;
 if(Object.hasOwn(placeholders,path)){
  const [heading,description]=placeholders[path];
  return <div className="shelves"><h1>{heading}</h1><p>{description}</p></div>;
 }
 if(!Object.hasOwn(catalogues,path)) notFound();
 const [heading,description,scope]:[string,string,Scope]=catalogues[path as keyof typeof catalogues];
 const refs=await references();
 const query=parse(raw,refs,scope);
 const request=parameters(query);
 if(scope.industry) request.set('industry',scope.industry);
 if(scope.type) request.set('type',scope.type);
 if(!request.has('page_size')) request.set('page_size',String(query.size));
 const [result,featured]=await Promise.all([
  query.invalid?Promise.resolve(null):list(request,path==='search'),
  scope.industry?list(new URLSearchParams({industry:scope.industry,type:'movie',page_size:'1'})):Promise.resolve(null),
 ]);
 const pageUrl=(page:number)=>'/'+path+'?'+parameters({...query,page});
 return <div className="shelves catalogue"><div className="catalogue-heading"><p className="eyebrow">Discover</p><h1>{heading}</h1><p>{description}</p></div>
 {featured?.items[0]&&<Hero title={featured.items[0]} refs={refs} caption={'Featured in '+heading}/>}
 <section aria-label="Catalogue results"><h2>{path==='search'?'Find a title':`Browse ${heading}`}</h2>
 <Filters key={path+query.q} path={path} query={query} refs={refs} scope={scope}/>
 {result?<><p role="status">{result.total} {result.total===1?'title':'titles'}{query.q&&` for “${query.q}”`} · Ratings and popularity are fixture values.</p>
 {result.items.length?<Cards titles={result.items} refs={refs}/>:<div className="empty"><h3>No matching titles</h3><p>Try removing a filter or changing your search.</p></div>}
 {(result.has_previous||result.has_next)&&<div className="chips pager" aria-label="Pagination">
  {result.has_previous&&<Link href={pageUrl(Math.max(1,Math.min(result.page-1,result.pages)))}>Previous page</Link>}
  <span>Page {result.page} of {result.pages}</span>
  {result.has_next&&<Link href={pageUrl(result.page+1)}>Next page</Link>}
 </div>}</>:<p role="alert">Choose a valid release-year range.</p>}
 </section></div>;
}
