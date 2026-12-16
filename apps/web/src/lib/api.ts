import 'server-only';
type Health = {status:'ok';service:'streamx-api'};
export async function getHealth():Promise<{data:Health;requestId:string;ms:number}> {
 const base = new URL(process.env.STREAMX_API_URL ?? 'http://127.0.0.1:8100');
 if (!['http:','https:'].includes(base.protocol)||base.username||base.password) throw new Error('Invalid API origin');
 const started = performance.now();
 const response=await fetch(new URL('/api/v1/health',base),{cache:'no-store',headers:{Accept:'application/json'},signal:AbortSignal.timeout(3000)});
 if(!response.ok) throw new Error('Health request failed');
 const data:unknown=await response.json();
 const requestId=response.headers.get('x-request-id');
 if(!data||typeof data!=='object'||!('status' in data)||data.status!=='ok'||!('service' in data)||data.service!=='streamx-api'||!requestId) throw new Error('Unexpected health response');
 return {data:{status:data.status,service:data.service},requestId,ms:Math.round(performance.now()-started)};
}
