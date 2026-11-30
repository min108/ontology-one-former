import { test, expect } from './runtime.mjs';
import { c, login, read, unique } from './r3-support.mjs';

test('R12 专项冻结交付可从旧书签下载三种文件，业务汇报显示本机构成果', async ({ browser }) => {
  const owner = await login(browser, 'modeler');
  const reviewer = await login(browser, 'reviewer');
  const page = owner.page;
  async function write(person, method, url, options) {
    const session = await read(person, '/api/auth/session');
    const response = await person.request.fetch(url, {
      method, ...options, headers: {'X-CSRF-Token':session.csrf_token, 'X-Workspace-Id':session.workspace.tenant_id},
    });
    expect(response.ok(), await response.text()).toBeTruthy();
    return response.json();
  }
  try {
    const {project} = await write(page,'POST','/api/special-projects',{data:{
      title:unique('到期承兑专项'),scope:'核对已归集的本期签收件',original_work_conclusion:'签收日期已按原件记录。',
    }});
    const base = '/api/special-projects/' + project.id;
    const source = await write(page,'POST','/api/materials/upload',{multipart:{
      file:{name:'签收件.txt',mimeType:'text/plain',buffer:Buffer.from('本期资料以签收原件为准。')},
    }});
    await write(page,'POST',base+'/materials',{data:{material_ids:[source.id],registration:{
      category:'working_paper',disposition:'usable',reviewed:true,classification_confirmed:true,
    }}});
    const {entity} = await write(page,'POST',base+'/matters',{data:{title:'次年到期票据'}});
    await write(reviewer.page,'PATCH',base+'/matters/'+entity.id,{data:{review_state:'excluded',review_note:'次年到期，归入下一核对期间。'}});
    const archived = await write(reviewer.page,'POST',base+'/deliveries',{data:{note:'经核对，归集清单与签收件一致。',archive:true}});
    await page.goto('/projects/'+project.id+'?panel=delivery');
    const url = base+'/deliveries/'+archived.id+'/export';
    for (const [name,format] of [['交付报告','html'],['完整清单','json'],['下载 Word','docx']]) {
      const link=page.getByRole('link',{name,exact:true});
      await expect(link).toBeVisible();
      const href=new URL(await link.getAttribute('href'),page.url());
      expect(href.pathname).toBe(url);
      expect(href.searchParams.get('format')??'html').toBe(format);
      const ready=page.waitForEvent('download');
      await link.click();
      const download=await ready;
      expect(download.suggestedFilename()).toBe('special-delivery-v1.'+format);
      expect(await download.failure()).toBeNull();
    }
    await page.goto('/briefing');
    await expect(page.getByRole('heading',{name:c.home_briefing,exact:true})).toBeVisible();
    await expect(page.getByRole('heading',{name:c.r11_reports,exact:true})).toBeVisible();
    await page.getByRole('link',{name:c.r11_tour,exact:true}).last().click();
    await expect(page).toHaveURL(/\/showcase/);
  } finally {
    await Promise.all([owner.context.close(),reviewer.context.close()]);
  }
});

test('R12 管理员下载六份模拟原件并归档恢复相同编号', async ({ browser }) => {
  const { page, context } = await login(browser, 'superadmin');
  try {
    await page.goto('/admin/demo');
    await page.getByText(c.r5_demo_micro, { exact: true }).click();
    const samples = page.locator('#demo');
    await samples.getByText(c.r12_sample_files, { exact: true }).click();
    const files = samples.locator('a[download]');
    await expect(files).toHaveCount(6);
    for (const file of await files.all()) {
      const downloading = page.waitForEvent('download');
      await file.click();
      const received = await downloading;
      expect(received.suggestedFilename()).toMatch(/\.(md|csv)$/);
      expect(await received.failure()).toBeNull();
      const stream = await received.createReadStream();
      const chunks = [];
      for await (const chunk of stream) chunks.push(chunk);
      expect(Buffer.concat(chunks).toString('utf8').trim().length).toBeGreaterThan(20);
    }
    async function change(action, open, confirm) {
      await samples.getByRole('button', { name: open, exact: true }).click();
      const response = page.waitForResponse(r=>new URL(r.url()).pathname === '/api/demo/'+action && r.request().method() === 'POST');
      await page.getByRole('dialog').getByRole('button', {name:confirm,exact:true}).click();
      const result = await response;
      expect(result.ok(), await result.text()).toBeTruthy();
      await expect(page.getByRole('dialog')).toHaveCount(0);
      return result.json();
    }
    const prepared = await change('load', c.r12_sample_load, c.r12_sample_confirm_prepare);
    expect(prepared.loaded).toBe(true);
    const ids = prepared.items.map(item=>item.id).sort();
    expect(ids.length).toBeGreaterThan(6);
    const archived = await change('clear', c.r12_sample_clear, c.r12_sample_confirm_archive);
    expect(archived.archived).toBe(true);
    const restored = await change('load', c.r12_sample_restore, c.r12_sample_confirm_prepare);
    expect(restored.restored).toBe(true);
    expect(restored.items.map(item=>item.id).sort()).toEqual(ids);
    await expect(samples.getByRole('link', {name:c.r12_sample_assets})).toBeVisible();
  } finally { await context.close(); }
});
