import { test, expect } from './runtime.mjs';
import { button, login, read, terms, unique } from './r3-support.mjs';
import { capability } from './r4b-search-support.mjs';

test('R12 原件目录在同一专题续传、读回原文和核对筛选计数', async ({ browser }) => {
  const { page, context } = await login(browser, 'modeler');
  const c = terms.materialLibrary,
    prefix = unique('原始签收单');
  const files = ['三月', '四月'].map((month) => ({
    name: prefix + month + '.txt',
    mimeType: 'text/plain',
    buffer: Buffer.from(month + '逐笔核对现场签收原件。'),
  }));
  try {
    const project = (
      await capability(page, 'element.create_draft', {
        kind: 'project',
        title: unique('材料整理'),
        summary: '按季度归集签收原件',
        payload: { project_mode: 'co_build', objective: '保留原件', scope: '本期回执' },
      })
    ).data.entity;
    const resource = '/api/materials?' + new URLSearchParams({ project_id: project.id, q: prefix });
    await page.goto('/materials?' + new URLSearchParams({ project_id: project.id, upload: '1' }));
    await expect(page.locator('[data-page-title]')).toHaveText(c.title);
    await expect(page.getByRole('link', { name: c.backProject })).toHaveAttribute(
      'href',
      '/projects/' + project.id,
    );
    const dialog = page.getByRole('dialog', { name: c.uploadTitle });
    const seen = [],
      received = [];
    await page.route('**/api/materials/upload', async (route) => {
      const req = route.request();
      const data = await new Response(req.postDataBuffer(), {
        headers: { 'content-type': req.headers()['content-type'] },
      }).formData();
      seen.push({
        token: data.get('upload_token'),
        name: data.get('file').name,
        project: data.get('project_id'),
        domain: data.get('domain'),
      });
      const response = await route.fetch();
      expect(response.status()).toBe(200);
      const result = await response.json();
      received.push({ id: result.id, already: result.already_uploaded ?? false });
      if (seen.length === 1) await route.abort('connectionreset');
      else await route.fulfill({ response });
    });
    await dialog.getByLabel(c.domain, { exact: true }).fill('采购核对');
    await dialog.locator('input[type="file"]').setInputFiles(files);
    await expect(dialog.locator('[data-material-queued]')).toHaveCount(2);
    expect(seen).toHaveLength(0);
    await dialog.locator('[data-material-submit]').click();
    await expect(dialog.getByRole('button', { name: c.retry, exact: true })).toBeVisible();
    await expect(dialog.getByRole('link', { name: c.view })).toHaveCount(1);
    await expect(dialog.getByRole('status')).toHaveText(c.saveCount + ' 1 / 2 ' + c.fileUnit);
    await button(dialog, c.retry).click();
    await expect(dialog.getByRole('link', { name: c.view })).toHaveCount(2);
    expect(seen.map((r) => r.name)).toEqual([files[0].name, files[1].name, files[0].name]);
    expect(seen[0].token).toBe(seen[2].token);
    expect(seen[0].token).not.toBe(seen[1].token);
    expect(seen.every((r) => r.project === project.id && r.domain === '采购核对')).toBe(true);
    expect(received[2]).toEqual({ id: received[0].id, already: true });
    await button(dialog, c.done).click();
    await expect(dialog).toHaveCount(0);
    await page.getByRole('searchbox', { name: c.search }).fill(prefix);
    await expect(page).toHaveURL(
      (url) =>
        url.searchParams.get('q') === prefix &&
        url.searchParams.get('project_id') === project.id &&
        !url.searchParams.has('upload'),
    );
    await page.getByRole('combobox', { name: c.source }).click();
    await page.getByText(c.sources.user + ' (2)', { exact: true }).click();
    const listed = await read(page, resource);
    expect(listed.total).toBe(2);
    expect(listed.facets.status.draft).toBe(2);
    for (const row of listed.items) {
      expect(row.payload.chunk_count).toBe(0);
      expect(row.payload.segmentation_status).toBe('unsegmented');
      await expect(page.getByRole('link', { name: row.title, exact: true })).toHaveAttribute(
        'href',
        '/materials/' + row.id,
      );
    }
    const first = listed.items.find((row) => row.id === received[0].id);
    await page.getByRole('link', { name: first.title, exact: true }).click();
    await expect(page).toHaveURL((url) => url.pathname === '/materials/' + first.id);
    const original = await read(page, '/api/materials/' + first.id + '/source');
    expect(original.text).toBe(files[0].buffer.toString());
    await page.screenshot({ path: test.info().outputPath('source-original.png'), fullPage: true });
  } finally {
    await context.close();
  }
});
