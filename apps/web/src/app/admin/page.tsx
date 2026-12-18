import Link from 'next/link';
import {headers} from 'next/headers';
import {Dashboard} from './dashboard';

export default async function Admin(){
  let status=503;
  try{
    const api=new URL(process.env.STREAMX_API_URL??'http://127.0.0.1:8100');
    if(!['http:','https:'].includes(api.protocol)||api.username||api.password)throw new Error('Invalid API origin');
    status=(await fetch(new URL('/api/v1/auth/admin-check',api),{
      headers:{cookie:(await headers()).get('cookie')??''},
      cache:'no-store',redirect:'error',signal:AbortSignal.timeout(5000),
    })).status;
  }catch{}
  if(status!==200)return <section className="shelves"><h1>Administration</h1>
    {status===401?<Link href="/login">Sign in as an administrator</Link>:
     <p>{status===403?'Administrator access required.':'Administration service unavailable.'}</p>}
  </section>;
  return <><div className="shelves"><Link href="/admin/live">Manage live channels</Link></div><Dashboard/></>;
}
