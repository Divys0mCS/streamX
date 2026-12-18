import type {NextRequest} from 'next/server';

const uuid=/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;
type Context={params:Promise<{parts:string[]}>};

async function admin(request:NextRequest,context:Context):Promise<Response>{
  const parts=(await context.params).parts;
  const [area,id]=parts;
  const method=request.method;
  const upload=parts.length===2&&area==='uploads'&&uuid.test(id)&&method==='PUT';
  const allowed=parts.length===1&&(
    (['jobs','inventory'].includes(area)&&method==='GET')||(area==='tmdb'&&['GET','POST'].includes(method))||(area==='inventory'&&method==='GET')
  )||parts.length===2&&uuid.test(id)&&(
    (area==='titles'&&['GET','PATCH'].includes(method))||(area==='sources'&&method==='DELETE')
  );
  const job=uuid.test(id)&&area==='jobs'&&((parts.length===2&&method==='GET')||(parts.length===3&&method==='POST'&&['retry','cancel'].includes(parts[2])));
  const live=area==='live'&&(
    parts.length===2&&id==='channels'&&['GET','POST'].includes(method)||
    parts.length===2&&id==='replays'&&method==='GET'||
    id==='channels'&&uuid.test(parts[2]??'')&&method==='POST'&&
      (parts.length===3||parts.length===4&&parts[3]==='broadcast')||
    id==='channels'&&uuid.test(parts[2]??'')&&parts[3]==='programs'&&
      (parts.length===4&&['GET','POST'].includes(method)||parts.length===5&&uuid.test(parts[4])&&method==='DELETE')||
    id==='broadcasts'&&uuid.test(parts[2]??'')&&
      (parts.length===3&&method==='DELETE'||parts.length===4&&parts[3]==='replay'&&method==='POST')
  );
  if(!allowed&&!upload&&!job&&!live)return new Response(null,{status:404});
  const headers=new Headers();
  for(const name of ['cookie','origin','content-type','x-csrf-token','x-streamx-provenance','x-content-sha256']){
    const value=request.headers.get(name);
    if(value)headers.set(name,value);
  }
  const sendsBody=upload||method==='PATCH'||method==='POST';
  const limit=upload?128*1024*1024:4096;
  if(sendsBody){
    const length=request.headers.get('content-length')??'';
    if(!/^\d{1,9}$/.test(length)||Number(length)>limit||!request.body)return new Response(null,{status:413});
    headers.set('content-length',length);
  }
  try{
    const api=new URL(process.env.STREAMX_API_URL??'http://127.0.0.1:8100');
    if(!['http:','https:'].includes(api.protocol)||api.username||api.password)throw new Error('Invalid API origin');
    const target=new URL('/api/v1/admin/'+parts.join('/'),api);
    for(const [name,value] of request.nextUrl.searchParams){
      if(['feed','kind','query','page','backend','transcode'].includes(name)&&value.length<=120)target.searchParams.set(name,value);
    }
    const options:RequestInit&{duplex?:'half'}={
      method,headers,cache:'no-store',redirect:'error',
      signal:AbortSignal.any([request.signal,AbortSignal.timeout(upload?180000:45000)]),
    };
    if(sendsBody){options.body=request.body;options.duplex='half';}
    const result=await fetch(target,options);
    return new Response(result.body,{status:result.status,headers:{
      'Cache-Control':'private, no-store','Content-Type':result.headers.get('content-type')??'application/json',
    }});
  }catch{
    return Response.json({error:{message:'Administration service unavailable.'}},{status:503,headers:{'Cache-Control':'private, no-store'}});
  }
}

export const GET=admin;
export const POST=admin;
export const PATCH=admin;
export const PUT=admin;
export const DELETE=admin;
