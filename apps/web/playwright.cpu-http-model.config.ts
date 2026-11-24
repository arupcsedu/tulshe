import {defineConfig,devices} from '@playwright/test';

export default defineConfig({
 testDir:'tests/browser',testMatch:'backend-cpu-http-model.spec.ts',
 timeout:240000,fullyParallel:false,workers:1,retries:0,
 use:{baseURL:process.env.TULSHE_CPU_HTTP_MODEL_WEB,trace:'retain-on-failure'},
 projects:[{name:'chromium',use:{...devices['Desktop Chrome']}}],
 outputDir:process.env.TULSHE_CPU_HTTP_MODEL_OUTPUT??'test-results/cpu-http-model',
 reporter:[['list'],['json',{outputFile:process.env.TULSHE_CPU_HTTP_MODEL_REPORT??'test-results/cpu-http-model-report.json'}]],
});
