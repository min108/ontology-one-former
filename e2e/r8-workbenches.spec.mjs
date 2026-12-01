import {resolve} from 'node:path';
import {test,expect} from './runtime.mjs';
import {evidence} from './fixture.mjs';
import {login,button,c} from './r3-support.mjs';
const shot=(page,name)=>page.screenshot({path:resolve(evidence,'r8-'+name+'.png'),animations:'disabled'});
test('R8 guided interview produces grounded entries, skill and authority open their editable originals',async({browser})=>{
 test.setTimeout(150000);const {page,context}=await login(browser,'modeler');
 try {
 await page.goto('/build/sources');await page.getByRole('link',{name:c.r8_interview,exact:true}).last().click();
 await page.getByLabel(c.r8_topic).fill('经办人访谈：退款复核');
 await page.getByRole('radio',{name:c.r8_record}).check();
 await page.getByLabel(c.r8_narrative).fill('收到申请后先核对收款账户。\n转账前对照合同和结算单。\n退款到账后将银行回单归档。');
 await button(page,c.r8_save_original).click();await expect(page.getByText('退款到账后将银行回单归档。',{exact:true})).toBeVisible();
 await shot(page,'interview');await button(page,c.r8_form_knowledge).click();await expect(page).toHaveURL(/\/build\/changesets\/CS-/);
 await expect(page.getByRole('heading',{name:c.r2_changeset_title,exact:true})).toBeVisible();
 await expect(page.getByRole('heading',{name:c.r3_main_duplicate_check,exact:true})).toBeAttached();
 await expect(page.getByText('收到申请后先核对收款账户。',{exact:false}).first()).toBeVisible();await shot(page,'knowledge');
 await page.goto('/build/skills');await page.getByLabel(c.r8_title,{exact:true}).fill('复核采购结算单');await page.getByLabel(c.r8_purpose).fill('逐笔核对凭证');
 await button(page,c.r8_create_skill).click();await expect(page.getByRole('heading',{name:c.r8_validation})).toBeVisible();
 await expect(page.getByText(c.r8_package_version,{exact:false}).first()).toBeVisible();await shot(page,'skills');
 await page.goto('/build/authority');await page.getByLabel(c.r8_authority_text).fill('经办人提交请款申请，财务核对合同金额，负责人审批后归档。');
 await button(page,c.r8_generate_structure).click();await expect(button(page,c.r8_confirm_structure)).toBeVisible();await shot(page,'authority');
 await button(page,c.r8_confirm_structure).click();await expect(page).toHaveURL(/\/authority\/R-AUTH-/);
 } finally {await context.close()}
});
test('R8 scene guide retains a signed narrative and shows the outstanding merge checks',async({browser})=>{
 const {page,context}=await login(browser,'modeler');
 try{
 await page.goto('/build/scenarios');await page.locator('summary').filter({hasText:c.r6_scene_start}).click();await page.getByLabel(c.r6_scene_name,{exact:true}).fill('退款依据联核');
 await page.getByLabel(c.r6_proposition,{exact:true}).fill('查明每份银行回单由谁保存');
 await button(page,c.r6_scene_start).click();await expect(page).toHaveURL(/\/build\/scenarios\/SCN-/);
 await page.getByRole('link',{name:c.r8_guide,exact:true}).click();
 await page.getByLabel(c.r8_narrative).fill('我收到银行回单后，逐项核对收款账户。');await button(page,c.r8_save_original).click();
 await expect(page.getByText('我收到银行回单后，逐项核对收款账户。',{exact:true})).toBeVisible();
 await expect(page.getByRole('heading',{name:'什么事情发生时，这项办理就开始了？'})).toBeVisible();
 await page.getByLabel(c.r8_narrative).fill('收到银行回单时开始核对。');await button(page,c.r12_answer_guide_question).click();
 const next=page.getByRole('heading',{name:'看到什么结果，经办人就可以结束这项办理？'});
 await expect(next).toBeVisible();await page.reload();await expect(next).toBeVisible();
 await expect(page.getByText('收到银行回单时开始核对。',{exact:true})).toBeVisible();
 await shot(page,'scene');await page.getByRole('heading',{name:c.r8_merge}).scrollIntoViewIfNeeded();await expect(button(page,c.r8_request_merge)).toBeDisabled();await shot(page,'merge');
 }finally{await context.close()}
});
