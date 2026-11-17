const {chromium} = require('@playwright/test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const crypto = require('node:crypto');
const accounts = JSON.parse(fs.readFileSync('.local/p1-accounts.json','utf8').replace(/^\uFEFF/,''));
const tenants = JSON.parse(fs.readFileSync('.local/p1-workspaces.json','utf8').replace(/^\uFEFF/,''));
const tenantOrigin = 'https://localhost:19443';
const platformOrigin = 'https://127.0.0.1:19444';
function otp(secret) {
  // Keycloak credentialData without secretEncoding stores raw UTF-8 bytes.
  const key = Buffer.from(secret,'utf8');
  const counter = Buffer.alloc(8); counter.writeBigUInt64BE(BigInt(Math.floor(Date.now()/30000)));
  const hash = crypto.createHmac('sha1',key).update(counter).digest();
  const offset = hash[19]&15;
  return ((hash.readUInt32BE(offset)&0x7fffffff)%1000000).toString().padStart(6,'0');
}
(async()=>{
  const browser = await chromium.launch({headless:true,...(process.env.PLAYWRIGHT_EXECUTABLE_PATH?{executablePath:process.env.PLAYWRIGHT_EXECUTABLE_PATH}:{})});
  async function login(name, origin, mfa=false) {
    const context=await browser.newContext({ignoreHTTPSErrors:true}); // Local Caddy CA only.
    const page=await context.newPage();
    await page.goto(origin+'/auth/oidc/start');
    await page.locator('#username').fill(accounts[name].username);
    await page.locator('#password').fill(accounts[name].password);
    await page.locator('#kc-login').click();
    if(mfa) {
      await page.locator('#otp').waitFor();
      await page.locator('#otp').fill('000000');
      await page.locator('#kc-login').click();
      await page.locator('#otp').waitFor();
      await page.locator('#otp').fill(otp(accounts[name].otp_secret));
      await page.locator('#kc-login').click();
    }
    await page.waitForURL(url=>url.origin===origin,{timeout:30000});
    const session=await context.request.get(origin+'/auth/session');
    if(session.status()!==200) console.log('Session rejection:', await session.json());
    assert.equal(session.status(),200,'real OIDC callback/session');
    const cookies=await context.cookies(origin);
    const cookie=cookies.find(c=>c.name===(mfa?'__Host-bi_platform':'__Host-bi_tenant'));
    assert(cookie && cookie.secure && cookie.httpOnly && cookie.sameSite==='Lax');
    await page.goto(origin+'/access');
    await page.getByText('已登录：',{exact:false}).waitFor();
    return {context,page,session:await session.json()};
  }
  try {
    const owner=await login('owner',tenantOrigin);
    for(const t of [tenants.A,tenants.B,tenants.A]) {
      await owner.page.locator('#workspace').selectOption(t);
      await owner.page.getByRole('heading',{name:'已授权门店'}).waitFor();
      await owner.page.getByText('Synthetic store two',{exact:false}).waitFor();
    }
    await owner.page.screenshot({path:'.local/p1-owner.png',fullPage:true});
    const sourceSummary=await owner.context.request.get(`${tenantOrigin}/api/v1/tenants/${tenants.A}/data-sources`);
    assert.equal(sourceSummary.status(),200);
    for(const source of await sourceSummary.json()) assert.deepEqual(Object.keys(source).sort(),['id','name','status']);
    const roles=await (await owner.context.request.get(`${tenantOrigin}/api/v1/tenants/${tenants.A}/roles`)).json();
    const brands=await (await owner.context.request.get(`${tenantOrigin}/api/v1/tenants/${tenants.A}/brands`)).json();
    const pending=await (await owner.context.request.get(`${tenantOrigin}/api/v1/tenants/${tenants.A}/invitations`)).json();
    for(const item of pending.filter(i=>i.email===accounts.invitee.email && i.status==='pending')) {
      assert.equal((await owner.context.request.delete(`${tenantOrigin}/api/v1/tenants/${tenants.A}/invitations/${item.id}`,{headers:{Origin:tenantOrigin,'X-CSRF-Token':owner.session.csrf}})).status(),200);
    }
    const invitation=await owner.context.request.post(`${tenantOrigin}/api/v1/tenants/${tenants.A}/invitations`,{headers:{Origin:tenantOrigin,'X-CSRF-Token':owner.session.csrf},data:{email:accounts.invitee.email,grants:[{role_id:roles.find(r=>r.role_key==='viewer').id,scope_type:'brand',brand_id:brands.find(b=>b.brand_code==='one').id}]}});
    assert.equal(invitation.status(),201);
    const invitationData=await invitation.json();
    const invitee=await login('invitee',tenantOrigin);
    await invitee.page.goto(invitationData.invitation_url);
    await invitee.page.waitForFunction(()=>document.querySelector('input[name=token]')?.value?.length>30);
    const accepted=invitee.page.waitForResponse(r=>r.url().endsWith('/api/v1/invitations/accept') && r.request().method()==='POST');
    await invitee.page.getByRole('button',{name:'接受',exact:true}).click();
    assert.equal((await accepted).status(),200);
    await invitee.page.locator('#workspace').selectOption(tenants.A);
    await invitee.page.getByText('Synthetic store one',{exact:false}).waitFor();
    assert.equal((await invitee.context.request.post(tenantOrigin+'/api/v1/invitations/accept',{headers:{Origin:tenantOrigin,'X-CSRF-Token':invitee.session.csrf},data:{token:invitationData.token}})).status(),404);
    const viewer=await login('viewer',tenantOrigin);
    await viewer.page.locator('#workspace').selectOption(tenants.A);
    await viewer.page.getByText('Synthetic store one',{exact:false}).waitFor();
    assert.equal(await viewer.page.getByText('Synthetic store two',{exact:false}).count(),0);
    assert.equal((await viewer.context.request.get(`${tenantOrigin}/api/v1/tenants/${tenants.B}/stores`)).status(),403);
    assert.equal((await viewer.context.request.get(`${tenantOrigin}/api/v1/tenants/${tenants.A}/members`)).status(),403);
    assert.equal((await viewer.context.request.get(platformOrigin+'/api/platform/v1/identity')).status(),401);
    assert.equal((await viewer.context.request.get(platformOrigin+'/api/platform/v1/source-connections')).status(),401);
    assert.equal((await viewer.context.request.get(`${tenantOrigin}/api/v1/tenants/${tenants.B}/data-sources`)).status(),403);
    await viewer.page.setViewportSize({width:390,height:844});
    assert(await viewer.page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    await viewer.page.screenshot({path:'.local/p1-viewer-mobile.png',fullPage:true});
    const platform=await login('platform',platformOrigin,true);
    const identity=await platform.context.request.get(platformOrigin+'/api/platform/v1/identity');
    assert.equal(identity.status(),200);
    assert.equal((await identity.json()).mfa_verified,true);
    await platform.page.getByText('平台身份：',{exact:false}).waitFor();
    assert.equal((await platform.context.request.get(platformOrigin+'/api/platform/v1/audit-events')).status(),200);
    assert.equal((await platform.context.request.get(platformOrigin+'/api/platform/v1/source-connections')).status(),200);
    await platform.page.screenshot({path:'.local/p1-platform.png',fullPage:true});
    const logout=await owner.context.request.post(tenantOrigin+'/auth/logout',{headers:{Origin:tenantOrigin,'X-CSRF-Token':owner.session.csrf},maxRedirects:0});
    assert.equal(logout.status(),303);
    assert.equal((await owner.context.request.get(tenantOrigin+'/api/v1/me/tenants')).status(),401);
    console.log('PASS: real Keycloak password login, wrong OTP rejection + correct MFA, secure cookies, A/B/A switch, one-time invitation UI acceptance, scoped viewer, platform separation, audit, logout, mobile');
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
