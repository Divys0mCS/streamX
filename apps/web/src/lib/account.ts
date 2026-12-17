export type Profile = {
  id:string; email:string; display_name:string; role:'user'|'admin';
  created_at:string; status:string;
};

export class AccountError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

export async function request<T>(operation: string, options?: RequestInit):Promise<T> {
  const response = await fetch('/account-api/'+operation,{cache:'no-store',credentials:'same-origin',...options});
  const data = response.status === 204 ? undefined : await response.json().catch(()=>undefined);
  if (!response.ok) {
    const message = response.status===422 ? 'Check the information you entered.' :
      response.status===429 ? 'Too many attempts. Try again in a minute.' :
      data?.error?.message ?? 'The request could not be completed.';
    throw new AccountError(response.status,message);
  }
  return data as T;
}

export async function currentUser():Promise<Profile|null> {
  try { return await request<Profile>('me'); }
  catch (error) {
    if (error instanceof AccountError && error.status===401) return null;
    throw error;
  }
}

export async function mutate<T>(operation:string, values?:Record<string,string>,method='POST'):Promise<T> {
  const {token}=await request<{token:string}>('csrf');
  const result=await request<T>(operation,{
    method,headers:{'Content-Type':'application/json','X-CSRF-Token':token},body:JSON.stringify(values??{}),
  });
  window.dispatchEvent(new Event('streamx-account'));
  return result;
}
