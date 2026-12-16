export const fields = {
  industry:'Film industry', language:'Original language', year:'Release year',
  from:'From year', to:'To year', type:'Content type', country:'Production country',
  audio:'Declared audio language', subtitles:'Declared subtitle language',
};
export type Field = keyof typeof fields;
export const sorts = {
  popular:'Popularity', added:'Recently added', latest:'Latest release',
  oldest:'Oldest release', rated:'Highest rated', az:'Title A–Z', za:'Title Z–A',
};
export type Sort = keyof typeof sorts;
export type Reference = {slug:string; name:string};
export type References = {genres:Reference[]; industries:Reference[]; languages:Reference[]; countries:Reference[]};
export type Scope = {industry?:string; type?:string};
export type RawQuery = Record<string,string|string[]|undefined>;
const types = [{slug:'movie',name:'Movie'},{slug:'series',name:'Web series'},{slug:'tv',name:'TV show'}];
const years = Array.from({length:313}, (_, index)=>String(2200-index));
const yearOptions = years.map(slug=>({slug,name:slug}));
export function choices(field:Field, refs:References):Reference[] {
  switch(field){
    case 'industry': return refs.industries;
    case 'language': case 'audio': case 'subtitles': return refs.languages;
    case 'country': return refs.countries;
    case 'type': return types;
    default: return yearOptions;
  }
}

export function parse(raw:RawQuery, refs:References, scope:Scope) {
  const scalar = (key:string) => typeof raw[key]==='string' ? raw[key] : '';
  const genres = new Set(refs.genres.map(g=>g.slug));
  const selected = [...new Set(scalar('genres').slice(0,512).split(',').filter(g=>genres.has(g)))].slice(0,20);
  const filters = {} as Record<Field,string>;
  for (const field of Object.keys(fields) as Field[]) {
    const value=scalar(field);
    filters[field]=choices(field,refs).some(option=>option.slug===value) ? value : '';
  }
  if (scope.industry) filters.industry='';
  if (scope.type) filters.type='';
  const lower = Number(filters.from || 1888), upper = Number(filters.to || 2200);
  const exact = Number(filters.year);
  const invalid = lower>upper || (!!exact && (exact<lower || exact>upper));
  const sort = Object.hasOwn(sorts,scalar('sort'))?scalar('sort') as Sort:'popular';
  const integer = (name:string, limit:number, fallback:number)=>{
    const value=scalar(name);
    return /^[1-9]\d{0,3}$/.test(value) && Number(value)<=limit ? Number(value) : fallback;
  };
  const page=integer('page',1000,1), size=integer('page_size',50,20);
  return {selected,filters,invalid,sort,page,size,q:scalar('q').trim().slice(0,120)};
}

export type Query = ReturnType<typeof parse>;
export function parameters(query:Query):URLSearchParams {
  const params=new URLSearchParams();
  for (const [field,value] of Object.entries(query.filters)) if (value) params.set(field,value);
  if (query.selected.length) params.set('genres',query.selected.join(','));
  if (query.q) params.set('q',query.q);
  if (query.sort !== 'popular') params.set('sort',query.sort);
  if (query.page !== 1) params.set('page',String(query.page));
  if (query.size !== 20) params.set('page_size',String(query.size));
  return params;
}

export function label(value:string, refs?:References):string {
  const named = refs && [...refs.genres,...refs.industries,...refs.languages,...refs.countries].find(x=>x.slug===value);
  return named?.name ?? types.find(t=>t.slug===value)?.name ??
    value.split('-').map(word=>word.charAt(0).toUpperCase()+word.slice(1)).join(' ');
}
