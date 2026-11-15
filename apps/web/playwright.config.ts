import {defineConfig,devices} from '@playwright/test';
process.umask(0o077);
const engine=process.env.TULSHE_BROWSER??'chromium';
if(!['chromium','firefox','webkit'].includes(engine))throw new Error('TULSHE_BROWSER must name chromium, firefox or webkit.');
const output=process.env.TULSHE_WEB_OUTPUT??`test-results/${engine}`;
const device=engine==='firefox'?'Desktop Firefox':engine==='webkit'?'Desktop Safari':'Desktop Chrome';
export default defineConfig({testDir:'tests/browser',timeout:60000,fullyParallel:false,workers:1,use:{baseURL:'http://localhost:5173',trace:'retain-on-failure'},projects:[{name:engine,use:{...devices[device],launchOptions:process.env.TULSHE_PLAYWRIGHT_EXECUTABLE_PATH?{executablePath:process.env.TULSHE_PLAYWRIGHT_EXECUTABLE_PATH}:{}}}],outputDir:output,reporter:[['list'],['json',{outputFile:output+'-results.json'}]],webServer:{command:'npm run dev',url:'http://127.0.0.1:5173',reuseExistingServer:true}});
