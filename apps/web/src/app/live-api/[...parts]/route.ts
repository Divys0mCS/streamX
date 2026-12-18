import type {NextRequest} from 'next/server';

export async function GET(request:NextRequest,{params}:{params:Promise<{parts:string[]}>}){
  const parts=(await params).parts;
  const discovery=parts.length===1&&parts[0]==='channels';
  const guide=parts.length===3&&parts[0]==='channels'&&parts[2]==='guide'&&
    /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(parts[1]);
  const media=parts.length===3&&parts[0]==='broadcasts'&&
    /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(parts[1])&&
    /^(?:live\.m3u8|v[01]\.m3u8|(?:v[01]-)?part[0-9]{1,9}\.ts)$/.test(parts[2]);
  if(!discovery&&!media&&!guide)return new Response(null,{status:404});
  const headers=new Headers({'Cache-Control':'private, no-store'});
  try{
    const base=new URL(process.env.STREAMX_API_URL??'http://127.0.0.1:8100');
    if(!['http:','https:'].includes(base.protocol)||base.username||base.password)throw new Error('Invalid API origin');
    const response=await fetch(new URL('/api/v1/live/'+parts.join('/'),base),{
      headers:media?{cookie:request.headers.get('cookie')??''}:undefined,
      cache:'no-store',redirect:'error',signal:AbortSignal.any([request.signal,AbortSignal.timeout(8000)]),
    });
    const mime=response.headers.get('content-type');
    if(mime)headers.set('Content-Type',mime);
    return new Response(response.body,{status:response.status,headers});
  }catch{
    return new Response(null,{status:503,headers});
  }
}
