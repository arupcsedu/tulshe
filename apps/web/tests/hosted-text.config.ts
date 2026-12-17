import {defineConfig} from '@playwright/test';
// Actual App, intercepted synthetic HTTP only; no provider credentials or GPU.
process.umask(0o077);
process.env.TULSHE_HOSTED_TEXT_UI_REGRESSION='1';
export default defineConfig({testDir:'browser',testMatch:'hosted-text-models.spec.ts',workers:1,retries:0,timeout:30000,
 use:{baseURL:'http://localhost:5194',launchOptions:{args:['--disable-gpu']}},
 outputDir:'../test-results/hosted-text',reporter:'list',
 webServer:{command:'npm run dev -- --port 5194 --strictPort',url:'http://127.0.0.1:5194',reuseExistingServer:false}});
