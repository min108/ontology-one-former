import { resolve } from 'node:path';
import { test, expect } from './runtime.mjs';
import { evidence } from './fixture.mjs';
import { a, button, c, createUser, initialPassword, login, loginCredentials, read, terms, unique } from './r3-support.mjs';

test('R12 内网办理按站点开关显示表格计算与脚本测试', async ({ browser }) => {
  const { page, context } = await login(browser, 'admin');
  const enabled = name => ['on', 'true', '1'].includes((process.env[name] ?? 'on').trim().toLowerCase());
  const tables = enabled('ONTOLOGY_TABLE_ANALYSIS');
  const scripts = enabled('ONTOLOGY_SKILL_SCRIPTS');
  try {
    const directory = (await read(page, '/api/v2/agent/workspaces/analyst')).data;
    expect(directory.table_analysis_enabled).toBe(tables);
    expect(directory.tools.some(t => t.id === 'analysis.open')).toBe(true);
    expect(directory.tools.some(t => t.id === 'analysis.compute')).toBe(tables);
    await page.goto('/apply/analysis');
    await expect(page.getByRole('heading').first()).toBeVisible();
    await expect(page.getByText(c.r12_table_disabled, {exact: true})).toHaveCount(tables ? 0 : 1);
    const id = 'SKILL-ccd5a705578c4a738e108cdb1f5d5fd2';
    const card = await invoke(page, 'skill.package_card', {skill_id: id});
    expect(card.scripts_disabled).toBe(!scripts);
    await page.goto('/build/skills/' + id);
    const testButton = button(page, c.r8_run_test);
    await expect(testButton).toBeVisible();
    await expect(page.getByText(c.r12_scripts_disabled, {exact: true})).toHaveCount(scripts ? 0 : 1);
    if (!scripts) await expect(testButton).toBeDisabled();
  } finally {
    await context.close();
  }
});

async function invoke(page, id, body) {
  const session = await read(page, '/api/auth/session');
  const response = await page.request.post('/api/v2/capabilities/' + id + ':invoke', {
    headers: { 'X-CSRF-Token': session.csrf_token, 'X-Workspace-Id': session.workspace.tenant_id },
    data: body,
  });
  expect(response.ok(), await response.text()).toBe(true);
  return (await response.json()).data;
}

test('R12 实名人员预览、停用交接、运营检查及查阅边界', async ({ browser }) => {
  const { page, context } = await login(browser, 'superadmin');
  const builder = await login(browser, 'modeler');
  const reader = await browser.newContext({ baseURL:process.env.E2E_BASE_URL });
  const viewer = {page:await reader.newPage(),context:reader};
  try {
    const actor = await read(builder.page, '/api/auth/session');
    const username = unique('r12.reader');
    await createUser(page,username,{name:'实名查阅员',role:'viewer',org:actor.workspace.tenant_id});
    await loginCredentials(viewer.page,username,initialPassword);
    const employee = '采购移交验收员', peer = '采购接手验收员', title = '供应商移交核对';
    const lines = '工号,姓名,机构,部门,岗位,在职状态\n';
    async function roster(employment) {
      await page.goto('/admin/users');
      await button(page, c.r12_roster).click();
      const dialog = page.getByRole('dialog', { name: c.r12_roster, exact: true });
      const csv = lines + 'QA1201,' + employee + ',' + actor.workspace.tenant_id + ',采购部,专员,' + employment + '\n' +
        'QA1202,' + peer + ',' + actor.workspace.tenant_id + ',采购部,专员,在职\n';
      await dialog.getByLabel(c.r12_preview).setInputFiles({ name: '人员.csv', mimeType: 'text/csv', buffer: Buffer.from(csv) });
      const row = dialog.getByRole('row').filter({ hasText: employee });
      await expect(row).toContainText(employment === '在职' ? c.r12_create : c.r12_disable);
      if (employment === '在职') {
        const before = await read(page, '/api/v2/users');
        expect(before.items.some(u => u.display_name === employee)).toBe(false);
        await page.mouse.click(3, 3);
        await expect(row).toContainText(c.r12_create);
        await expect(button(dialog, c.r12_apply)).toBeEnabled();
        await page.screenshot({ path: resolve(evidence, 'r12-roster-preview.png'), animations: 'disabled' });
      }
      await button(dialog, c.r12_apply).click();
      await expect(dialog.getByText(c.r12_imported)).toBeVisible();
    }
    await roster('在职');
    const users = (await read(page, '/api/v2/users')).items;
    const id = users.find(u => u.display_name === employee).id;
    const newId = users.find(u => u.display_name === peer).id;
    const { entity } = await invoke(builder.page, 'element.create_draft', {kind:'term',title,summary:'核对采购职责',payload:{schema:'term/1',definition:'采购事项的接手人。'}});
    await invoke(page, 'user.handoff', {action:'transfer',user_id:actor.user.id,successor_id:id,kind:'element',item_id:entity.id,confirm:true});
    await roster('离职');
    await page.goto('/admin/users?q=' + encodeURIComponent(employee));
    const row = page.getByRole('row').filter({ hasText: employee });
    await expect(row).toContainText(c.r12_wait_handoff);
    await button(row, a.r3_admin_more).click();
    await page.getByRole('menuitem', {name:c.r12_handoff}).click();
    const dialog = page.getByRole('dialog');
    const itemPicker = dialog.getByRole('combobox', {name:c.r12_pick_item});
    await itemPicker.fill(title);
    await expect(dialog.locator('.ant-select-item-option:visible').filter({hasText:title})).toHaveText(c.r12_element + ' · ' + title);
    await itemPicker.press('Enter');
    const successorPicker = dialog.getByRole('combobox', {name:c.r12_successor});
    await successorPicker.fill(peer);
    await expect(dialog.locator('.ant-select-item-option:visible').filter({hasText:peer})).toHaveText(peer + ' · ' + terms.roles.analyst);
    await successorPicker.press('Enter');
    await button(dialog,c.r12_confirm_handoff).click();
    await expect(dialog.getByText(c.r12_transferred)).toBeVisible();
    await expect(dialog.getByText(c.r12_empty_handoff)).toBeVisible();
    expect((await invoke(page,'user.handoff',{action:'list',user_id:newId})).items.some(r=>r.id===entity.id)).toBe(true);
    await page.goto('/admin/system');
    await expect(page.getByRole('heading',{name:c.r12_ready})).toBeVisible();
    await expect(page.getByText(c.r12_database + ' · ' + c.r12_ok)).toBeVisible();
    await page.screenshot({ path:resolve(evidence,'r12-operations.png') });
    await viewer.page.goto('/admin/users');
    await expect(button(viewer.page,c.r12_roster)).toHaveCount(0);
    expect((await viewer.page.request.get('/api/v2/system/operations')).status()).toBe(403);
  } finally {
    await Promise.all([context.close(),builder.context.close(),viewer.context.close()]);
  }
});
