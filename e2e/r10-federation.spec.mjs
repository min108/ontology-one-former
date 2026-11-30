import {resolve} from 'node:path';
import {test,expect} from './runtime.mjs';
import {evidence} from './fixture.mjs';
import {loginCredentials,terms} from './r3-support.mjs';
const f=terms.federation;
const shot=(p,name)=>p.screenshot({path:resolve(evidence,'r10-'+name+'.png'),animations:'disabled'});
async function sign(browser,user){
 const context=await browser.newContext({viewport:{width:1366,height:768},baseURL:process.env.E2E_BASE_URL});
 const page=await context.newPage();await loginCredentials(page,'r10.'+user,'SyntheticFixture9!');return {page,context};
}
async function confirm(page,action){await page.getByRole('button',{name:action,exact:true}).click();await page.locator('.ant-popconfirm').getByRole('button',{name:action,exact:true}).click();}
test('R10 两家机构独立办理共享、读图与撤回',async({browser})=>{
 const owner=await sign(browser,'owner'),officer=await sign(browser,'officer');const a=owner.page,b=officer.page;
 try{
 await a.goto('/govern/federation');await a.getByRole('textbox',{name:f.reason,exact:true}).fill('按档案制度开放清册定义供集团核对');
 await a.getByRole('checkbox',{name:/工程档案核验中心/}).check();await a.getByRole('button',{name:f.register,exact:true}).click();
 await expect(a.getByRole('heading',{name:f.stage+' · '+f.checking})).toBeVisible();await shot(a,'register');
 await confirm(a,f.submit);await expect(a.getByRole('heading',{name:f.stage+' · '+f.reviewing})).toBeVisible();
 await b.goto('/govern/reviews');const inbox=b.getByRole('heading',{name:f.review,exact:true}).locator('..');await inbox.getByRole('link',{name:/FED-/}).click();
 await b.getByRole('textbox',{name:f.reason,exact:true}).fill('独立核对清册来源、归属和发布版本');await confirm(b,f.publish);await expect(b.getByRole('heading',{name:f.stage+' · '+f.published})).toBeVisible();await shot(b,'review');
 await b.goto('/group');await b.getByRole('combobox',{name:f.scope,exact:true}).click();await b.getByText(f.all,{exact:true}).last().click();
 await expect(b.getByRole('button',{name:'工程移交清册份数',exact:true})).toBeVisible();await shot(b,'directory');
 await b.getByText(f.graph,{exact:true}).first().click();await expect(b.locator('canvas').first()).toBeVisible();await shot(b,'graph');
 await a.reload();await a.getByRole('textbox',{name:f.reason,exact:true}).fill('清册定义待修订，暂停共享');
 await a.getByRole('combobox',{name:f.selectPart}).click();await a.locator('.ant-select-item-option').filter({hasText:'工程档案核验中心'}).click();await confirm(a,f.withdraw);
 await b.goto('/govern/reviews');await b.getByRole('heading',{name:f.review,exact:true}).locator('..').getByRole('link',{name:/FED-/}).click();
 await b.getByRole('textbox',{name:f.reason,exact:true}).fill('独立核对暂停共享的原因');await confirm(b,f.confirmWithdrawal);await expect(b.getByRole('heading',{name:f.stage+' · '+f.withdrawn})).toBeVisible();
 await b.goto('/group');await b.getByRole('combobox',{name:f.scope,exact:true}).click();await b.getByText(f.all,{exact:true}).last().click();await expect(b.getByText(/清册定义待修订，暂停共享/)).toBeVisible();await expect(b.getByRole('button',{name:'工程移交清册份数'})).toHaveCount(0);await shot(b,'withdraw');
 }finally{await owner.context.close();await officer.context.close();}
});
