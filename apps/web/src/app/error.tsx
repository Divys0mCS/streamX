'use client';
export default function ErrorPage({reset}:{reset:()=>void}){return <div className="shelves"><h1>Catalogue unavailable</h1><p>Try loading this page again.</p><button onClick={reset}>Retry</button></div>;}
