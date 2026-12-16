import 'server-only';
type Health = {status:'ok';service:'streamx-api'};
function apiOrigin(): URL {
 const base = new URL(process.env.STREAMX_API_URL ?? 'http://127.0.0.1:8100');
 if (!['http:','https:'].includes(base.protocol)||base.username||base.password) throw new Error('Invalid API origin');
 return base;
}
export async function getHealth():Promise<{data:Health;requestId:string;ms:number}> {
 const started = performance.now();
 const response=await fetch(new URL('/api/v1/health',apiOrigin()),{cache:'no-store',headers:{Accept:'application/json'},signal:AbortSignal.timeout(3000)});
 if(!response.ok) throw new Error('Health request failed');
 const data:unknown=await response.json();
 const requestId=response.headers.get('x-request-id');
 if(!data||typeof data!=='object'||!('status' in data)||data.status!=='ok'||!('service' in data)||data.service!=='streamx-api'||!requestId) throw new Error('Unexpected health response');
 return {data:{status:data.status,service:data.service},requestId,ms:Math.round(performance.now()-started)};
}

export async function getDatabaseReadiness(): Promise<string> {
 const response = await fetch(new URL('/api/v1/ready',apiOrigin()), {
  cache:'no-store', headers:{Accept:'application/json'}, signal:AbortSignal.timeout(5000),
 });
 if (response.status !== 200 && response.status !== 503) throw new Error('Readiness request failed');
 const body:unknown = await response.json();
 if (!body || typeof body !== 'object' || !('database' in body)) throw new Error('Invalid readiness response');
 switch (body.database) {
  case 'ready': return 'Ready · PostgreSQL reachable and migration current';
  case 'migration_required': return 'Migration required';
  case 'unconfigured': return 'Connection URL not configured';
  case 'unavailable': return 'PostgreSQL unavailable';
  default: throw new Error('Unknown readiness state');
 }
}
