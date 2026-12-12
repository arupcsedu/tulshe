import {defineConfig} from '@playwright/test';
process.env.TULSHE_AGENT_ACTIVITY_UI_REGRESSION='1';
export default defineConfig({testDir:'browser',testMatch:'agent-activity.spec.ts',workers:1,timeout:30000,
 use:{baseURL:'http://127.0.0.1:5199'},outputDir:'../test-results/agent-activity',
 webServer:{command:'npm run dev -- --port 5199 --strictPort',url:'http://127.0.0.1:5199',reuseExistingServer:false}});
