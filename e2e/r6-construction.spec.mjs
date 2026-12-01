import {resolve} from 'node:path';
import {test,expect} from './runtime.mjs';
import {evidence} from './fixture.mjs';
import {login,button,c,createUser,initialPassword,loginCredentials,read,terms,unique} from './r3-support.mjs';

const capture=(page,name)=>page.screenshot({path:resolve(evidence,'r6-'+name+'.png'),animations:'disabled'});
async function commit(page,id,click){
 const req=page.waitForResponse(r=>r.url().includes('/capabilities/'+id+':invoke')&&r.request().method()==='POST');
 const [response]=await Promise.all([req,click()]);expect(response.ok(),await response.text()).toBe(true);
 return (await response.json()).data;
}
async function option(page,label,value){
 await page.getByRole('combobox',{name:label,exact:true}).click();
 await page.locator('.ant-select-item-option-content').filter({hasText:value}).first().click();
 await page.keyboard.press('Escape');
}
test('R6 drag a ledger from home, preserve raw values and publish confirmed fields',async({browser})=>{
 const {context,page}=await login(browser,'modeler');
 try{
  await page.goto('/');
  const standard=await page.evaluate(async()=>{
   const session=await(await fetch('/api/auth/session')).json();
   const r=await fetch('/api/v2/capabilities/element.list:invoke',{method:'POST',headers:{'Content-Type':'application/json','X-Workspace-Id':session.workspace.tenant_id,'X-CSRF-Token':session.csrf_token},body:JSON.stringify({kind:'data',status:'published',page:1,page_size:30})});
   if(!r.ok)throw Error('目录查询 '+r.status);const value=await r.json();return (value.data||value).items.find(i=>i.title.includes('附件齐备'))?.title;
  });
  expect(standard).toBeTruthy();
  const transfer=await page.evaluateHandle(name=>{const dt=new DataTransfer();dt.items.add(new File(['\ufeff'+name+',内部备注\r\n齐备,原文甲\r\n待补,原文乙\r\n'],'合同台账.csv',{type:'text/csv'}));return dt;},standard);
  await page.dispatchEvent('body','dragenter',{dataTransfer:transfer});await page.dispatchEvent('body','drop',{dataTransfer:transfer});
  await button(page,c.home_intake_datasets).click();await expect(page).toHaveURL(/\/build\/ledgers\?/);
  await expect(page.getByText('合同台账.csv',{exact:true})).toBeVisible();await capture(page,'intake');
  await button(page,c.r6_upload_ledger).click();await expect(page.getByRole('heading',{name:'合同台账',exact:true})).toBeVisible();
  await page.getByLabel(c.r6_grain,{exact:true}).fill('一行一份业务记录，原单位与原表相同');
  await commit(page,'dataset.confirm_grain',()=>button(page,c.r6_save_grain).click());
  await commit(page,'dataset.match_columns',()=>button(page,c.r6_run_match).click());
  await button(page.getByRole('row').filter({hasText:standard}).first(),c.r6_edit).click();
  await option(page,c.r6_standard_name,standard);await page.getByLabel(c.r6_mapping_reason).fill('已核对业务含义、记录粒度和原始单位');
  await commit(page,'dataset.confirm_column',()=>button(page,c.r6_confirm_field).click());
  await button(page.getByRole('row').filter({hasText:'内部备注'}).first(),c.r6_edit).click();
  await page.getByLabel(c.r6_mapping_reason).fill('保留原始说明，仅供回查');
  await commit(page,'dataset.confirm_column',()=>button(page,c.r6_ignore_field).click());
  await page.getByRole('tab',{name:c.r6_all_columns}).click();
  await button(page,c.r6_raw_rows).click();await expect(page.getByText('原文甲',{exact:true})).toBeVisible();
  await capture(page,'ledger');
  await page.locator('summary').filter({hasText:c.r6_publish_book}).click();
  await page.getByLabel(c.r6_ack_columns).check();await button(page,c.r6_publish_book).click();
  await commit(page,'dataset.publish',()=>button(page,c.r6_confirm_action).click());
  await page.reload();await expect(page.getByText('已发布',{exact:true}).first()).toBeVisible();
  await transfer.dispose();
 }finally{await context.close();}
});
test('R6 manually build a scenario from proposition to fifth-step acceptance',async({browser})=>{
 const {context,page}=await login(browser,'superadmin');
 const memberContext=await browser.newContext({viewport:{width:1366,height:768},baseURL:process.env.E2E_BASE_URL});
 try{
  const username = unique('r12.gap');
  const memberName = '保证金核对经办人';
  await createUser(page, username, { name: memberName, role: 'analyst', org: 'hq' });
  const member = await memberContext.newPage();
  await loginCredentials(member, username, initialPassword);
  const memberSession = await read(member, '/api/auth/session');
  expect(memberSession.permissions.can_edit).toBe(false);
  await page.goto('/build/scenarios');await page.locator('summary').filter({hasText:c.r6_scene_start}).click();
  await page.getByLabel(c.r6_scene_name).fill('保证金退还核对');await page.getByLabel(c.r6_proposition).fill('逐笔核对到期保证金办理状态');
  await commit(page,'scenario.propose',()=>button(page,c.r6_scene_start).click());
  await expect(page.getByLabel(c.r6_goal)).toBeVisible();
  for(const [label,value] of [[c.r6_goal,'跟进退款'],[c.r6_scope_in,'履约保证金'],[c.r6_scope_out,'投标保证金'],[c.r6_start_event,'签订合同'],[c.r6_end_result,'确认退款']])await page.getByLabel(label,{exact:true}).fill(value);
  await commit(page,'scenario.save',()=>button(page,c.r6_save_scope).click());
  for(const [i,name] of ['登记合同','核对到期日','确认退款'].entries()){
   await button(page,c.r6_add_step).click();await page.getByLabel(c.r6_step_name+' '+(i+1),{exact:true}).fill(name);
   await page.getByLabel(c.r6_actor,{exact:true}).nth(i).fill('合同经办');await page.getByLabel(c.r6_step_confirmed).nth(i).check();
  }
  await commit(page,'scenario.panorama_update',()=>button(page,c.r6_save_steps).click());
  async function advance(third=false){await button(page,third?c.r6_next_build:c.r6_next).click();await commit(page,'scenario.advance',()=>button(page,c.r6_confirm_action).click());}
  await advance();await page.getByLabel(c.r6_problem,{exact:true}).fill('哪笔保证金已经到期');await option(page,c.r6_select_step,'核对到期日');
  await commit(page,'scenario.problem_save',()=>button(page,c.r6_save_problem).click());await advance();
  await option(page,c.r6_select_problem,'哪笔保证金已经到期');await page.getByLabel(c.r6_usage,{exact:true}).fill('列出需要跟进的保证金');
  await page.getByLabel(c.r6_standard,{exact:true}).fill('列明合同号和到期日');await page.getByLabel(c.r6_decision,{exact:true}).fill('负责人决定是否催办');
  await commit(page,'scenario.usage_save',()=>button(page,c.r6_save_usage).click());await expect(page.getByRole('heading',{name:'列出需要跟进的保证金'})).toBeVisible();await capture(page,'scenario-usage');
  const basisQuestion = '退还保证金需要留存什么依据';
  await option(page, c.r6_select_problem, '哪笔保证金已经到期');
  await option(page, c.r6_usage_type, c.r6_basis);
  await page.getByLabel(c.r6_usage, { exact: true }).fill(basisQuestion);
  await page.getByLabel(c.r6_standard, { exact: true }).fill('列明签收依据');
  await page.getByLabel(c.r6_decision, { exact: true }).fill('经办人核对原件');
  await commit(page, 'scenario.usage_save', () => button(page, c.r6_save_usage).click());
  await expect(page.getByRole('heading', { name: basisQuestion })).toBeVisible();
  await advance(true);
  await expect(page.getByRole('heading', { name: c.r6_references, exact: true })).toBeVisible();
  const guideUrl = await page.getByRole('link', { name: c.r8_guide, exact: true }).getAttribute('href');
  async function invite(role) {
    const members = page.locator('details').filter({ has: page.locator('summary').filter({ hasText: c.r6_members }) });
    if (!(await members.evaluate((details) => details.open))) await members.locator('summary').click();
    await expect(members).toHaveJSProperty('open', true);
    const person = page.getByRole('combobox', { name: c.r6_select_person, exact: true });
    await members.locator('.ant-select').filter({ has: person }).click();
    await expect(person).toBeFocused();
    await page.keyboard.insertText(memberName);
    await page.locator('.ant-select-item-option-content').filter({ hasText: memberName }).click();
    await option(page, c.r6_my_role, role);
    await button(page, c.r6_invite).click();
    await commit(page, 'scenario.member_invite', () => button(page, c.r6_confirm_action).click());
  }
  await invite(c.r6_contributor);
  await member.goto(guideUrl);
  const gap = (surface, question) =>
    surface.getByRole('article').filter({ has: surface.getByRole('heading', { name: new RegExp(question) }) });
  const ruleGap = gap(member, '列出需要跟进的保证金'),
    basisGap = gap(member, basisQuestion);
  const topBar = member.locator('[data-topbar]');
  await expect(topBar.getByText(terms.ontology.contributor, { exact: true })).toBeVisible();
  await expect(ruleGap).toBeVisible();
  await expect(button(ruleGap, c.r4a1_legacy_create)).toHaveCount(0);
  await ruleGap.scrollIntoViewIfNeeded();
  await capture(member, 'scenario-gap-contributor');
  await invite(c.r6_builder);
  await member.reload();
  await expect(topBar.getByText(terms.ontology.builder, { exact: true })).toBeVisible();
  await expect(topBar.getByText(c.r3_ui_readonly, { exact: true })).toHaveCount(0);
  await basisGap.getByRole('combobox', { name: c.r8_gap_status, exact: true }).click();
  await member.locator('.ant-select-item-option-content').filter({ hasText: c.r8_verify }).click();
  await commit(member, 'scenario.requirement_update', () => button(basisGap, c.r8_save_gap).click());
  await expect(basisGap.locator('p').filter({ hasText: c.r8_verify })).toBeVisible();
  async function fillGap(card, title, kind, target) {
    await button(card, c.r4a1_legacy_create).click();
    const dialog = member.getByRole('dialog', { name: c.r4a1_legacy_create_title });
    await dialog.getByLabel(c.r4a1_legacy_name, { exact: true }).fill(title);
    await dialog.getByLabel(c.r4a1_legacy_content, { exact: true }).fill('向经办岗核对该保证金的签收凭据。');
    const request = member.waitForRequest(
      (r) => r.url().endsWith('/scenario.create_draft:invoke') && r.method() === 'POST',
    );
    const draft = await commit(member, 'scenario.create_draft', () =>
      button(dialog, c.r4a1_legacy_create_save).click(),
    );
    const input = (await request).postDataJSON();
    expect(input[target]).toBeGreaterThan(0);
    expect(input[target === 'usage_id' ? 'requirement_id' : 'usage_id']).toBeUndefined();
    expect(draft).toMatchObject({ kind, title, scenario_id: input.scenario_id, version: input.version + 1 });
    await expect(dialog).toHaveCount(0);
    await expect(member).toHaveURL(/\/guide(?:\?|$)/);
    await expect(card.getByText(title, { exact: true })).toBeVisible();
    await expect(card.getByText(terms.statuses.requirement.drafting, { exact: true }).first()).toBeVisible();
    await expect(card.getByRole('textbox', { name: c.r8_linked, exact: true })).toHaveValue(draft.entity_id);
    await expect(button(card, c.r4a1_legacy_create)).toHaveCount(0);
    return draft.entity_id;
  }
  const ruleTitle = '保证金催办所需签收凭据',
    basisTitle = '保证金归档依据';
  const ruleId = await fillGap(ruleGap, ruleTitle, 'rule', 'usage_id');
  await fillGap(basisGap, basisTitle, 'knowledge', 'requirement_id');
  await member.reload();
  await expect(ruleGap.getByText(ruleTitle, { exact: true })).toBeVisible();
  await expect(ruleGap.getByRole('textbox', { name: c.r8_linked, exact: true })).toHaveValue(ruleId);
  await expect(basisGap.getByText(basisTitle, { exact: true })).toBeVisible();
  await ruleGap.scrollIntoViewIfNeeded();
  await capture(member, 'scenario-gap-draft');
  const generalRecord = await member.request.get('/api/v2/elements/' + encodeURIComponent(ruleId), {
    headers: { 'X-Workspace-Id': memberSession.workspace.tenant_id },
  });
  expect([403, 404]).toContain(generalRecord.status());
  await member.getByRole('link', { name: c.r8_structured, exact: true }).first().click();
  const references = member.locator('section').filter({
    has: member.getByRole('heading', { name: c.r6_references, exact: true }),
  });
  for (const title of [ruleTitle, basisTitle]) {
    await expect(references.getByText(title, { exact: true })).toBeVisible();
    await expect(references.getByRole('link', { name: title, exact: true })).toHaveCount(0);
  }
  await page.reload();
  await page.getByRole('link', { name: c.r8_guide, exact: true }).click();
  await expect(gap(page, '列出需要跟进的保证金').getByText(ruleTitle, { exact: true })).toBeVisible();
  await page.getByRole('link',{name:c.r8_structured,exact:true}).first().click();
  await page.getByLabel(c.r6_pending_reason).fill('本次试跑待补充履约台账');await advance();
  await page.getByLabel(c.r6_trial_note).fill('人工核对了办理范围，缺少履约台账，还需补充。');
  await button(page,c.r6_capture_acceptance).click();await commit(page,'scenario.record_acceptance',()=>button(page,c.r6_confirm_action).click());
  await page.reload();await expect(page.getByText(/人工核对了办理范围.*还需补充/).first()).toBeVisible();await capture(page,'scenario-delivery');
 }finally{await memberContext.close();await context.close();}
});
