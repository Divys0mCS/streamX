import Link from 'next/link';
import { AccountNavigation } from "./account-ui";
import './style.css';
export const metadata = {title:'streamX — Discover stories',description:'Explore the streamX fictional catalogue.'};
const nav=[['Home','/'],['Bollywood','/bollywood'],['Hollywood','/hollywood'],['Web Series','/series'],['TV Shows','/tv-shows'],['Live TV','/live-tv'],['Search','/search'],['Watchlist','/watchlist'],['Watch parties','/rooms']];
export default function Layout({children}:{children:React.ReactNode}) {
 return <html lang="en"><body><a className="skip" href="#main">Skip to content</a><header><Link className="logo" href="/">stream<span>X</span></Link><nav aria-label="Main navigation">{nav.map(([name,href])=><Link key={href} href={href}>{name}</Link>)}<AccountNavigation/></nav></header><main id="main">{children}</main><footer><span>streamX</span><Link href="/movies">All movies</Link><Link href="/diagnostics">Developer diagnostics</Link><p>Fictional catalogue · Original artwork</p></footer></body></html>;
}
