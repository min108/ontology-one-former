import {resolve} from 'node:path';
import {execFileSync} from 'node:child_process';
import {test,expect} from './runtime.mjs';
import {evidence} from './fixture.mjs';
import {login,button,c,read} from './r3-support.mjs';
const shot=(page,name)=>page.screenshot({path:resolve(evidence,'r7-'+name+'.png'),animations:'disabled'});
async function tool(page,title){
 const input=page.getByRole('combobox',{name:c.r7_operation,exact:true});await input.click();await input.fill(title);
 await page.locator('.ant-select-item-option').filter({hasText:title}).first().click();
}
test('R7 real assistant workspaces persist confirmed action and actual analytical receipt',async({browser})=>{
 const {context,page}=await login(browser,'superadmin');
 try{
  await page.goto('/build');await page.getByRole('link',{name:c.r7_builder,exact:true}).last().click();
  await page.getByLabel(c.r7_question,{exact:true}).fill('登记采购核对场景');
  await tool(page,'发起业务场景');await page.getByLabel(c.r6_scene_name,{exact:true}).fill('采购合同助手新建');
  await page.getByLabel(c.r6_proposition,{exact:true}).fill('核对合同登记和到期付款');
  await button(page,c.r7_send).click();await expect(button(page,c.r7_confirm)).toBeVisible({timeout:25000});
  await shot(page,'confirmation');await page.reload();await button(page,c.r7_confirm).click();
  await expect(page.getByRole('link',{name:c.r7_open_result})).toBeVisible({timeout:25000});
  await shot(page,'result');await page.getByRole('link',{name:c.r7_open_result}).click();
  await expect(page).toHaveURL(/\/build\/scenarios\/SCN-/);
  await page.goto('/apply');await page.getByRole('link',{name:c.r7_analyst,exact:true}).last().click();
  await page.getByLabel(c.r7_question,{exact:true}).fill('查阅已发布的合同制度');await tool(page,'检索内容');
  await page.getByLabel(c.r7_keyword,{exact:true}).fill('合同');await button(page,c.r7_send).click();
  await expect(page.locator('summary').filter({hasText:c.r7_receipt})).toBeVisible({timeout:25000});
  await page.locator('summary').filter({hasText:c.r7_receipt}).click();await shot(page,'analyst');
  const id=new URL(page.url()).searchParams.get('conversation');expect(id).toBeTruthy();
  await page.reload();await expect(page.getByText('查阅已发布的合同制度',{exact:true}).last()).toBeVisible();
  await button(page,c.r7_new).click();await page.getByLabel(c.r7_question,{exact:true}).fill('请查询已发布的合同内容');
  await button(page,c.r7_send).click();await expect(page.getByText('将查询已发布的合同内容。',{exact:true})).toBeVisible({timeout:65000});
  await expect(page.locator('summary').filter({hasText:c.r7_receipt})).toBeVisible();await shot(page,'planned');
 }finally{await context.close();}
});

test('R12 到期确认重开后重新核对同一事项', async ({ browser }) => {
  const { context, page } = await login(browser, 'superadmin');
  try {
    await page.goto('/build/assistant');
    await button(page, c.r7_new).click();
    await page.getByLabel(c.r7_question, { exact: true }).fill('重新核对签收与移交');
    await tool(page, '发起业务场景');
    await page.getByLabel(c.r6_scene_name, { exact: true }).fill('签收原册移交核对');
    await page.getByLabel(c.r6_proposition, { exact: true }).fill('核对原册签收和移交时间');
    await button(page, c.r7_send).click();
    await expect(button(page, c.r7_confirm)).toBeVisible({ timeout: 25000 });
    const conversation = new URL(page.url()).searchParams.get('conversation');
    const path = '/api/v2/agent/conversations/' + conversation;
    const initial = (await read(page, path)).data.runs[0];
    execFileSync(process.env.E2E_PYTHON || 'python', [
      'e2e/age_frozen_confirmation.py', conversation, initial.actions[0].id,
    ]);
    await page.reload();
    await expect(button(page, c.r12_renew_step)).toBeVisible();
    await expect(button(page, c.r7_confirm)).toHaveCount(0);
    await shot(page, 'expired-approval');
    await button(page, c.r12_renew_step).click();
    await expect(button(page, c.r7_confirm)).toBeVisible({ timeout: 25000 });
    await button(page, c.r7_confirm).click();
    await expect(page.getByRole('link', { name: c.r7_open_result })).toBeVisible({ timeout: 25000 });
    const history = (await read(page, path)).data.runs;
    expect(history).toHaveLength(2);
    expect(history[0].actions[0].status).toBe('executed');
    expect(history[1].id).toBe(initial.id);
    expect(history[1].actions[0].renewed_run_id).toBe(history[0].id);
    expect(history[1].receipts).toEqual([]);
  } finally {
    await context.close();
  }
});

test('R12 builder shows the current scope of a revision before an owner can decide', async ({browser}) => {
  const {page, context} = await login(browser, 'modeler');
  try {
    await page.goto('/build/assistant');
    const published = (await read(page, '/api/v2/elements?kind=data&status=published&page_size=1')).data.items;
    expect(published).toHaveLength(1);
    const entity = (await read(page, '/api/v2/elements/' + published[0].id)).data.entity;
    await button(page, c.r7_new).click();
    await page.getByLabel(c.r7_question, {exact:true}).fill('发起修订前请核对这项数据的影响范围');
    await tool(page, '发起要素修订');
    await page.getByLabel(c.r7_element_id, {exact:true}).fill(entity.id);
    await page.getByLabel(c.r7_version, {exact:true}).fill(String(entity.version));
    await page.getByLabel(c.r8_reason, {exact:true}).fill('先核对实际依赖再决定是否修订');
    await button(page, c.r7_send).click();
    await expect(button(page, c.r7_confirm)).toBeVisible({timeout:25000});
    const cid = new URL(page.url()).searchParams.get('conversation');
    const card = (await read(page, '/api/v2/agent/conversations/' + cid)).data.runs[0].actions[0];
    expect(card.impact_changed).toBe(false);
    const counts = [c.r12_impact_direct + ' ' + card.impact.direct,
      c.r12_impact_indirect + ' ' + card.impact.indirect, c.r12_impact_modules + ' ' + card.impact.dependent_modules];
    await expect(page.getByText(counts.join(' · '), {exact:!card.impact.truncated})).toBeVisible();
    await shot(page, 'scope-before-revision');
    await page.getByRole('button', {name:'取消', exact:true}).click();
    await expect(button(page, c.r7_confirm)).toHaveCount(0);
    const unchanged = (await read(page, '/api/v2/elements/' + entity.id)).data.entity;
    expect([unchanged.status, unchanged.version]).toEqual(['published', entity.version]);
  } finally {
    await context.close();
  }
});
