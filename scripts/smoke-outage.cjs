// Deliberate local-only failure injection. Always restore the V3 Redis service.
const {execFileSync} = require('node:child_process');
const {chromium} = require('@playwright/test');
const assert = require('node:assert/strict');
(async () => {
  let browser;
  try {
    execFileSync('docker', ['compose', 'stop', 'redis'], {stdio: 'pipe'});
    const response = await fetch('http://localhost:18080/api/v1/system/status');
    assert.equal(response.status, 503);
    assert.equal((await response.json()).dependencies.redis, 'unavailable');
    browser = await chromium.launch({headless: true, executablePath: process.env.PLAYWRIGHT_EXECUTABLE_PATH});
    const page = await browser.newPage();
    await page.goto('http://localhost:18080');
    await page.getByRole('status').filter({hasText: '部分依赖未就绪'}).waitFor();
    await page.screenshot({path: '.local/v3-p0-outage.png', fullPage: true});
    console.log('PASS: real Redis outage produces HTTP 503 and degraded UI');
  } finally {
    if (browser) await browser.close();
    execFileSync('docker', ['compose', 'start', 'redis'], {stdio: 'pipe'});
  }
})().catch(e => {console.error(e); process.exitCode = 1;});
