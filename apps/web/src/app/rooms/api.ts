import {request} from '../../lib/account';

export async function api<T>(path='',method='GET',body?:Record<string,string|boolean>):Promise<T>{
  const headers=new Headers();
  if(method!=='GET'){
    const {token}=await request<{token:string}>('csrf');
    headers.set('X-CSRF-Token',token);
    if(body)headers.set('Content-Type','application/json');
  }
  const result=await fetch('/room-api'+path,{method,headers,cache:'no-store',
    body:body?JSON.stringify(body):undefined,signal:AbortSignal.timeout(10000)});
  const data=result.status===204?undefined:await result.json().catch(()=>undefined);
  if(!result.ok)throw new Error(result.status===401?'Sign in to use private rooms.':
    typeof data?.error?.message==='string'?data.error.message:'Room request failed.');
  return data as T;
}
