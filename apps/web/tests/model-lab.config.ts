import {defineConfig} from '@playwright/test';
process.umask(0o077);
process.env.TULSHE_MODEL_LAB_UI_REGRESSION='1';
export default defineConfig({testDir:'browser',testMatch:'model-lab.spec.ts',workers:1,retries:0,timeout:30000,
 use:{baseURL:'http://127.0.0.1:5197',launchOptions:{args:['--disable-gpu']}},
 outputDir:'../test-results/model-lab',reporter:[['list'],['json',{outputFile:'../test-results/model-lab/results.json'}]],
 webServer:{command:'npm run dev -- --port 5197 --strictPort',url:'http://127.0.0.1:5197',reuseExistingServer:false}});
