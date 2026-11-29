#!/usr/bin/env node
// Screenshot the running dashboard (server must already be up on :8005).
// Uses the Playwright install at ~/workspace/.scratch/shot/node_modules.
import { createRequire } from 'node:module';
// Reuse the Playwright install at ~/workspace/.scratch/shot (ESM ignores NODE_PATH).
const require = createRequire('/home/hatch/workspace/.scratch/shot/package.json');
const { chromium } = require('playwright');
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const BASE = process.env.AO_BASE || 'http://127.0.0.1:8005/';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const browser = await chromium.launch();
try {
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  await page.goto(BASE, { waitUntil: 'networkidle' });
  await page.waitForSelector('#totals .card', { timeout: 15000 });
  await sleep(1500); // let the 5 s refresh settle
  await page.screenshot({ path: path.join(ROOT, 'docs', 'screenshots', 'dashboard.png') });
  await page.screenshot({ path: path.join(ROOT, 'docs', 'screenshots', 'dashboard-full.png'), fullPage: true });
  console.log('saved docs/screenshots/dashboard.png + dashboard-full.png');
  console.log((await page.evaluate(() => document.body.innerText)).slice(0, 500));
} finally {
  await browser.close();
}
