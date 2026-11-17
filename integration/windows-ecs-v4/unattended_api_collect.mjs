import {preserveVerifiedAuth} from './verified_auth_refresh.mjs';
import {attachGrowthFailureGuard} from './source_query_failure.mjs';
// Reuse the original scraper/exporter unchanged. Headless only; never bypass login.
import fs from 'node:fs/promises';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { createRequire } from 'node:module';
import { sourceLoginRequired } from './cloud_failure.mjs';
import { safeCollectorProgress } from './cloud_process.mjs';
import {assertSourceBrand} from './source_brands.mjs';

const [rootArg, stateArg, brand, mode = 'collect'] = process.argv.slice(2);
assertSourceBrand(brand);
if (!rootArg || !stateArg || !['collect', 'preflight'].includes(mode)) {
  throw new Error('approved collector root, state and brand required');
}
const root = path.resolve(rootArg), state = path.resolve(stateArg);
await fs.mkdir(state,{recursive:true});
const phase=async value=>fs.writeFile(path.join(state,'phase.json'),JSON.stringify({phase:value,at:new Date().toISOString()}));
await phase('loading_original');
const load = name => import(pathToFileURL(path.join(root, 'src', name)).href);
const { chromium } = createRequire(path.join(root, 'package.json'))('playwright-core');
const { resolveBrowserExecutable, listBrands, selectBrand } = await load('scraper.mjs');
const {buildAdapter}=await import('./build_quark_adapter.mjs');
const {attachQuarkCapture}=await import('./quark_capture.mjs');
const {scrapeBrand}=await import(await buildAdapter(root,state,brand));
await phase('adapter_loaded');
const { restoreEncryptedAuthState, saveEncryptedAuthState } = await load('auth_state.mjs');

