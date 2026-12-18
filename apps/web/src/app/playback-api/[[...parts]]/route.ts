import type {NextRequest} from 'next/server';

type Context = {params:Promise<{parts?:string[]}>};
const id = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;

async function proxy(request:NextRequest,context:Context):Promise<Response> {
  const parts=(await context.params).parts??[];
  const method=request.method;
  const create=method==='POST'&&parts.length===0;
  const session=parts.length===1&&id.test(parts[0])&&['GET','DELETE'].includes(method);
  const media=parts.length===2&&id.test(parts[0])&&parts[1]==='media'&&['GET','HEAD'].includes(method);
  const renew=method==='POST'&&parts.length===2&&id.test(parts[0])&&parts[1]==='renew';
  const hls=parts.length===3&&id.test(parts[0])&&parts[1]==='hls'
    && /^(index\.m3u8|part[0-9]{4}\.ts)$/.test(parts[2])&&['GET','HEAD'].includes(method);
  const abr=parts.length===3&&id.test(parts[0])&&parts[1]==='abr'
    && /^(?:master\.m3u8|(?:v(?:360|480|720|1080)|[as][0-7])\.m3u8|(?:v(?:360|480|720|1080)|a[0-7])-(?:init\.mp4|[0-9]{4}\.m4s)|s[0-7]\.vtt)$/.test(parts[2])
    &&['GET','HEAD'].includes(method);
  const progress=parts.length===2&&id.test(parts[0])&&parts[1]==='progress'&&['GET','PUT'].includes(method);
  if(!create&&!session&&!media&&!renew&&!hls&&!abr&&!progress) return new Response(null,{status:404});
  const headers=new Headers();
  for(const field of ['cookie','origin','x-csrf-token','content-type','range']){
    const value=request.headers.get(field);
    if(value) headers.set(field,value);
  }
  const stop=new AbortController();
  const timer=setTimeout(()=>stop.abort(),8000);
  try {
    let body:string|undefined;
    if(create||method==='PUT'){
      const length=request.headers.get('content-length');
      if(!length||!/^\d{1,4}$/.test(length)||Number(length)>4096) return new Response(null,{status:413});
      body=await request.text();
    }
    const api=new URL(process.env.STREAMX_API_URL??'http://127.0.0.1:8100');
    if(!['http:','https:'].includes(api.protocol)||api.username||api.password) throw new Error('Invalid API URL');
    const target=new URL('/api/v1/playback/sessions'+(parts.length?'/'+parts.join('/'):'') ,api);
    const result=await fetch(target,{method,headers,body,cache:'no-store',redirect:'error',signal:AbortSignal.any([stop.signal,request.signal])});
    const outgoing=new Headers({'Cache-Control':'private, no-store'});
    for(const key of ['content-type','content-length','accept-ranges','content-range','x-content-type-options','x-request-id']){
      const value=result.headers.get(key);
      if(value) outgoing.set(key,value);
    }
    return new Response(method==='HEAD'?null:result.body,{status:result.status,headers:outgoing});
  } catch {
    return Response.json({error:{message:'Playback service unavailable.'}},{status:503,headers:{'Cache-Control':'no-store'}});
  } finally { clearTimeout(timer); }
}
export const GET=proxy;
export const HEAD=proxy;
export const POST=proxy;
export const DELETE=proxy;
export const PUT=proxy;
