import {getDatabaseReadiness,getHealth} from '../../lib/api';
export const dynamic='force-dynamic';
export default async function Diagnostics(){
 const [result,readiness]=await Promise.all([getHealth().catch(()=>null),getDatabaseReadiness().catch(()=>null)]);
 return <div className="shelves"><h1>Backend diagnostics</h1><section className="empty">
 {result?<><h2>API reachable</h2><p>GET /api/v1/health · HTTP 200 · {result.ms} ms</p><p>Service {result.data.service} · status {result.data.status}</p><p>Request ID <code>{result.requestId}</code></p></>:<><h2>API unavailable</h2><p>Verify the local FastAPI process and STREAMX_API_URL, then refresh.</p></>}
 </section><section className="empty"><h2>Database readiness</h2><p>{readiness??"Readiness endpoint unavailable"}</p></section></div>;
}
