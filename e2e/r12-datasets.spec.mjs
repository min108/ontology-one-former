import { test, expect } from './runtime.mjs';
import { login, read, button, terms, unique } from './r3-support.mjs';
import { capability } from './r4b-search-support.mjs';

test('R12 台账在原专题接收多份原表、续传和接续报送批次', async ({ browser }) => {
  const { page, context } = await login(browser, 'modeler'),
    c = terms.datasetLibrary;
  try {
    const org = (await read(page, '/api/entities?kind=organization&page_size=5')).items[0].id;
    const project = (
      await capability(page, 'element.create_draft', {
        kind: 'project',
        title: unique('月度台账收集'),
        payload: { project_mode: 'co_build' },
      })
    ).data.entity;
    const name = unique('收付登记');
    const files = [
      {
        name: name + '三月.csv',
        mimeType: 'text/csv',
        buffer: Buffer.from('本月核对说明,\n编号,金额\n甲,120\n乙,380\n'),
      },
      { name: name + '四月.csv', mimeType: 'text/csv', buffer: Buffer.from('编号,金额\n丙,650\n') },
    ];
    const recorded = [];
    await page.route('**/api/datasets/upload', async (route) => {
      const req = route.request();
      const form = await new Response(req.postDataBuffer(), {
        headers: { 'content-type': req.headers()['content-type'] },
      }).formData();
      const response = await route.fetch();
      expect(response.status()).toBe(200);
      const data = await response.json();
      recorded.push({
        group: form.get('import_group_id'),
        item: form.get('import_item_id'),
        project: form.get('project_id'),
        previous: form.get('previous_id'),
        id: data.entity.id,
        reused: !!data.reused,
      });
      if (recorded.length === 1) await route.abort('failed');
      else await route.fulfill({ response });
    });
    await page.goto('/datasets?' + new URLSearchParams({ project_id: project.id, upload: '1' }));
    const dialog = page.getByRole('dialog', { name: c.intake });
    await dialog.getByRole('combobox', { name: c.defaultOrg }).selectOption(org);
    await dialog.locator('input[type=file]').setInputFiles(files);
    const first = dialog.locator('[data-dataset-queued]').first();
    await first.locator('summary').click();
    await first.getByRole('spinbutton', { name: c.headerStart }).fill('2');
    await first.getByRole('spinbutton', { name: c.headerSize }).fill('1');
    await button(dialog, c.submitAll).click();
    await expect(dialog.getByRole('link', { name: c.original })).toHaveCount(1);
    await button(dialog, c.retry).click();
    await expect(dialog.getByRole('link', { name: c.original })).toHaveCount(2);
    expect(recorded[2]).toEqual({ ...recorded[0], reused: true });
    expect(recorded[0].group).toBe(recorded[1].group);
    expect(recorded[0].item).not.toBe(recorded[1].item);
    expect(recorded.every((row) => row.project === project.id)).toBe(true);
    await button(dialog, c.finish).click();
    await expect(dialog).toHaveCount(0);
    await page.getByRole('searchbox', { name: c.search }).fill(name);
    await page.getByRole('combobox', { name: c.filterOrg }).selectOption(org);
    await expect(page).toHaveURL(
      (url) => url.searchParams.get('org') === org && url.searchParams.get('q') === name,
    );
    const base = '/api/datasets/' + recorded[0].id;
    const library = await read(
      page,
      '/api/datasets?' + new URLSearchParams({ project_id: project.id, q: name, org_id: org }),
    );
    expect(library.total).toBe(2);
    expect(library.stats.rows).toBe(3);
    const source = await page.request.get(base + '/source');
    expect(await source.body()).toEqual(files[0].buffer);
    const rows = await read(page, base + '/rows');
    expect(rows.items.map((row) => [row.source_row, String(row.values['金额'])])).toEqual([
      [3, '120'],
      [4, '380'],
    ]);
    await page.getByRole('link', { name: name + '三月', exact: true }).click();
    await button(page, '后续批次').click();
    const next = page.getByRole('dialog', { name: c.nextBatch });
    await expect(next.getByRole('combobox', { name: c.defaultOrg })).toBeDisabled();
    await next
      .locator('input[type=file]')
      .setInputFiles({
        name: name + '五月.csv',
        mimeType: 'text/csv',
        buffer: Buffer.from('编号,金额\n丁,900\n'),
      });
    await button(next, c.intake).click();
    await expect(next.getByRole('link', { name: c.original })).toHaveCount(1);
    await button(next, c.finish).click();
    const nextId = recorded[3].id;
    await expect(page).toHaveURL((url) => url.pathname === '/datasets/' + nextId);
    expect(recorded[3].previous).toBe(recorded[0].id);
    const receipt = await read(page, '/api/datasets/' + nextId + '/versions');
    expect(receipt.batches.map((row) => row.id)).toContain(recorded[0].id);
    const latest = await read(page, '/api/datasets/' + nextId);
    expect(latest.entity.payload.batch_number).toBe(2);
    await page.screenshot({ path: test.info().outputPath('ledger-second-batch.png'), fullPage: true });
  } finally {
    await context.close();
  }
});
