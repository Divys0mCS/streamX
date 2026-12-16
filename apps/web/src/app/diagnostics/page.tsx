import {getHealth} from '../../lib/api';
export const dynamic='force-dynamic';
export default async function Diagnostics(){
 const result=await getHealth().catch(()=>null);
 return <div className="shelves"><h1>Backend diagnostics</h1><section className="empty">
 {result?<><h2>API reachable</h2><p>GET /api/v1/health · HTTP 200 · {result.ms} ms</p><p>Service {result.data.service} · status {result.data.status}</p><p>Request ID <code>{result.requestId}</code></p></>:<><h2>API unavailable</h2><p>Verify the local FastAPI process and STREAMX_API_URL, then refresh.</p></>}
 </section></div>;
}
