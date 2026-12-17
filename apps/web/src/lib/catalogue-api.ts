import 'server-only';
import {cache} from 'react';
import type {Reference, References} from './discovery';

export type Title = {
  official_destination:string|null;
  id:string; slug:string; title:string; description:string;
  type:'movie'|'series'|'tv'; industry:string; genres:string[];
  language:string; audio:string[]; subtitles:string[]; countries:string[];
  year:number; duration_ms:number|null; classification:string; poster:string; backdrop:string;
  playback_available:boolean; playable_id:string|null;
};
export type TitlePage = {items:Title[]; total:number; page:number; page_size:number; pages:number; has_next:boolean; has_previous:boolean};
export type Season = {id:string; number:number; name:string};
export type Episode = Season & {synopsis:string|null; duration_ms:number|null; playback_available:boolean; playable_id:string|null};

function object(data:unknown): Record<string,unknown> {
  if (!data || typeof data!=='object' || Array.isArray(data)) throw new Error('Unexpected catalogue response');
  return data as Record<string,unknown>;
}
function text(value:unknown):string {
  if (typeof value!=='string') throw new Error('Unexpected catalogue text');
  return value;
}
function count(value:unknown):number {
  if (typeof value!=='number'||!Number.isSafeInteger(value)||value<0) throw new Error('Unexpected catalogue number');
  return value;
}
function boolean(value:unknown):boolean {
  if (typeof value!=='boolean') throw new Error('Unexpected catalogue flag');
  return value;
}
function array<T>(value:unknown, reader:(entry:unknown)=>T):T[]{
  if (!Array.isArray(value)) throw new Error('Unexpected catalogue list');
  return value.map(reader);
}
function optional<T>(value:unknown, reader:(entry:unknown)=>T):T|null {
  return value===null ? null : reader(value);
}
function slug(value:unknown):string {
  const result=text(value);
  if (!/^[a-z0-9][a-z0-9-]{0,99}$/.test(result)) throw new Error('Invalid catalogue slug');
  return result;
}
function artwork(value:unknown):string {
  const path=text(value);
  return /^\/art\/[a-z0-9-]+\.(jpg|png|webp)$/.test(path) || /^https:\/\/image\.tmdb\.org\/t\/p\/w(?:500|1280)\/[a-zA-Z0-9_-]{1,100}\.(jpg|png|webp)$/.test(path) ? path : '/art/catalogue-placeholder.svg';
}
function title(value:unknown):Title {
  const x=object(value);
  if ((x.type!=='movie'&&x.type!=='series'&&x.type!=='tv')) throw new Error('Unsupported catalogue title');
  return {
    official_destination:optional(x.official_destination,text),
    id:text(x.id),slug:slug(x.slug),title:text(x.title),description:text(x.description),type:x.type,
    industry:slug(x.industry),genres:array(x.genres,slug),language:slug(x.language),audio:array(x.audio,slug),
    subtitles:array(x.subtitles,slug),countries:array(x.countries,slug),
    year:count(x.year),duration_ms:optional(x.duration_ms,count),classification:text(x.classification),
    poster:artwork(x.poster),backdrop:artwork(x.backdrop),playback_available:boolean(x.playback_available),playable_id:optional(x.playable_id,text),
  };
}
function reference(value:unknown):Reference { const x=object(value);return {slug:slug(x.slug),name:text(x.name)}; }
function season(value:unknown):Season { const x=object(value);return {id:text(x.id),number:count(x.number),name:text(x.name)}; }

class CatalogueError extends Error {
  constructor(public status:number) { super('Catalogue request failed'); }
}
const fetchCatalogue = cache(async (resource:string):Promise<unknown> => {
  const origin = new URL(process.env.STREAMX_API_URL ?? 'http://127.0.0.1:8100');
  if (!['http:','https:'].includes(origin.protocol)||origin.username||origin.password) throw new Error('Invalid catalogue origin');
  const response=await fetch(new URL('/api/v1/catalogue/'+resource,origin),{
    cache:'no-store',headers:{Accept:'application/json'},redirect:'error',signal:AbortSignal.timeout(5000),
  });
  if (!response.ok) throw new CatalogueError(response.status);
  return response.json();
});

export async function list(query=new URLSearchParams(), search=false):Promise<TitlePage> {
  const x=object(await fetchCatalogue((search?'search':'titles')+'?'+query));
  return {items:array(x.items,title),total:count(x.total),page:count(x.page),page_size:count(x.page_size),
    pages:count(x.pages),has_next:boolean(x.has_next),has_previous:boolean(x.has_previous)};
}
export async function references():Promise<References>{
  const x=object(await fetchCatalogue('references'));
  return {genres:array(x.genres,reference),industries:array(x.industries,reference),languages:array(x.languages,reference),countries:array(x.countries,reference)};
}
export async function getTitle(id:string):Promise<Title|null>{
  try { return title(await fetchCatalogue('titles/'+encodeURIComponent(id))); }
  catch (error) { if (error instanceof CatalogueError && error.status===404) return null; throw error; }
}
export async function seasons(id:string,page=1):Promise<Season[]>{
  return array(await fetchCatalogue('titles/'+encodeURIComponent(id)+'/seasons?page='+page),season);
}
export async function episodes(id:string,parent:string,page=1):Promise<Episode[]>{
  return array(await fetchCatalogue('seasons/'+encodeURIComponent(id)+'/episodes?'+new URLSearchParams({title_slug:parent,page:String(page)})),value=>{
    const x=object(value);
    return {...season(x),synopsis:optional(x.synopsis,text),duration_ms:optional(x.duration_ms,count),playback_available:boolean(x.playback_available),playable_id:optional(x.playable_id,text)};
  });
}

export async function providerMetadata(id:string){
  const result=await fetchCatalogue('titles/'+encodeURIComponent(id)+'/provider');
  if(result===null)return null;
  const x=object(result), data=object(x.metadata);
  const kind=x.kind==='movie'?'movie':'tv';
  return {
    url:'https://www.themoviedb.org/'+kind+'/'+count(x.id),
    cast:array(data.cast,row=>text(object(row).name)),
    crew:array(data.crew,row=>text(object(row).name)+' · '+text(object(row).job)),
    availability:Object.entries(object(data.availability)).map(([region, detail])=>({
      region, link:'https://www.themoviedb.org/'+kind+'/'+count(x.id)+'/watch?locale='+encodeURIComponent(region), categories:Object.entries(object(detail)).map(([mode,providers])=>[mode,array(providers,text)] as const)
        .filter(([,providers])=>providers.length>0),
    })),
  };
}