const original = JSON.parse(await fs.readFile(path.join(root, 'config.json'), 'utf8'));
await fs.mkdir(state, { recursive: true });
const config = { ...original, outputDir: path.join(state, 'exports'), openOutputFolderAfterExport: false };
const browserInfo = process.platform === 'linux' ? {} : await resolveBrowserExecutable();
await phase('launching_browser');
const launchBrowser=()=>chromium.launch({executablePath:browserInfo.executablePath,headless:true});
let browser = await launchBrowser();
await phase('browser_launched');
let context;
const startedAt = new Date().toISOString();
const writeStatus = async status => {
  const temp = path.join(state, 'collection-status.partial');
  await fs.writeFile(temp, JSON.stringify({ ...status, brand, started_at: startedAt, checked_at: new Date().toISOString() }));
  await fs.rename(temp, path.join(state, 'collection-status.json'));
};
try {
  context = await browser.newContext({ viewport: { width: 2560, height: 1440 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai' });
  const localAuth=path.join(state,'auth-state.bin');
  const restored=await restoreEncryptedAuthState(context,localAuth);
  await phase('auth_restore_finished');
  if (!restored.restored) throw new Error('LOGIN_REQUIRED');
  const attach=page=>attachQuarkCapture(page,{onEmptyDiagnostic:async value=>fs.writeFile(path.join(state,'empty-date-diagnostic.json'),JSON.stringify(value)),onStructure:async(id,body)=>{
    if(!/^[a-zA-Z0-9_-]+$/.test(id))throw new Error('invalid_widget_identifier');
    const dir=path.join(state,'structures');await fs.mkdir(dir,{recursive:true});
    await fs.writeFile(path.join(dir,id+'.json'),JSON.stringify(body));
  }});
  let page = await context.newPage();
  let api=attach(page),failureGuard=attachGrowthFailureGuard(page,brand);
  await page.goto(config.url, { waitUntil: 'domcontentloaded', timeout: 60000 });
  if (sourceLoginRequired(page.url())) throw new Error('LOGIN_REQUIRED');
  await phase('page_loaded');
  let frame = page.frameLocator('iframe#content-frame').frameLocator('iframe.fbi-report-iframe');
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
  } catch { throw new Error(sourceLoginRequired(page.url()) ? 'LOGIN_REQUIRED' : 'LOGIN_OR_REPORT_NOT_READY'); }
  if (!brands.includes(brand)) throw new Error('APPROVED_BRAND_NOT_AVAILABLE');
  await selectBrand(frame, brand);
  await phase('brand_selected');
  if(mode==='collect'){await api.learnPagination(frame);await phase('pagination_observed');}
  let lastTableDiagnostic=0;
  config.reportTableState=async value=>{
    await failureGuard.assert(value);
    if(Date.now()-lastTableDiagnostic<2000)return;lastTableDiagnostic=Date.now();
    await fs.writeFile(path.join(state,'table-diagnostic.json'),JSON.stringify({...value,at:new Date().toISOString()}));
  };
  config.apiCapture=api.capture;
  config.apiEmptyCapture=options=>api.captureEmpty(options);
  config.recycleReport=async()=>{
    await phase('recycling_browser');
    await saveEncryptedAuthState(context,localAuth);
    await context.close();
    await browser.close();
    if(browser.isConnected())throw Error('previous_browser_not_closed');
    await api.reset();
    await phase('browser_released');
    browser=await launchBrowser();
    context=await browser.newContext({viewport:{width:2560,height:1440},locale:'zh-CN',timezoneId:'Asia/Shanghai'});
    const renewed=await restoreEncryptedAuthState(context,localAuth);
    if(!renewed.restored)throw Error('LOGIN_REQUIRED');
    page=await context.newPage();api=attach(page);failureGuard=attachGrowthFailureGuard(page,brand);
    frame=page.frameLocator('iframe#content-frame').frameLocator('iframe.fbi-report-iframe');
    await page.goto(config.url,{waitUntil:'domcontentloaded',timeout:60000});
    if(sourceLoginRequired(page.url()))throw Error('LOGIN_REQUIRED');
    await frame.locator('body').waitFor({state:'visible',timeout:60000});
    let ready=false;const deadline=Date.now()+60000;
    while(Date.now()<deadline){
      try{const values=await listBrands(frame);if(values.includes(brand)){ready=true;break;}}catch{}
      await new Promise(resolve=>setTimeout(resolve,1000));
    }
    if(!ready)throw Error('APPROVED_BRAND_NOT_AVAILABLE');
    await selectBrand(frame,brand);
    await api.learnPagination(frame);
    config.apiCapture=api.capture;
    await phase('browser_recycled_brand_verified');
    return {page,reportFrame:frame};
  };
  if (mode === 'preflight') {
    await saveEncryptedAuthState(context,localAuth);
    await fs.writeFile(path.join(state,'auth-refresh.json'),JSON.stringify({verified:true,brand,at:new Date().toISOString()}),{mode:0o600});
    await writeStatus({ status: 'preflight_passed', collected: false });
    console.log('HEADLESS_PREFLIGHT_PASS');
  } else {
    await writeStatus({ status: 'collecting' });
    const checkpointPath = path.join(state, 'checkpoint.json');
    const checkpoint = { source: config.url, brand, startedAt,
      capturedAt: startedAt, runStatus: 'in_progress', completedTabs: [], datasets: [], errors: [] };
    const targetKeys=process.argv[6]?JSON.parse(process.argv[6]):null;
    const allowed=new Set(targetKeys??[]);let progressWrites=Promise.resolve();
    const final = await scrapeBrand({ page, reportFrame: frame, checkpoint, checkpointPath, config,targetKeys,
      onProgress: message => {
        const safe=safeCollectorProgress(message,allowed);
        if(safe)progressWrites=progressWrites.then(()=>fs.appendFile(path.join(state,'progress.jsonl'),JSON.stringify({...safe,at:new Date().toISOString()})+'\n')).catch(()=>{});
      } });
    await progressWrites;
    if(final.errors.length||final.runStatus==='completed_with_errors'){
      if(final.errors.some(e=>String(e.error??'').includes('SOURCE_QUERY_PERMISSION_DENIED')))throw Error('SOURCE_QUERY_PERMISSION_DENIED');
      throw new Error('COLLECTION_HAS_FAILED_TABS');
    }
    final.runStatus = 'accepted_for_export';
    await fs.writeFile(checkpointPath, JSON.stringify(final));
    const outputPath=path.join(state,'api-datasets.json');
    await fs.writeFile(outputPath,JSON.stringify({schema_version:1,test_only:true,brand_name:brand,captured_at:new Date().toISOString(),datasets:final.datasets}));
    // Session renewal stays encrypted in this dedicated state directory.
    await saveEncryptedAuthState(context, path.join(state, 'auth-state.bin'));
    await writeStatus({ status: 'exported', output_path: outputPath,
      completed_at: new Date().toISOString(), test_only: true });
    console.log('COLLECTION_EXPORT_COMPLETED');
  }
} catch (error) {
  // Preserve refreshed credentials even when a business tab fails, but only
  // after a fresh authenticated report/brand check. Never publish a login page.
  if(error.message!=='LOGIN_REQUIRED')await preserveVerifiedAuth({context,url:config.url,brand,listBrands,save:async c=>{
    await saveEncryptedAuthState(c,path.join(state,'auth-state.bin'));
    await fs.writeFile(path.join(state,'auth-refresh.json'),JSON.stringify({verified:true,at:new Date().toISOString()}),{mode:0o600});
  }});
  const known = new Set(['pagination_example_unavailable','pagination_template_unobserved','LOGIN_REQUIRED','LOGIN_OR_REPORT_NOT_READY','APPROVED_BRAND_NOT_AVAILABLE',
    'COLLECTION_HAS_FAILED_TABS','SOURCE_QUERY_PERMISSION_DENIED']);
  const code = known.has(error.message) ? error.message : 'COLLECTION_FAILED';
  const diagnostic=String(error.message).split('\n')[0].replace(/https?:\/\/\S+/g,'[url]').replace(/[A-Za-z0-9_-]{24,}/g,'[redacted]').slice(0,200);
  await writeStatus({ status: 'blocked', error_code: code, diagnostic, collected: false });
  console.log(code);
  process.exitCode = 2;
} finally {
  if (context) await context.close();
  await browser.close();
}
