import {defineConfig} from '@playwright/test';
const output=process.env.TULSHE_MCP_SESSIONS_OUTPUT_DIR;
const report=process.env.TULSHE_MCP_SESSIONS_REPORT_FILE;
if(!output||!report||!process.env.TULSHE_MCP_SESSIONS_FIXTURE)throw new Error('An owned MCP fixture is required');
export default defineConfig({testDir:'tests/browser',testMatch:'mcp-sessions.spec.ts',workers:1,retries:0,timeout:240000,
 use:{browserName:'chromium',actionTimeout:20000,navigationTimeout:20000,trace:'off',screenshot:'off',video:'off'},
 outputDir:output,reporter:[['list'],['json',{outputFile:report}]]});
