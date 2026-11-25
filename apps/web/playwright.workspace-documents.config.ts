import {defineConfig,devices} from '@playwright/test';
export default defineConfig({
 testDir:'tests/browser',testMatch:'backend-workspace-documents.spec.ts',timeout:300000,
 fullyParallel:false,workers:1,retries:0,
 use:{baseURL:process.env.TULSHE_WORKSPACE_DOCUMENTS_WEB,trace:'retain-on-failure',actionTimeout:15000,navigationTimeout:15000},
 projects:[{name:'chromium',use:{...devices['Desktop Chrome']}}],
 outputDir:process.env.TULSHE_WORKSPACE_DOCUMENTS_OUTPUT??'test-results/workspace-documents',
 reporter:[['list'],['json',{outputFile:process.env.TULSHE_WORKSPACE_DOCUMENTS_REPORT??'test-results/workspace-documents-report.json'}]],
});
