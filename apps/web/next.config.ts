import type {NextConfig} from 'next';
const config:NextConfig={
 async headers(){
  return [{source:'/watch/:path*',headers:[
   {key:'Content-Security-Policy',value:"media-src 'self' blob: http://127.0.0.1:8175; connect-src 'self' http://127.0.0.1:8175; object-src 'none'; frame-src 'none'"},
   {key:'Referrer-Policy',value:'no-referrer'},
  ]}];
 },
};
export default config;
