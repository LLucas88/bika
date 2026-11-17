const { chromium, expect } = require('@playwright/test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { execFileSync } = require('node:child_process');

(async () => {
  if (!process.env.BI_SCENARIO_CONTROL || !process.env.BI_SCENARIO_REPORT)
    throw new Error('SCENARIO_REQUIRED');
  const control = JSON.parse(fs.readFileSync(process.env.BI_SCENARIO_CONTROL, 'utf8'));
  const invoke = (...args) => JSON.parse(execFileSync(control[0], [...control.slice(1), ...args], {
    env: process.env, encoding: 'utf8', timeout: 150000, stdio: ['pipe', 'pipe', 'pipe'],
  }));
  const cases = invoke('snapshot');
  assert.deepEqual(Object.keys(cases).sort(), ['mysql', 'pg']);
  const base = process.env.BI_P5_BASE_URL;
  const browser = await chromium.launch({ headless: true,
    ...(process.env.PLAYWRIGHT_EXECUTABLE_PATH ? { executablePath: process.env.PLAYWRIGHT_EXECUTABLE_PATH } : {}) });
  const evidence = {};
  try {
    const context = await browser.newContext({ ignoreHTTPSErrors: true });
    const page = await context.newPage();
    const errors = [];
    page.on('pageerror', e => errors.push(e.message));
    await page.goto(base + '/access');
    await page.getByRole('link', { name: /通过 OIDC 登录/ }).click();
    await page.getByLabel(/用户名|邮箱|username/i).fill(process.env.BI_P5_EMAIL);
    await page.locator('input[name="password"]').fill(process.env.BI_P5_PASSWORD);
    await page.getByRole('button', { name: /登录|log in|sign in/i }).click();
    await page.waitForURL(url => url.origin === new URL(base).origin);
    const sessionResponse = await context.request.get(base + '/auth/session');
    assert.equal(sessionResponse.status(), 200);
    const session = await sessionResponse.json();
    const headers = { Origin: base, 'X-CSRF-Token': session.csrf };
    const request = async (path, method = 'GET', data, status = 200) => {
      const r = await context.request.fetch(base + path, { method, headers, ...(data ? { data } : {}) });
      assert.equal(r.status(), status, `${method} ${path}: expected ${status}, got ${r.status()}`);
      return r;
    };
    const query = { date_from: '2026-01-01', date_to: '2026-01-02', dimensions: ['currency'] };
    for (const engine of ['pg', 'mysql']) {
      const c = cases[engine];
      const other = cases[engine === 'pg' ? 'mysql' : 'pg'];
      const root = `/api/v1/tenants/${c.tenant}`;
      let metrics = await (await request(root + '/metrics')).json();
      let metric = metrics.find(m => m.metric_key === 'source.net_amount_sum');
      if (!metric) {
        metric = await (await request(root + '/metrics', 'POST', { metric_key: 'source.net_amount_sum', dataset_id: c.dataset }, 201)).json();
        await request(`${root}/metrics/${metric.id}/versions/1/publish`, 'POST');
      }
      const payload = { title: `Synthetic ${engine} ${process.env.BI_SCENARIO_PHASE}`, layout: { columns: 12 },
        widgets: [{ metric_id: metric.id, visualization: 'line', title: 'Synthetic source sum', query,
          display: { unit: 'CNY' } }] };
      const dashboard = await (await request(root + '/dashboards', 'POST', payload, 201)).json();
      await request(`${root}/dashboards/${dashboard.id}`, 'PATCH', { ...payload, title: payload.title + ' edited' });
      await request(`${root}/dashboards/${dashboard.id}/publish`, 'POST');
      const saved = await (await request(`${root}/dashboards/${dashboard.id}`)).json();
      assert.equal(saved.status, 'published');
      assert.equal(saved.revision, 3);
      await request(`/api/v1/tenants/${other.tenant}/dashboards/${dashboard.id}`, 'GET', undefined, 404);
      await request(`${root}/metrics/${metric.id}/query`, 'POST', { ...query, store_ids: [other.store] }, 403);

      async function view(expected) {
        const trendResponse = page.waitForResponse(r => {
          if (r.url() !== `${base}${root}/metrics/${metric.id}/query` || r.request().method() !== 'POST') return false;
          const body = r.request().postDataJSON();
          return body.date_from === query.date_from && body.date_to === query.date_to &&
            JSON.stringify(body.dimensions) === JSON.stringify(['business_date', 'currency']);
        }).then(value => ({ value }), error => ({ error }));
        const response = page.waitForResponse(r => {
          if (r.url() !== `${base}${root}/metrics/${metric.id}/query` || r.request().method() !== 'POST') return false;
          const body = r.request().postDataJSON();
          return body.date_from === query.date_from && body.date_to === query.date_to &&
            JSON.stringify(body.dimensions) === JSON.stringify(query.dimensions);
        }).then(value => ({ value }), error => ({ error }));
        await page.goto(base);
        const tenant = page.getByRole('combobox', { name: '选择组织' });
        await expect(tenant.locator(`option[value="${c.tenant}"]`)).toHaveCount(1);
        await tenant.selectOption(c.tenant);
        await page.getByRole('button', { name: '我的看板' }).click();
        const picker = page.getByRole('combobox', { name: '选择我的看板' });
        await expect(picker.locator(`option[value="${dashboard.id}"]`)).toHaveCount(1);
        await picker.selectOption(dashboard.id);
        const received = await response;
        if (received.error) throw received.error;
        const r = received.value;
        assert.equal(r.status(), 200);
        const live = await r.json();
        assert.equal(live.data_status, 'has_data');
        assert.deepEqual(live.rows, [{ currency: 'CNY', value: expected.total }]);
        assert.equal(live.freshness, 'healthy');
        assert.equal(new Date(live.data_as_of).getTime(), new Date(expected.checkpoint.data_as_of).getTime());
        await expect(page.locator('.metric-card.primary .metric-value')).toHaveText(`${expected.total} CNY`);
        const trendReceived = await trendResponse;
        if (trendReceived.error) throw trendReceived.error;
        const trend = trendReceived.value;
        assert.equal(trend.status(), 200);
        assert.deepEqual((await trend.json()).rows, [{ business_date: '2026-01-01', currency: 'CNY', value: expected.total }]);
        await expect(page.locator('.chart-card canvas')).toBeVisible();
        await expect(page.locator('.metric-card .status-pill').filter({ hasText: '数据正常' })).toBeVisible();
        return live;
      }
      const initial = await view(c);
      const updated = invoke('update', engine);
      assert.equal(updated.checkpoint_advanced, true);
      assert.equal(updated.idempotent, true);
      const refreshed = await view(updated);
      assert.notEqual(refreshed.data_as_of, initial.data_as_of);
      assert.notEqual(refreshed.rows[0].value, initial.rows[0].value);
      const jobs = [];
      for (const format of ['csv', 'xlsx']) {
      const job = await (await request(root + '/exports', 'POST', { dashboard_id: dashboard.id, format }, 202)).json();
      jobs.push(job);
      await expect.poll(async () => (await (await request(`${root}/exports/${job.id}`)).json()).status,
        { timeout: 60000, intervals: [300, 500, 1000] }).toBe('succeeded');
      const download = await request(`${root}/exports/${job.id}/download`);
      execFileSync(process.env.BI_PYTHON_EXECUTABLE, ['scripts/check-release-export.py', format, updated.total],
        { input: await download.body(), env: process.env, stdio: ['pipe', 'pipe', 'pipe'] });
      await request(`/api/v1/tenants/${other.tenant}/exports/${job.id}/download`, 'GET', undefined, 404);
      }
      invoke('revoke-export', engine);
      for (const job of jobs) await request(`${root}/exports/${job.id}/download`, 'GET', undefined, 403);
      await request(root + '/exports', 'POST', { dashboard_id: dashboard.id, format: 'csv' }, 403);
      // Restore only synthetic fixture permissions so the next engine can test
      // object ownership (404) independently of this revocation (403).
      invoke('restore-export');
      evidence[engine] = { published_write: true, source_update: true, checkpoint_advanced: true,
        idempotent: true, export_download: true, xlsx_download: true, export_revoked: true, cross_tenant: true,
        browser_value: true, freshness: true, source_before: c.total, source_after: updated.total,
        source_rows_before: c.count, source_rows_after: updated.count,
        data_as_of_before: initial.data_as_of, data_as_of_after: refreshed.data_as_of };
      console.log(`PASS: ${engine} real source ${c.total} -> ${updated.total}; browser, checkpoint, replay, write, export authorization`);
    }
    const viewer = await browser.newContext({ ignoreHTTPSErrors: true });
    const vp = await viewer.newPage();
    await vp.goto(base + '/access');
    await vp.getByRole('link', { name: /通过 OIDC 登录/ }).click();
    await vp.getByLabel(/用户名|邮箱|username/i).fill(process.env.BI_VIEWER_EMAIL);
    await vp.locator('input[name="password"]').fill(process.env.BI_VIEWER_PASSWORD);
    await vp.getByRole('button', { name: /登录|log in|sign in/i }).click();
    await vp.waitForURL(url => url.origin === new URL(base).origin);
    assert.equal((await viewer.request.get(`${base}/api/v1/tenants/${cases.pg.tenant}/metrics`)).status(), 200);
    assert.equal((await viewer.request.get(`${base}/api/v1/tenants/${cases.mysql.tenant}/metrics`)).status(), 403);
    await viewer.close();
    assert.deepEqual(errors, []);
    fs.writeFileSync(process.env.BI_SCENARIO_REPORT, JSON.stringify(evidence, null, 2));
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
