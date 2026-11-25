import {defineConfig,devices} from '@playwright/test';

if(process.env.TULSHE_EDITOR_ENVELOPE_EXECUTION_RELEASE!=='1')throw new Error('Packet 4 editor execution has not been explicitly released');

export default defineConfig({
 testDir:'tests/browser',testMatch:'backend-editor-envelope.spec.ts',
 timeout:2400000,fullyParallel:false,workers:1,retries:0,
 use:{baseURL:process.env.TULSHE_EDITOR_ENVELOPE_WEB,acceptDownloads:true,
  trace:'off',screenshot:'off',video:'off',actionTimeout:20000,
  launchOptions:{downloadsPath:process.env.TULSHE_EDITOR_ENVELOPE_DOWNLOADS}},
 projects:[{name:'chromium',use:{...devices['Desktop Chrome']}}],
 outputDir:process.env.TULSHE_EDITOR_ENVELOPE_OUTPUT??'test-results/editor-envelope',
 reporter:[['list'],['json',{outputFile:process.env.TULSHE_EDITOR_ENVELOPE_REPORT??'test-results/editor-envelope-report.json'}]],
});
