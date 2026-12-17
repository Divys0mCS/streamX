'use client';

import Link from 'next/link';
import {useRouter} from 'next/navigation';
import {useEffect,useState,type FormEvent} from 'react';
import {AccountError,currentUser,mutate,type Profile} from '../lib/account';

function useAccount() {
  const [profile,setProfile] = useState<Profile|null>();
  const [error,setError] = useState('');
  useEffect(()=>{
    let alive=true;
    let sequence=0;
    const refresh=async()=>{
      const current=++sequence;
      try {
        const account=await currentUser();
        if (alive && current===sequence) {setProfile(account);setError('');}
      } catch {
        if (alive && current===sequence) {setProfile(null);setError('Account service unavailable. Refresh to retry.');}
      }
    };
    void refresh();
    window.addEventListener('streamx-account',refresh);
    window.addEventListener('focus',refresh);
    const interval=window.setInterval(refresh,60_000);
    return ()=>{
      alive=false;
      window.removeEventListener('streamx-account',refresh);
      window.removeEventListener('focus',refresh);
      window.clearInterval(interval);
    };
  },[]);
  return {profile,error};
}

export function AccountNavigation() {
  const {profile}=useAccount();
  return profile ? <Link href="/profile">{profile.display_name} · Profile</Link>
    : profile===null ? <Link href="/login">Sign in</Link>
    : <span aria-label="Checking account" role="status">Account</span>;
}

export function AccountForm({mode}:{mode:'login'|'register'}) {
  const router=useRouter();
  const register=mode==='register';
  const [visible,setVisible]=useState(false);
  const [pending,setPending]=useState(false);
  const [error,setError]=useState('');
  const [created,setCreated]=useState(false);
  async function submit(event:FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    const form=new FormData(event.currentTarget);
    const password=String(form.get('password')??'');
    if (register && password!==form.get('confirmation')) {setError('Passwords do not match.');return;}
    setPending(true);
    setError('');
    try {
      await mutate(mode,{email:String(form.get('email')??''),password,...(register?{display_name:String(form.get('display_name')??'')}: {})});
      if (register) setCreated(true);
      else {
        const next = new URLSearchParams(window.location.search).get('next');
        router.replace(next && /^\/watch\/[0-9a-f-]{36}$/.test(next) ? next : '/profile');
      }
    } catch (error) {
      setError(error instanceof AccountError ? error.message : 'The account service is unavailable.');
    } finally {setPending(false);}
  }
  return <section className="account-panel">
    <h1>{register?'Create an account':'Sign in'}</h1>
    {created?<><p role="status">Registration request accepted. Sign in with your account.</p><Link className="button" href="/login">Sign in</Link></>:
    <form onSubmit={submit} aria-busy={pending}>
      {register&&<label>Display name<input name="display_name" autoComplete="name" required maxLength={80}/></label>}
      <label>Email address<input type="email" name="email" autoComplete="username" required maxLength={254}/></label>
      <label>Password<input type={visible?'text':'password'} name="password" required minLength={register?12:1} maxLength={256} autoComplete={register?'new-password':'current-password'}/></label>
      {register&&<label>Confirm password<input type={visible?'text':'password'} name="confirmation" required maxLength={256} autoComplete="new-password"/></label>}
      <button type="button" className="reveal" aria-pressed={visible} onClick={()=>setVisible(!visible)}>{visible?'Hide passwords':'Show passwords'}</button>
      {error&&<p role="alert">{error}</p>}
      <button type="submit" className="button" disabled={pending}>{pending?'Please wait…':register?'Register':'Sign in'}</button>
    </form>}
    <p><Link href={register?'/login':'/register'}>{register?'Already registered? Sign in':'Create an account'}</Link></p>
  </section>;
}

export function ProfilePage(){
  const {profile,error:loadError}=useAccount();
  const [error,setError]=useState('');
  const [notice,setNotice]=useState('');
  const [pending,setPending]=useState(false);
  async function act(operation:string,values?:Record<string,string>) {
    if (pending) return;
    setPending(true);setError('');setNotice('');
    try {
      await mutate(operation,values,values?'PATCH':'POST');
      setNotice(values?'Display name updated.':'Signed out.');
    } catch (error) {
      if (error instanceof AccountError && (error.status===401||error.status===403)) window.dispatchEvent(new Event('streamx-account'));
      setError(error instanceof AccountError?error.message:'The account service is unavailable.');
    } finally {setPending(false);}
  }
  return <section className="account-panel"><h1>Profile</h1>
    {loadError&&<p role="alert">{loadError}</p>}
    {notice&&<p role="status">{notice}</p>}
    {error&&<p role="alert">{error}</p>}
    {profile===undefined?<p role="status">Checking your session…</p>:profile===null?
    <><p>Sign in to view your profile.</p><Link className="button" href="/login">Sign in</Link></>:
    <><dl><dt>Email address</dt><dd>{profile.email}</dd><dt>Member since</dt><dd>{profile.created_at.slice(0,10)}</dd><dt>Role</dt><dd>{profile.role==='admin'?'Administrator':'User'}</dd><dt>Status</dt><dd>{profile.status}</dd></dl>
    <form onSubmit={e=>{e.preventDefault();void act('profile',{display_name:String(new FormData(e.currentTarget).get('display_name')??'')});}}>
     <label>Display name<input key={profile.display_name} name="display_name" defaultValue={profile.display_name} required maxLength={80} autoComplete="name"/></label>
     <button className="button" disabled={pending}>Save display name</button>
    </form>
    <div className="chips"><button disabled={pending} onClick={()=>void act('logout')}>Sign out</button><button disabled={pending} onClick={()=>void act('logout-all')}>Sign out all devices</button></div>
    <p>Watchlist and viewing history will be available in a later milestone.</p></>}
  </section>;
}
