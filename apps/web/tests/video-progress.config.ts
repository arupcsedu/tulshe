import {defineConfig} from '@playwright/test';
// Disposable UI-only server. Tests intercept all service/model requests.
export default defineConfig({testDir:'browser',testMatch:'video-progress.spec.ts',workers:1,timeout:30000,
 use:{baseURL:'http://127.0.0.1:5195'},outputDir:'../test-results/video-progress',
 webServer:{command:'npm run dev -- --port 5195 --strictPort',url:'http://127.0.0.1:5195',reuseExistingServer:false}});
