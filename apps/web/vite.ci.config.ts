import {defineConfig} from 'vite';
import react from '@vitejs/plugin-react';
const port=Number(process.env.TULSHE_CI_WEB_PORT??15173);
const apiPort=Number(process.env.TULSHE_CI_API_PORT??18080);
if(![port,apiPort].every(value=>Number.isInteger(value)&&value>=1024&&value<=65535))throw new Error('Invalid isolated CI port');
export default defineConfig({plugins:[react()],server:{host:'127.0.0.1',port,strictPort:true,
 proxy:{'/v1':`http://127.0.0.1:${apiPort}`,'/webhooks':`http://127.0.0.1:${apiPort}`}}});
