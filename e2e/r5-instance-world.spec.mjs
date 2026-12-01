import { resolve } from 'node:path';
import { test, expect } from './runtime.mjs';
import { evidence } from './fixture.mjs';
import { login, button, c } from './r3-support.mjs';

const capture = (page, name) =>
  page.screenshot({ path: resolve(evidence, 'r5-' + name + '.png'), animations: 'disabled' });
test('R5 signed demo discovers published objects, graph and rule findings', async ({ browser }) => {
  const { context, page } = await login(browser, 'superadmin');
  try {
    await page.goto('/admin/demo');
    const tenant = page.getByRole('row').filter({ hasText: '中信建设' });
    await expect(tenant).toBeVisible();
    await button(tenant, c.r5_demo_load).click();
    const loaded = page.waitForResponse(
      (r) => r.url().includes('demo.manage_pack') && r.request().method() === 'POST',
    );
    await button(page.getByRole('dialog'), c.r5_demo_confirm).click();
    const response = await loaded;
    expect(response.ok(), await response.text()).toBe(true);
    await expect(tenant.getByText(c.r5_demo_ready, { exact: true })).toBeVisible({ timeout: 120000 });
    await expect(page.getByRole('dialog')).toHaveCount(0);
    await capture(page, 'demo');
    await button(tenant, c.r5_demo_enter).click();
    await expect(page).toHaveURL(url => url.pathname === '/ontology/objects');
    await expect(page.getByText(/演示空间 · 业务数据均为合成资料/)).toBeVisible();
    const ot = page.getByRole('link', { name: '【演示】保证金记录', exact: true });
    await expect(ot).toBeVisible();
    await capture(page, 'objects');
    await ot.click();
    await expect(page.getByText('CON-G001', { exact: true }).first()).toBeVisible();
    await capture(page, 'instance');
    async function choose(label, value) {
      await page.getByRole('combobox', {name:label}).click();
      await page.locator('.ant-select-dropdown:visible').getByText(value,{exact:true}).click();
    }
    await choose(c.r5_filter_property, '保证金金额');
    await choose(c.r5_filter_op, c.r12_inclusive_bounds);
    await page.getByLabel(c.r12_range_low,{exact:true}).fill('2500.00');
    await expect(button(page,c.r5_filters)).toBeDisabled();
    await page.getByLabel(c.r12_range_high,{exact:true}).fill('2513.47');
    await button(page,c.r5_filters).click();
    await expect(page.getByRole('cell',{name:'CON-G003',exact:true})).toHaveCount(0);
    for (const code of ['CON-G001','CON-G002'])
      await expect(page.getByRole('cell',{name:code,exact:true})).toBeVisible();
    await capture(page,'inclusive-amount');
    await choose(c.r5_filter_property, '实退日期');
    await choose(c.r5_filter_op, c.r12_present_value);
    await expect(page.getByLabel(c.r5_filter_value,{exact:true})).toHaveCount(0);
    await button(page,c.r5_filters).click();
    await expect(page.getByRole('cell',{name:'CON-G012',exact:true})).toBeVisible();
    await expect(page.getByRole('cell',{name:'CON-G001',exact:true})).toHaveCount(0);
    await page.goto('/ontology/graph');
    await page
      .getByRole('searchbox', { name: c.r5_graph_search })
      .or(page.getByRole('textbox', { name: c.r5_graph_search }))
      .fill('保证金记录');
    await page
      .getByRole('searchbox', { name: c.r5_graph_search })
      .or(page.getByRole('textbox', { name: c.r5_graph_search }))
      .press('Enter');
    await expect(page.getByRole('heading', { name: '【演示】保证金记录', exact: true })).toBeVisible();
    await expect(page.locator('canvas').first()).toBeVisible();
    await expect(page.getByRole('img', { name: c.r5_graph_canvas })).toHaveAttribute('aria-busy', 'false');
    await capture(page, 'business-graph');
    await page.getByText(c.r5_element_graph, { exact: true }).click();
    await button(page, c.r5_graph_group).click();
    await expect(page.getByRole('button', { name: /规则.*展开/ })).toBeVisible();
    await page.getByRole('button', { name: /规则.*展开/ }).click();
    await page.locator('summary').filter({ hasText: c.r5_graph_nodes }).click();
    await button(page, '【演示】履约保证金逾期未退核对').click();
    await expect(
      page.getByRole('heading', { name: '【演示】履约保证金逾期未退核对', exact: true }),
    ).toBeVisible();
    await expect(page.getByRole('img', { name: c.r5_graph_canvas })).toHaveAttribute('aria-busy', 'false');
    await capture(page, 'element-graph');
    await page.getByRole('link', { name: c.r5_open_element }).click();
    await page.locator('summary').filter({ hasText: c.r5_try }).click();
    await button(page, c.r5_run).click();
    await expect(page.getByText('CON-G001', { exact: false }).first()).toBeVisible();
    await page.getByText('CON-G001', { exact: true }).first().scrollIntoViewIfNeeded();
    await capture(page, 'rule');
    await page.getByRole('link', { name: 'CON-G001', exact: true }).click();
    const row = page.getByRole('row').filter({ hasText: 'CON-G001' });
    await button(row, c.r5_reading).click();
    await expect(page.getByText(new RegExp(c.r5_source_row + ' · '))).toBeVisible();
    await capture(page, 'source-row');
    await page.goto('/demo-space');
    await button(page, c.r5_demo_exit).click();
    await expect(page).toHaveURL(url => url.pathname === '/');
    await expect(page.getByText(/演示空间 · 业务数据均为合成资料/)).toHaveCount(0);
  } finally {
    await context.close();
  }
});
