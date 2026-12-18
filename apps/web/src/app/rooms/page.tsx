import {Rooms} from './rooms';

export const dynamic='force-dynamic';

export default async function Page({searchParams}:{searchParams:Promise<{playable?:string}>}){
  const {playable}=await searchParams;
  const configured=Number(process.env.STREAMX_ROOMS_SOCKET_PORT??'8100');
  const port=Number.isInteger(configured)&&configured>=1024&&configured<=65535?configured:8100;
  return <Rooms playable={typeof playable==='string'&&/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(playable)?playable:null} port={port}/>;
}
