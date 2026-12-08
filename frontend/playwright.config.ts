import {defineConfig} from '@playwright/test';
export default defineConfig({testDir:'./e2e',timeout:60000,expect:{timeout:15000},use:{baseURL:process.env.E2E_BASE_URL||'http://127.0.0.1:8765',headless:true,channel:'msedge',viewport:{width:1536,height:1000},trace:'retain-on-failure'},workers:1,reporter:[['list'],['json',{outputFile:'../work/e2e-results.json'}]]});
