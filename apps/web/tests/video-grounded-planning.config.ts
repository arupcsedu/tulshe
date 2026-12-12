import {defineConfig} from '@playwright/test';
// Explicit owned UI-only lane. All fixture HTTP outside this origin is denied.
process.env.TULSHE_GROUNDED_PLANNING_UI_REGRESSION='1';
export default defineConfig({testDir:'browser',testMatch:'video-grounded-planning.spec.ts',workers:1,timeout:30000,
 expect:{timeout:10000},use:{baseURL:'http://127.0.0.1:5199'},outputDir:'../test-results/video-grounded-planning',
 webServer:{command:'npm run dev -- --port 5199 --strictPort',url:'http://127.0.0.1:5199',reuseExistingServer:false}});
