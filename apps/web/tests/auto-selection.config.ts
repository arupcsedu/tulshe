import {defineConfig} from '@playwright/test';
// Choosing this isolated configuration explicitly enables its owned UI server.
process.env.TULSHE_AUTO_SELECTION_UI_REGRESSION='1';
export default defineConfig({testDir:'browser',testMatch:['auto-selection.spec.ts','video-prompt-guidance.spec.ts'],workers:1,timeout:30000,
 use:{baseURL:'http://127.0.0.1:5198'},outputDir:'../test-results/auto-selection',
 webServer:{command:'npm run dev -- --port 5198 --strictPort',url:'http://127.0.0.1:5198',reuseExistingServer:false}});
