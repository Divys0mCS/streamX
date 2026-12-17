import Image from 'next/image';

export function TmdbCredit(){
  return <p>
    {process.env.NEXT_PUBLIC_STREAMX_TMDB_LOGO==='1'&&
      <Image src="/art/tmdb-approved.svg" alt="TMDB" width={110} height={32} unoptimized/>}
    This product uses the TMDB API but is not endorsed or certified by TMDB.
  </p>;
}
