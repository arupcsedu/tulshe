import {defineConfig} from '@playwright/test';
// Owned browser-only lane. All service traffic is intercepted or denied.
process.env.TULSHE_CHAT_UI_REGRESSION='1';
export default defineConfig({testDir:'browser',testMatch:'chat-*.spec.ts',workers:1,timeout:30000,expect:{timeout:10000},
 use:{baseURL:'http://127.0.0.1:5196'},outputDir:'../test-results/chat',
 webServer:{command:'npm run dev -- --port 5196 --strictPort',url:'http://127.0.0.1:5196',reuseExistingServer:false}});
