import {defineConfig,devices} from '@playwright/test';
const port=Number(process.env.TULSHE_CI_WEB_PORT??15173);
export default defineConfig({testDir:'tests/ci',timeout:60000,fullyParallel:false,workers:1,
 use:{baseURL:`http://localhost:${port}`,trace:'off',screenshot:'off',video:'off'},
 projects:[{name:'chromium',use:{...devices['Desktop Chrome']}}],
 outputDir:'../../.data/ci/reports/browser-output',
 reporter:[['list'],['junit',{outputFile:'../../.data/ci/reports/browser.xml'}]],
 webServer:{command:'npx vite --config vite.ci.config.ts',url:`http://127.0.0.1:${port}`,reuseExistingServer:false}});
