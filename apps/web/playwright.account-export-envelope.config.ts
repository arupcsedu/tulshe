import {defineConfig,devices} from '@playwright/test';

export default defineConfig({
 testDir:'tests/browser',testMatch:'backend-account-export-envelope.spec.ts',
 timeout:3300000,fullyParallel:false,workers:1,retries:0,
 use:{baseURL:process.env.TULSHE_ACCOUNT_EXPORT_WEB,acceptDownloads:true,
  trace:'off',screenshot:'off',video:'off',actionTimeout:20000,
  launchOptions:{downloadsPath:process.env.TULSHE_ACCOUNT_EXPORT_DOWNLOADS}},
 projects:[{name:'chromium',use:{...devices['Desktop Chrome']}}],
 outputDir:process.env.TULSHE_ACCOUNT_EXPORT_OUTPUT??'test-results/account-export-envelope',
 reporter:[['list'],['json',{outputFile:process.env.TULSHE_ACCOUNT_EXPORT_REPORT??'test-results/account-export-envelope-report.json'}]],
});
