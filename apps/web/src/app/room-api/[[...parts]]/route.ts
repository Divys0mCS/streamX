import type {NextRequest} from 'next/server';

type Context = {params:Promise<{parts?:string[]}>};
const uuid=/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;

async function proxy(request:NextRequest,context:Context):Promise<Response>{
  const parts=(await context.params).parts??[];
  const method=request.method;
  const collection=!parts.length&&['GET','POST'].includes(method);
  const join=parts.length===1&&parts[0]==='join'&&method==='POST';
  const leave=parts.length===2&&uuid.test(parts[0])&&parts[1]==='leave'&&method==='POST';
  const close=parts.length===1&&uuid.test(parts[0])&&method==='DELETE';
  const inRoom=parts.length>=2&&uuid.test(parts[0]);
  const status=inRoom&&parts.length===2&&parts[1]==='status'&&method==='GET';
  const invitation=inRoom&&parts.length===2&&parts[1]==='invitation'&&['POST','DELETE'].includes(method);
  const chat=inRoom&&parts[1]==='chat'&&(
    parts.length===2&&method==='GET'||
    /^[1-9][0-9]{0,15}$/.test(parts[2]??'')&&(
      parts.length===3&&method==='DELETE'||parts.length===4&&parts[3]==='report'&&method==='POST'));
  const member=inRoom&&parts.length===4&&parts[1]==='members'&&uuid.test(parts[2])&&
    ['remove','restore','preference'].includes(parts[3])&&method==='POST';
  if(!collection&&!join&&!leave&&!close&&!invitation&&!chat&&!member&&!status)return new Response(null,{status:404});
  const headers=new Headers();
  for(const name of ['cookie','origin','x-csrf-token','content-type']){
    const value=request.headers.get(name);
    if(value)headers.set(name,value);
  }
  try{
    let body:string|undefined;
    if(join||collection&&method==='POST'||member&&parts[3]==='preference'||chat&&method==='POST'){
      const length=request.headers.get('content-length')??'';
      if(!/^\d{1,3}$/.test(length)||Number(length)>512)return new Response(null,{status:413});
      body=await request.text();
      if(body.length>512)return new Response(null,{status:413});
    }
    const base=new URL(process.env.STREAMX_API_URL??'http://127.0.0.1:8100');
    if(!['http:','https:'].includes(base.protocol)||base.username||base.password)throw new Error('Invalid API URL');
    const target=new URL('/api/v1/rooms'+(parts.length?'/'+parts.join('/'):'') ,base);
    if(chat&&method==='GET')for(const name of ['before','review']){
      const value=request.nextUrl.searchParams.get(name);
      if(value&&value.length<=16)target.searchParams.set(name,value);
    }
    const response=await fetch(target,{method,body,headers,cache:'no-store',redirect:'error',
      signal:AbortSignal.any([request.signal,AbortSignal.timeout(8000)])});
    const outgoing=new Headers({'Cache-Control':'private, no-store'});
    const type=response.headers.get('content-type');
    if(type)outgoing.set('Content-Type',type);
    return new Response(response.body,{status:response.status,headers:outgoing});
  }catch{
    return Response.json({error:{message:'Room service unavailable.'}},{status:503,headers:{'Cache-Control':'no-store'}});
  }
}
export const GET=proxy;
export const POST=proxy;
export const DELETE=proxy;
