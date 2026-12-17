import { NextRequest } from 'next/server';

const operations = new Map([
  ['GET csrf', '/auth/csrf'], ['GET me', '/auth/me'],
  ['POST register', '/auth/register'], ['POST login', '/auth/login'],
  ['POST logout', '/auth/logout'], ['POST logout-all', '/auth/logout-all'],
  ['PATCH profile', '/users/me'],
]);

type Context = { params: Promise<{action: string[]}> };

function libraryEndpoint(parts:string[], method:string):string|undefined {
  const [scope, name, id]=parts;
  if(scope!=='library'||(name!=='watchlist'&&name!=='history'))return;
  if(parts.length===2&&method==='GET')return '/library/'+name;
  if(parts.length!==3||!/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(id))return;
  if(method==='DELETE'||(name==='watchlist'&&['GET','PUT'].includes(method)))return '/library/'+name+'/'+id;
}

async function proxy(request: NextRequest, context: Context): Promise<Response> {
  const {action} = await context.params;
  const endpoint = action.length === 1 ? operations.get(request.method + ' ' + action[0]) : libraryEndpoint(action,request.method);
  if (!endpoint) return new Response(null, {status:404});
  const headers = new Headers({Accept:'application/json'});
  for (const name of ['cookie','origin','x-csrf-token','content-type']) {
    const value = request.headers.get(name);
    if (value) headers.set(name,value);
  }
  let body: Uint8Array<ArrayBuffer> | undefined;
  if (request.body) {
    const buffer = new Uint8Array(4096);
    const reader = request.body.getReader();
    let length = 0;
    try {
      for (;;) {
        const {value,done} = await reader.read();
        if (done) break;
        if (length + value.length > buffer.length) {
          await reader.cancel();
          return new Response(null,{status:413});
        }
        buffer.set(value,length);
        length += value.length;
      }
      body = buffer.slice(0,length);
    } finally {
      reader.releaseLock();
    }
  }
  try {
    const base = new URL(process.env.STREAMX_API_URL ?? 'http://127.0.0.1:8100');
    if (!['http:','https:'].includes(base.protocol) || base.username || base.password) throw new Error('Invalid API URL');
    const target = new URL('/api/v1' + endpoint,base);
    if(endpoint.startsWith('/library/')&&request.method==='GET')
      for(const field of ['page','size','mode']){
        const value=request.nextUrl.searchParams.get(field);
        if(value&&value.length<=10)target.searchParams.set(field,value);
      }
    const upstream = await fetch(target,{
      method:request.method,headers,body,cache:'no-store',redirect:'error',signal:AbortSignal.timeout(8000),
    });
    const outgoing = new Headers({'Cache-Control':'private, no-store'});
    for (const name of ['content-type','x-request-id','retry-after']) {
      const value = upstream.headers.get(name);
      if (value) outgoing.set(name,value);
    }
    for (const cookie of upstream.headers.getSetCookie()) outgoing.append('Set-Cookie',cookie);
    return new Response(upstream.body,{status:upstream.status,headers:outgoing});
  } catch {
    return Response.json({error:{message:'The account service is unavailable.'}},{status:503,headers:{'Cache-Control':'private, no-store'}});
  }
}

export const GET = proxy;
export const POST = proxy;
export const PATCH = proxy;

export const PUT = proxy;
export const DELETE = proxy;
