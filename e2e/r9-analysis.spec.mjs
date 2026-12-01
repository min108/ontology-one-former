import {resolve} from 'node:path';
import {test,expect} from './runtime.mjs';
import {evidence} from './fixture.mjs';
import {login,button,c} from './r3-support.mjs';
const shot=(page,name)=>page.screenshot({path:resolve(evidence,'r9-'+name+'.png'),animations:'disabled'});
test('R12 analyst derives a signed settlement column and reopens a two-period comparison',async({browser})=>{
 test.setTimeout(100000);
 const {page,context}=await login(browser,'modeler');
 async function select(label,option){
   const field=page.getByRole('combobox',{name:label,exact:true});
   await field.click();
   await field.fill(option);
   await expect(field).toHaveAttribute('aria-expanded','true');
   await field.press('Enter');
 }
 try{
   await page.goto('/apply/analysis');
   await page.getByLabel(c.r9_input_file).setInputFiles({name:'两期收款原表.csv',mimeType:'text/csv',
     buffer:Buffer.from('单位,期间,到账额（元）\n甲单位,上期,80\n甲单位,本期,120\n乙单位,本期,50\n')});
   await expect(page.getByRole('cell',{name:'120',exact:true})).toBeVisible();
   await select(c.r9_op,c.r12_derive);
   await page.getByLabel(c.r12_result_column,{exact:true}).fill('到账两倍');
   await select(c.r12_insert_field,'到账额（元）');
   const expr=page.getByLabel(c.r12_formula,{exact:true});
   await expr.fill((await expr.inputValue())+' * 2');
   await button(page,c.r9_run).click();
   await expect(page.getByRole('cell',{name:'240',exact:true})).toBeVisible();
   await select(c.r9_op,c.r12_compare_periods);
   await select(c.r9_column,'到账两倍');
   await select(c.r9_group,'单位');
   await page.keyboard.press('Escape');
   await select(c.r12_period_field,'期间');
   await page.getByLabel(c.r12_base_period,{exact:true}).fill('上期');
   await page.getByLabel(c.r12_current_period,{exact:true}).fill('本期');
   await button(page,c.r9_run).click();
   const row=page.getByRole('row').filter({has:page.getByRole('cell',{name:'甲单位',exact:true})});
   await expect(row.getByRole('cell')).toHaveText(['甲单位','160','240','80','50']);
   const incomplete=page.getByRole('row').filter({has:page.getByRole('cell',{name:'乙单位',exact:true})});
   await expect(incomplete.getByRole('cell',{name:'100',exact:true})).toBeVisible();
   await page.reload();
   await expect(row.getByRole('cell')).toHaveText(['甲单位','160','240','80','50']);
   await expect(page.getByText(/两期收款原表\.csv/).last()).toBeVisible();
   await shot(page,'two-period-source');
 }finally{await context.close()}
});
test('R9 private workbook becomes an independently readable office report and a signed feedback item',async({browser})=>{
 test.setTimeout(150000);const {page,context}=await login(browser,'modeler');
 try{
 await page.goto('/apply/analysis');await expect(page.getByRole('heading',{name:c.r9_analysis,exact:true})).toBeVisible();
 await page.getByLabel(c.r9_input_file).setInputFiles({name:'退款到账明细.csv',mimeType:'text/csv',
 buffer:Buffer.from('编号,单位,到账金额\n0001,甲单位,132.50\n0002,乙单位,215.00\n0003,甲单位,102.50\n')});
 await expect(page.getByRole('cell',{name:'0001'})).toBeVisible();await shot(page,'source');
 await page.getByRole('combobox',{name:c.r9_group}).click();await page.getByText('单位',{exact:true}).last().click();await page.keyboard.press('Escape');
 await page.getByRole('combobox',{name:c.r9_method}).click();await page.getByText(c.r9_sum,{exact:true}).last().click();
 await page.getByRole('combobox',{name:c.r9_measure}).click();await page.getByText('到账金额',{exact:true}).last().click();
 await button(page,c.r9_run).click();await expect(page.getByRole('cell',{name:'235',exact:true})).toBeVisible();await shot(page,'computed');
 const sourceConversation=new URL(page.url()).searchParams.get('conversation');
 expect(sourceConversation).toBeTruthy();
 await page.getByLabel(c.r9_title,{exact:true}).fill('退款到账汇总');
 await page.getByRole('combobox',{name:c.r9_template}).click();await page.getByText(c.r9_ledger_export,{exact:true}).last().click();
 await button(page,c.r9_make).click();await expect(page.getByRole('heading',{name:'退款到账汇总',exact:true})).toBeVisible();
 const reportAddress=page.url();
 const downloaded=page.waitForEvent('download');await button(page,c.r9_download_xlsx).click();expect((await downloaded).suggestedFilename()).toMatch(/\.xlsx$/);
 await button(page,c.r9_preview_html).click();const frame=page.frameLocator('iframe[title="'+c.r9_preview_html+'"]');
 await expect(frame.getByRole('heading',{name:'退款到账汇总',exact:true})).toBeVisible();await shot(page,'report');
 await page.locator('summary').filter({hasText:c.r9_feedback}).click();await page.getByLabel(c.r9_submit_title,{exact:true}).fill('需要确认退款回单保管期');
 await page.getByLabel(c.r9_comment).fill('经办人需要核对原件的保存期限。');await button(page,c.r9_feedback_action).click();
 await page.getByRole('link',{name:c.r9_feedback_result,exact:true}).click();await expect(page.getByRole('heading',{name:'需要确认退款回单保管期'})).toBeVisible();await shot(page,'feedback');
 await page.goto('/apply/events');await expect(page.getByRole('link',{name:'退款到账汇总',exact:true})).toBeVisible();
 await page.goto(reportAddress);
 await button(page,c.r9_finalize).click();
 await button(page,c.r9_commit).click();
 await expect(page.getByText(c.r9_final+' · '+c.r9_private,{exact:true})).toBeVisible();
 await page.goto('/apply/assistant?conversation='+encodeURIComponent(sourceConversation));
 await button(page,c.r7_archive).click();
 await page.locator('summary').filter({hasText:c.r7_manage}).click();
 await button(page,c.r7_erase).click();
 const erased=page.waitForResponse(r=>r.url().endsWith('/'+sourceConversation+'/erase') && r.request().method()==='POST');
 await page.locator('.ant-popconfirm').getByRole('button',{name:c.r7_erase,exact:true}).click();
 expect((await erased).status()).toBe(200);
 await page.goto(reportAddress);
 await expect(page.getByText(c.r12_frozen_after_erasure,{exact:true})).toBeVisible();
 await button(page,c.r9_preview_html).click();
 await expect(page.frameLocator('iframe').getByRole('heading',{name:'退款到账汇总',exact:true})).toBeVisible();
 await shot(page,'retained-private-final');
 }finally{await context.close()}
});
test('R9 governed demo assistant obtains eight violations and three uncertain deposits then exports the calculation',async({browser})=>{
 test.setTimeout(200000);const {page,context}=await login(browser,'superadmin');
 try{
 await page.goto('/admin/demo');const tenant=page.getByRole('row').filter({hasText:'中信建设'});
 await expect(tenant).toBeVisible();
 const ready = tenant.getByText(c.r5_demo_ready, {exact:true});
 if (!(await ready.isVisible())) {
   await button(tenant,c.r5_demo_load).click();
   const loaded = page.waitForResponse(r => r.url().includes('demo.manage_pack') && r.request().method() === 'POST');
   await button(page.getByRole('dialog'),c.r5_demo_confirm).click();
   const response = await loaded;
   expect(response.ok(),await response.text()).toBe(true);
 }
 await expect(ready).toBeVisible({timeout:100000});
 await button(tenant,c.r5_demo_enter).click();
 await expect(page).toHaveURL(url => url.pathname === '/ontology/objects');await page.goto('/apply/assistant');
 await page.getByLabel(c.r7_question,{exact:true}).fill('请核对已到期的履约保证金，有多少逾期未退，多少待核实？');
 const tool=page.getByRole('combobox',{name:c.r7_operation,exact:true});await tool.click();await tool.fill('核对台账中的业务规则');
 await page.locator('.ant-select-item-option').filter({hasText:'核对台账中的业务规则'}).first().click();
 await page.getByLabel(c.r7_element_id,{exact:true}).fill('DEMO14-CON-rule-refund');
 await button(page,c.r7_send).click();const answer=page.getByRole('article',{name:c.r9_answer,exact:true});await expect(answer.getByText(/不符 8 条.*待核实 3 条/)).toBeVisible({timeout:45000});
 await answer.getByRole('heading',{name:c.r9_conclusion}).evaluate(el=>el.scrollIntoView({block:'start'}));await shot(page,'answer');
 const original=answer.getByRole('list',{name:c.r5_source_row}).getByRole('link').first();
 await original.click();
 await expect(page).toHaveURL(url=>url.pathname.startsWith('/ontology/objects/')&&url.searchParams.has('ledger_row'));
 const signedRow=page.getByRole('region',{name:c.r5_source_row});
 await expect(signedRow.getByText('CON-G001',{exact:true})).toBeVisible();
 await page.reload();await expect(signedRow.getByText('CON-G001',{exact:true})).toBeVisible();
 await shot(page,'linked-original');await page.goBack();
 await answer.getByRole('link',{name:c.r9_open_table,exact:true}).click();
 await expect(page.getByRole('cell',{name:'CON-G001',exact:true})).toBeVisible();
 await page.getByLabel(c.r9_title,{exact:true}).fill('履约保证金到期核查');await button(page,c.r9_make).click();
 await expect(page.getByRole('heading',{name:'履约保证金到期核查',exact:true})).toBeVisible();
 await button(page,c.r9_preview_html).click();const frame=page.frameLocator('iframe[title="'+c.r9_preview_html+'"]');
 await expect(frame.getByText(/不符 8 条/).first()).toBeVisible();await frame.getByRole('heading',{name:'核对结论分布'}).evaluate(el=>el.scrollIntoView({block:'start'}));await page.locator('iframe').evaluate(el=>el.scrollIntoView({block:'center'}));
 await shot(page,'rule-report');
 await page.goto('/ontology/elements/DEMO14-CON-rule-refund?as_of=2026-11-01');
 await expect(page.getByText(c.r12_applied_edition, {exact:false}).first()).toContainText('DEMO14-CON-rule-refund');
 await expect(page.getByText(c.r5_business_date + ' · 2026-11-01',{exact:true})).toBeVisible();
 await page.reload();await expect(page.getByText(c.r12_applied_edition,{exact:false}).first()).toContainText(c.r2_report_version);
 await shot(page,'effective-edition');
 }finally{await context.close()}
});
