import Image from 'next/image';
import Link from 'next/link';
import {label,type Title} from '../lib/catalogue';

export const detail=(t:Title)=>`/${t.type==='movie'?'movies':t.type==='tv'?'tv-shows':'series'}/${t.slug}`;
export function Hero({title,caption}: {title:Title;caption:string}) {
 return <section className="hero">
  <Image src={title.backdrop} alt="" fill sizes="100vw" preload className="hero-image"/>
  <div className="hero-copy"><p className="eyebrow">{caption}</p><h1>{title.title}</h1>
  <p className="meta">{title.year} <span>•</span> {title.genres.map(label).join(' / ')} <span>•</span> {label(title.industry)}</p>
  <p className="summary">{title.description}</p><Link className="button" href={detail(title)}>View title <span aria-hidden>↗</span></Link></div>
 </section>;
}
export function Cards({titles}:{titles:Title[]}) {
 return <div className="poster-grid">{titles.map(t=><Link key={t.id} className="card" href={detail(t)}>
  <Image src={t.poster} alt="" width={360} height={240} sizes="(max-width: 680px) 45vw, 240px"/>
  <div className="card-copy"><strong>{t.title}</strong><small>{t.year} · {label(t.industry)} · {label(t.language)}</small></div>
 </Link>)}</div>;
}
