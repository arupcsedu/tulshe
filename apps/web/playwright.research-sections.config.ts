import {defineConfig,devices} from '@playwright/test';
export default defineConfig({
 testDir:'tests/browser',testMatch:'backend-research-sections.spec.ts',
 timeout:240000,fullyParallel:false,workers:1,retries:0,
 use:{baseURL:process.env.TULSHE_RESEARCH_SECTIONS_WEB,trace:'retain-on-failure',actionTimeout:15000,navigationTimeout:15000},
 projects:[{name:'chromium',use:{...devices['Desktop Chrome']}}],
 outputDir:process.env.TULSHE_RESEARCH_SECTIONS_OUTPUT??'test-results/research-sections',
 reporter:[['list'],['json',{outputFile:process.env.TULSHE_RESEARCH_SECTIONS_REPORT??'test-results/research-sections-report.json'}]],
});
