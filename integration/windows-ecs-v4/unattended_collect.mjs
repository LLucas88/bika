// Reuse the original scraper/exporter unchanged. Headless only; never bypass login.
import fs from 'node:fs/promises';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { createRequire } from 'node:module';

const [rootArg, stateArg, brand, mode = 'collect'] = process.argv.slice(2);
if (!rootArg || !stateArg || brand !== '演示品牌丙' || !['collect', 'preflight'].includes(mode)) {
  throw new Error('approved collector root, state and brand required');
}
const root = path.resolve(rootArg), state = path.resolve(stateArg);
const load = name => import(pathToFileURL(path.join(root, 'src', name)).href);
const { chromium } = createRequire(path.join(root, 'package.json'))('playwright-core');
const { resolveBrowserExecutable, listBrands, selectBrand, scrapeBrand } = await load('scraper.mjs');
const { restoreEncryptedAuthState, saveEncryptedAuthState } = await load('auth_state.mjs');
const { exportExcel } = await load('export_excel.mjs');
const original = JSON.parse(await fs.readFile(path.join(root, 'config.json'), 'utf8'));
await fs.mkdir(state, { recursive: true });
const config = { ...original, outputDir: path.join(state, 'exports'), openOutputFolderAfterExport: false };
const browserInfo = await resolveBrowserExecutable();
const browser = await chromium.launch({ executablePath: browserInfo.executablePath, headless: true });
let context;
const startedAt = new Date().toISOString();
const writeStatus = async status => {
  const temp = path.join(state, 'collection-status.partial');
  await fs.writeFile(temp, JSON.stringify({ ...status, brand, started_at: startedAt, checked_at: new Date().toISOString() }));
  await fs.rename(temp, path.join(state, 'collection-status.json'));
};
try {
  context = await browser.newContext({ viewport: { width: 2560, height: 1440 }, locale: 'zh-CN' });
  const originalAuth = path.resolve(root, original.authStateFile || 'runtime/auth-state.bin');
  const localAuth = path.join(state, 'auth-state.bin');
  const candidates = await Promise.all([originalAuth, localAuth].map(async file => {
    try { return { file, mtime: (await fs.stat(file)).mtimeMs }; } catch { return { file, mtime: -1 }; }
  }));
  const authPath = candidates.sort((a,b) => b.mtime-a.mtime)[0].file;
  const restored = await restoreEncryptedAuthState(context, authPath);
  if (!restored.restored) throw new Error('LOGIN_REQUIRED');
  const page = await context.newPage();
  await page.goto(config.url, { waitUntil: 'domcontentloaded', timeout: 60000 });
  const frame = page.frameLocator('iframe#content-frame').frameLocator('iframe.fbi-report-iframe');
  let brands;
  try {
    await frame.locator('body').waitFor({ state: 'visible', timeout: 60000 });
    // The iframe body exists before the asynchronous brand filter is ready.
    // Preserve the original scraper's readiness allowance instead of treating
    // one early selector miss as an expired login.
    const readyDeadline = Date.now() + 60000;
    while (Date.now() < readyDeadline) {
      try {
        brands = await listBrands(frame);
        if (brands.length) break;
      } catch { /* report/filter may still be loading; no session data in logs */ }
      await new Promise(resolve => setTimeout(resolve, 1000));
    }
    if (!brands?.length) throw new Error('report_not_ready');
  } catch { throw new Error('LOGIN_OR_REPORT_NOT_READY'); }
  if (!brands.includes(brand)) throw new Error('APPROVED_BRAND_NOT_AVAILABLE');
  await selectBrand(frame, brand);
  if (mode === 'preflight') {
    await writeStatus({ status: 'preflight_passed', collected: false });
    console.log('HEADLESS_PREFLIGHT_PASS');
  } else {
    await writeStatus({ status: 'collecting' });
    const checkpointPath = path.join(state, 'checkpoint.json');
    const checkpoint = { source: config.url, brand, startedAt,
      capturedAt: startedAt, runStatus: 'in_progress', completedTabs: [], datasets: [], errors: [] };
    const final = await scrapeBrand({ page, reportFrame: frame, checkpoint, checkpointPath, config,
      onProgress: () => {} });
    final.runStatus = 'accepted_for_export';
    await fs.writeFile(checkpointPath, JSON.stringify(final));
    const result = await exportExcel({ automationRoot: state, checkpoint: final, config,
      verifyAllSheets: true, onProgress: () => {} });
    if (result.errorTabs.length) throw new Error('COLLECTION_HAS_FAILED_TABS');
    // Session renewal stays encrypted in this dedicated state directory.
    await saveEncryptedAuthState(context, path.join(state, 'auth-state.bin'));
    await writeStatus({ status: 'exported', output_path: result.outputPath,
      completed_at: new Date().toISOString(), test_only: true });
    console.log('COLLECTION_EXPORT_COMPLETED');
  }
} catch (error) {
  const known = new Set(['LOGIN_REQUIRED','LOGIN_OR_REPORT_NOT_READY','APPROVED_BRAND_NOT_AVAILABLE',
    'COLLECTION_HAS_FAILED_TABS']);
  const code = known.has(error.message) ? error.message : 'COLLECTION_FAILED';
  await writeStatus({ status: 'blocked', error_code: code, collected: false });
  console.log(code);
  process.exitCode = 2;
} finally {
  if (context) await context.close();
  await browser.close();
}
