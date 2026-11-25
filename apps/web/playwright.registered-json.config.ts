import {defineConfig,devices} from '@playwright/test';

export default defineConfig({
 testDir:'tests/browser',testMatch:'backend-registered-json.spec.ts',
 timeout:240000,fullyParallel:false,workers:1,retries:0,
 use:{baseURL:process.env.TULSHE_REGISTERED_JSON_WEB,trace:'retain-on-failure'},
 projects:[{name:'chromium',use:{...devices['Desktop Chrome']}}],
 outputDir:process.env.TULSHE_REGISTERED_JSON_OUTPUT??'test-results/registered-json',
 reporter:[['list'],['json',{outputFile:process.env.TULSHE_REGISTERED_JSON_REPORT??'test-results/registered-json-report.json'}]],
});
