import {Rooms} from './rooms';

export const dynamic='force-dynamic';

export default async function Page({searchParams}:{searchParams:Promise<{playable?:string}>}){
  const {playable}=await searchParams;
  const configured=Number(process.env.STREAMX_ROOMS_SOCKET_PORT??'8100');
  const port=process.env.STREAMX_ROOMS_SOCKET_PORT==='same-origin'?null:
    Number.isInteger(configured)&&configured>=1024&&configured<=65535?configured:8100;
  const threshold=Number(process.env.STREAMX_ROOMS_DRIFT_MS??400);
  const driftMs=Number.isInteger(threshold)&&threshold>=100&&threshold<=2000?threshold:400;
  return <Rooms driftMs={driftMs} playable={typeof playable==='string'&&/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(playable)?playable:null} port={port}/>;
}
