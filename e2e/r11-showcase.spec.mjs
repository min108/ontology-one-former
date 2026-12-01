import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { test, expect } from './runtime.mjs';
import { evidence } from './fixture.mjs';
import { login, loginCredentials, createUser, initialPassword, unique, terms, button, c } from './r3-support.mjs';

test('R11 seven chapters use the signed world, report and source-level statistics', async ({ browser }) => {
  const { context, page } = await login(browser, 'superadmin');
  const capture = async name => page.screenshot({ path: resolve(evidence, 'r11-'+name+'.png'), animations:'disabled' });
  async function manage(action, control = page) {
    await button(control,action).click();
    const req=control.waitForResponse(r=>r.url().includes('demo.manage_pack')&&r.request().method()==='POST',{timeout:420000});
    await button(control.getByRole('dialog'),c.r5_demo_confirm).click();
    const res=await req;
    expect(res.ok(),await res.text()).toBe(true);
    await expect(control.getByRole('dialog')).toHaveCount(0);
  }
  try {
    await page.goto('/admin/demo');
    await manage(c.r11_world_load);
    await manage(c.r11_world_connect);
    await page.goto('/showcase');
    await button(page,c.r11_enter).click();
    await expect(page.getByRole('heading',{name:c.r11_heading_1})).toBeVisible();
    const value=(label)=>page.locator('dl div').filter({has:page.getByText(label,{exact:true})}).locator('dd');
    await expect(value(c.r11_org_count)).toHaveText('6');
    await expect(value(c.r11_scene_count)).toHaveText('7');
    await capture('overview');
    await page.keyboard.press('ArrowRight');
    await expect(value(c.r11_case_steps)).toHaveText('5');
    await capture('scenario');
    await button(page,c.r11_heading_3).click();
    await expect(value(c.r11_check)).toHaveText('2');
    await expect(value(c.r11_verify)).toHaveText('6');
    await capture('approval');
    await button(page,c.r11_heading_4).click();
    await expect(value(c.r11_overdue)).toHaveText('8');
    await expect(value(c.r11_verify)).toHaveText('3');
    await button(page,c.r11_heading_5).click();
    await expect(value(c.r11_concentration)).toHaveText('3');
    await expect(value(c.r11_financing)).toHaveText('6');
    await capture('group');
    await button(page,c.r11_scope_view).click();
    await expect(value(c.r11_financing)).toHaveText(c.r11_withheld);
    await capture('barrier');
    await button(page,c.r11_scope_group).click();
    await expect(value(c.r11_financing)).toHaveText('6');
    await button(page,c.r11_heading_6).click();
    await expect(page.getByRole('heading',{name:c.r11_govern})).toBeVisible();
    await capture('governance');
    await button(page,c.r11_heading_7).click();
    await expect(value(c.r11_reuse)).not.toHaveText('0');
    const published = JSON.parse(readFileSync(new URL('../demo/packs/group-demo/effect/latest-live.json', import.meta.url), 'utf8'));
    async function verifyComparison(surface) {
      const comparison = surface.getByRole('region',{name:c.r12_effect_title});
      await expect(comparison.getByText(`${published.finished_at.slice(0,10)} · ${published.model} · ${c.r12_effect_pack} ${published.pack}`,{exact:true})).toBeVisible();
      await expect(comparison.getByText(c.r12_effect_notice,{exact:true})).toBeVisible();
      await expect(comparison.getByText(`${c.r12_effect_manual} · ${published.A.median_steps} ${c.r12_effect_steps} · ${published.A.estimated_median_minutes} ${c.r12_effect_minutes}`,{exact:true})).toBeVisible();
      if (published.review) {
        const label = published.review.role === 'independent' ? terms.effectReview.independent : terms.effectReview.implementation;
        await expect(comparison.getByText(label,{exact:true})).toBeVisible();
      }
      for (const [label, key] of [[c.r12_effect_accuracy,'correct_pct'],[c.r12_effect_numbers,'numeric_pct'],[c.r12_effect_basis,'basis_pct'],[c.r12_effect_uncertain,'unverified_pct'],[c.r12_effect_invented,'fabrication_pct']]) {
        const row = comparison.getByRole('row').filter({has:surface.getByText(label,{exact:true})});
        const format = n => n === null ? c.r12_effect_pending : n.toFixed(1)+'%';
        await expect(row.getByRole('cell')).toHaveText([label,format(published.B[key]),format(published.C[key])]);
      }
      for (const [label, values] of [
        [c.r12_effect_completed, [published.B, published.C].map(v => v.answered + ' / ' + v.questions)],
        [c.r12_effect_elapsed, [published.B, published.C].map(v => String(v.median_seconds ?? '—'))],
        [terms.effectReview.actions, [published.B, published.C].map(v => String(v.median_user_actions ?? '—'))],
      ]) {
        const row = comparison.getByRole('row').filter({has:surface.getByText(label,{exact:true})});
        await expect(row.getByRole('cell')).toHaveText([label,...values]);
      }
    }
    await verifyComparison(page);
    await capture('effect-comparison');
    await button(page,c.r11_heading_4).click();
    await button(page,c.r11_report_link).click();
    await expect(page.getByText('【演示】保证金核查报告',{exact:true}).first()).toBeVisible();
    const formal = await login(browser, 'superadmin');
    try {
      await formal.page.goto('/govern/value');
      await expect(formal.page.getByRole('heading',{name:c.r11_heading_7})).toBeVisible();
      await verifyComparison(formal.page);
      const name = unique('r12.value');
      await createUser(formal.page, name, { role: 'analyst', org: 'hq' });
      const ordinary = await browser.newContext({ baseURL: process.env.E2E_BASE_URL, viewport: { width:1366, height:768 } });
      try {
        const reader = await ordinary.newPage();
        await loginCredentials(reader, name, initialPassword);
        await reader.goto('/apply');
        await reader.getByRole('link',{name:terms.valueLedger.title,exact:true}).click();
        await expect(reader).toHaveURL(/\/apply\/value$/);
        await verifyComparison(reader);
        await expect(reader.getByRole('region',{name:terms.valueLedger.period}).getByRole('cell',{name:'0',exact:true})).toHaveCount(4);
        await reader.screenshot({path:resolve(evidence,'r12-value-ledger.png'), animations:'disabled'});
        await reader.goto('/govern/value?period=recent#me');
        await expect(reader).toHaveURL(/\/apply\/value\?period=recent#me$/);
        await verifyComparison(reader);
      } finally { await ordinary.close(); }
      await formal.page.goto('/admin/demo');
      await manage(c.r11_world_clear, formal.page);
      await expect(button(formal.page, c.r11_world_restore)).toBeVisible();
    } finally { await formal.context.close(); }
  } finally { await context.close(); }
});
