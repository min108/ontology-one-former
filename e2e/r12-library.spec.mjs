import { resolve } from 'node:path';
import { expect, test } from './runtime.mjs';
import {
  c,
  button,
  login,
  read,
  unique,
  createUser,
  loginCredentials,
  initialPassword,
} from './r3-support.mjs';
async function invoke(page, name, body) {
  const identity = await read(page, '/api/auth/session');
  const response = await page.request.post('/api/v2/capabilities/' + name + ':invoke', {
    headers: {
      'X-CSRF-Token': identity.csrf_token,
      'X-Workspace-Id': identity.workspace.tenant_id,
    },
    data: body,
  });
  expect(response.ok(), await response.text()).toBe(true);
  const payload = await response.json();
  return payload.data ?? payload;
}
test('R12 资产分类按业务和依据浏览，定位条目并回查原表', async ({ browser }) => {
  const { context, page } = await login(browser, 'modeler');
  try {
    await page.goto('/assets?kind=rule');
    await expect(page.getByRole('heading', { name: '业务资产', exact: true })).toBeVisible();
    const tree = await read(page, '/api/asset-catalog/tree?kind=rule');
    expect(tree.nodes.length).toBeGreaterThan(0);
    const node = tree.nodes[0];
    await button(page, node.label + ' (' + node.count + ')').click();
    for (const [k, v] of Object.entries(node.path))
      await expect(page).toHaveURL((url) => url.searchParams.get(k) === v);
    await page.getByText(c.r12_asset_law, { exact: true }).click();
    await expect(page).toHaveURL(
      (url) => url.searchParams.get('view') === 'source' && !url.searchParams.has('domain'),
    );
    const match = (await read(page, '/api/asset-catalog/items?kind=rule&page_size=1')).items[0];
    await page.getByLabel(c.r12_asset_search, { exact: true }).fill(match.id);
    await page.getByLabel(c.r12_asset_search, { exact: true }).press('Enter');
    await expect(page.getByRole('link', { name: match.title, exact: true }).first()).toBeVisible();
    await page.getByRole('link', { name: match.title, exact: true }).first().click();
    await expect(page).toHaveURL((url) => url.pathname === '/ontology/elements/' + match.id);
    await page.goto('/assets?kind=data');
    await page.locator('summary').filter({ hasText: c.r12_asset_summary }).click();
    await expect(page.getByRole('link', { name: c.r12_asset_original })).toHaveAttribute('href', '/datasets');
    await page.screenshot({
      path: resolve(process.env.E2E_EVIDENCE_DIR, 'r12-library.png'),
      animations: 'disabled',
    });
  } finally {
    await context.close();
  }
});
test('R12 知识全文、收录版本与章节，独立于后续改写', async ({ browser }) => {
  const { context, page } = await login(browser, 'modeler');
  try {
    const title = unique('现场验收手册'),
      original = '盘点人员按清点表签收原件。';
    const created = await invoke(page, 'element.create_draft', {
      kind: 'knowledge',
      title,
      summary: '按实际签收单复核。',
      payload: {
        content: original,
        article_sections: [{ title: '原件交接', content: original }],
      },
    });
    const id = created.entity.id;
    const shelf = await invoke(page, 'collection.create', {
      title: unique('交接专题'),
      intro: '按收录版本复核。',
      scope: 'topic',
    });
    await page.goto('/assets/' + id);
    await page.locator('summary').filter({ hasText: c.r12_asset_membership }).click();
    await button(page, c.r12_asset_membership).click();
    const modal = page.getByRole('dialog');
    await modal.getByRole('combobox', { name: c.r12_asset_pick_collection }).click();
    const shelfTitle = (
      await read(page, '/api/v2/knowledge/collections/' + shelf.collection_id + '?state=all')
    ).collection.title;
    await modal.getByRole('combobox', { name: c.r12_asset_pick_collection }).fill(shelfTitle);
    await page.getByText(shelfTitle, { exact: true }).last().click();
    await modal.getByLabel(c.r4bl_reason, { exact: true }).fill('以本次归档的交接要求为准。');
    const added = page.waitForResponse(
      (r) => r.request().method() === 'POST' && r.url().includes('collection.manage_member:invoke'),
    );
    await button(modal, c.r4bl_member_add).click();
    expect((await added).ok()).toBe(true);
    await page.goto('/ontology/collections/' + shelf.collection_id + '?state=all&article=' + id);
    await expect(
      page.getByRole('navigation', { name: c.r12_asset_chapters }).getByRole('link', { name: '原件交接' }),
    ).toHaveAttribute('href', '#chapter-1');
    await page.getByRole('link', { name: c.r4bl_view_source_record, exact: true }).click();
    await expect(page).toHaveURL(
      (url) =>
        url.searchParams.get('version') === '1' && url.searchParams.get('collection') === shelf.collection_id,
    );
    await expect(page.getByText(original, { exact: true })).toBeVisible();
    await expect(page.getByRole('button', { name: c.r12_asset_edit, exact: true })).toHaveCount(0);
    await page.goto('/assets?kind=knowledge&knowledge_view=all&q=' + encodeURIComponent(id));
    await expect(page.getByRole('link', { name: title, exact: true })).toBeVisible();
    await page.goto('/assets/' + id);
    await button(page, c.r12_asset_edit).click();
    const edit = page.getByRole('dialog');
    await edit
      .getByLabel(c.r12_asset_chapter_body + ' 1', { exact: true })
      .fill('改版后由两名经办人分别签收。');
    await button(edit, c.r12_asset_section_add).click();
    await edit.getByLabel(c.r12_asset_chapter_name + ' 2', { exact: true }).fill('现场签字');
    await edit
      .getByLabel(c.r12_asset_chapter_body + ' 2', { exact: true })
      .fill('参与交接的双方须到场签字。');
    await button(edit, c.r12_asset_section_add).click();
    await edit.getByLabel(c.r12_asset_chapter_name + ' 3', { exact: true }).fill('暂存说明');
    await button(edit, c.r12_asset_section_remove).last().click();
    await expect(edit.getByLabel(c.r12_asset_chapter_name + ' 3', { exact: true })).toHaveCount(0);
    await edit.getByLabel(c.r12_asset_reason, { exact: true }).fill('调整现行交接分工。');
    const modified = page.waitForResponse(
      (r) => r.request().method() === 'PATCH' && r.url().endsWith('/entities/' + id),
    );
    await button(edit, c.r12_asset_save).click();
    expect((await modified).ok()).toBe(true);
    expect((await read(page, '/api/entities/' + id)).payload.article_sections.map((ch) => ch.title)).toEqual([
      '原件交接',
      '现场签字',
    ]);
    await page.goto('/ontology/elements/' + id + '?version=1&collection=' + shelf.collection_id);
    await expect(page.getByText(original, { exact: true })).toBeVisible();
    await expect(page.getByText('改版后由两名经办人分别签收。', { exact: true })).toHaveCount(0);
    await page.screenshot({
      path: resolve(process.env.E2E_EVIDENCE_DIR, 'r12-pinned-article.png'),
      animations: 'disabled',
    });
  } finally {
    await context.close();
  }
});

test('R12 业务档案保存后关联、检索原件并由审核人审定', async ({ browser }) => {
  test.setTimeout(105_000);
  const maker = await login(browser, 'admin'),
    page = maker.page;
  try {
    const rule = await invoke(page, 'element.create_draft', {
      kind: 'rule',
      title: '移交签收复核规则',
      payload: { content: '每次移交必须签收登记。' },
    });
    const record = await invoke(page, 'element.create_draft', {
      kind: 'data',
      title: '卷宗移交签收数量',
      payload: {
        definition: '按卷宗实际签收数量登记。',
        grain: '每次移交',
        unit: '份',
      },
    });
    const id = record.entity.id,
      target = rule.entity.id;
    await page.goto('/assets/' + id);
    await button(page, c.r12_asset_edit).click();
    const form = page.getByRole('dialog');
    await form.getByLabel(c.r12_asset_description, { exact: true }).fill('以本次移交清册和签收记录为准。');
    await form.getByLabel(c.r12_asset_reason, { exact: true }).fill('补录清册与签收记录的核对要求。');
    const saved = page.waitForResponse(
      (r) => r.url().endsWith('/entities/' + id) && r.request().method() === 'PATCH',
    );
    await button(form, c.r12_asset_place).click();
    expect((await saved).ok()).toBe(true);
    const placement = page.getByRole('dialog', {
      name: '资产关联定位与人工审定',
    });
    await expect(placement).toBeVisible();
    await expect(placement.getByText('AI 关联定位', { exact: true }).last()).toBeVisible();
    await placement.getByLabel('关联定位关注点').fill(target);
    await button(placement, '生成 AI 关联建议').click();
    await expect(
      placement.locator('.placement-review-item').filter({ hasText: rule.entity.title }).first(),
    ).toBeVisible({ timeout: 45_000 });
    const histories = await read(page, '/api/placement/' + id + '/history');
    const instructed = histories.items.find((h) => h.result.mode === 'online').result;
    expect(instructed.mode).toBe('online');
    expect(
      instructed.suggestions.some(
        (s) => s.target_id === target && rule.entity.payload.content.includes(s.evidence),
      ),
    ).toBe(true);
    await placement.getByText('本地关联检索', { exact: true }).click();
    await placement.getByLabel('关联定位关注点').fill(target);
    const suggestion = page.waitForResponse(
      (r) => r.url().endsWith('/suggest') && r.request().method() === 'POST',
    );
    await button(placement, '检索关联候选').click();
    const proposed = await suggestion;
    expect(proposed.ok(), await proposed.text()).toBe(true);
    const proposal = await proposed.json();
    expect(proposal.candidates.some((r) => r.id === target)).toBe(true);
    await placement.getByLabel('补充检索关联对象').fill(target);
    const found = page.waitForResponse((r) => r.url().includes('/candidates?'));
    await placement.getByLabel('补充检索关联对象').press('Enter');
    expect((await found).ok()).toBe(true);
    const review = placement.locator('.placement-review-item').filter({ hasText: rule.entity.title }).first();
    await review.getByRole('checkbox').check();
    await placement.getByLabel('关联审定意见', { exact: true }).fill('逐项核对签收范围，数据项依据该规则。');
    const confirmed = page.waitForResponse(
      (r) => r.url().endsWith('/confirm') && r.request().method() === 'POST',
    );
    await placement.getByRole('button', { name: /审定并建立/ }).click();
    const response = await confirmed;
    expect(response.ok(), await response.text()).toBe(true);
    expect((await response.json()).created).toBe(1);
    await button(page, c.r12_asset_relations).click();
    await expect(page.getByRole('link', { name: rule.entity.title, exact: true })).toBeVisible();
    await page.getByText(c.r4bl_confirmed, { exact: true }).first().click();
    await expect(page).toHaveURL((u) => u.searchParams.get('relation_filter') === 'confirmed');
    await expect(
      page.getByRole('link', { name: c.r12_asset_graph_object, exact: true }).first(),
    ).toHaveAttribute('href', new RegExp(encodeURIComponent(target)));
    await button(page, c.r12_asset_location).click();
    await page
      .getByText(/已审定 · 查看记录/)
      .first()
      .click();
    await expect(
      page.getByRole('dialog').getByText(rule.entity.title, { exact: true }).first(),
    ).toBeVisible();
  } finally {
    await maker.context.close();
  }
});

test('R12 机构经办员保存资产与专栏共享范围，刷新后读取', async ({ browser }) => {
  const admin = await login(browser, 'superadmin');
  const member = await browser.newContext({
    viewport: { width: 1366, height: 768 },
    baseURL: process.env.E2E_BASE_URL,
  });
  try {
    const account = unique('r12.shelf'),
      p = await member.newPage();
    await createUser(admin.page, account, {
      name: '档案共享经办人',
      role: 'modeler',
      org: 'dept-01',
    });
    await loginCredentials(p, account, initialPassword);
    const asset = await invoke(p, 'element.create_draft', {
      kind: 'data',
      title: '移交批次',
      payload: { definition: '按档案处签发的每次移交登记。' },
    });
    const shelf = await invoke(p, 'collection.create', {
      title: unique('档案共享专栏'),
      intro: '用于部门核对共享资料。',
      scope: 'topic',
    });
    for (const [path, id, collection] of [
      ['/assets/', asset.entity.id, false],
      ['/ontology/collections/', shelf.collection_id, true],
    ]) {
      await p.goto(path + id);
      if (collection) await p.locator('summary').filter({ hasText: c.r4bl_sharing }).click();
      const select = p.getByLabel('设置成果可见范围', { exact: true });
      await expect(select).toHaveValue('institution');
      await select.selectOption('headquarters');
      const written = p.waitForResponse(
        (r) => r.url().endsWith('/' + id + '/visibility') && r.request().method() === 'POST',
      );
      await button(p, '保存范围').click();
      const response = await written;
      expect(response.ok(), await response.text()).toBe(true);
      expect((await read(p, '/api/federation/entities/dept-01/' + id)).entity.visibility).toBe(
        'headquarters',
      );
      await p.reload();
      if (collection) await p.locator('summary').filter({ hasText: c.r4bl_sharing }).click();
      await expect(select).toHaveValue('headquarters');
    }
  } finally {
    await member.close();
    await admin.context.close();
  }
});

test('R12 数据档案从映射进入原表第二页并核对同一完整原行', async ({ browser }) => {
  const maker = await login(browser, 'admin'),
    checker = await login(browser, 'reviewer'),
    p = maker.page;
  async function write(page, method, path, data) {
    const session = await read(page, '/api/auth/session');
    const r = await page.request.fetch('/api' + path, {
      method,
      headers: {
        'X-CSRF-Token': session.csrf_token,
        'X-Workspace-Id': session.workspace.tenant_id,
      },
      ...data,
    });
    expect(r.ok(), await r.text()).toBe(true);
    return r.json();
  }
  try {
    const rows = (await read(p, '/api/entities?kind=data&status=published&page_size=50')).items;
    expect(rows.length).toBeGreaterThan(0);
    const standard = rows[0];
    const name = unique('原件签收登记');
    const records = [
      '签收事项,保管人',
      ...Array.from({ length: 18 }, (_, i) => '交接事项' + (i + 1) + ',经办' + (i + 1)),
    ].join('\r\n');
    const receipt = await write(p, 'POST', '/datasets/upload', {
      multipart: {
        file: {
          name: '签收记录.csv',
          mimeType: 'text/csv',
          buffer: Buffer.from('\ufeff' + records),
        },
        org_id: (await read(p, '/api/entities?kind=organization&page_size=1')).items[0].id,
        title: name,
        header_start: '1',
        header_rows: '1',
        import_group_id: unique('r12'),
        import_item_id: unique('intake'),
      },
    });
    const ds = receipt.entity.id,
      detail = await read(p, '/api/datasets/' + ds);
    await write(
      p,
      'PUT',
      '/datasets/' + ds + '/sheets/' + encodeURIComponent(detail.sheets[0].name) + '/grain',
      { data: { grain: '每行对应一次原件移交', confirmed: true } },
    );
    await write(p, 'PUT', '/datasets/' + ds + '/mappings', {
      data: {
        mappings: [
          {
            column_name: detail.mappings[0].column_name,
            standard_id: standard.id,
            transform: 'identity',
            status: 'confirmed',
            payload: { reason: '逐行核对原件签收编号和登记口径。' },
          },
        ],
        reason: '经办人核实原件签收的字段方案。',
      },
    });
    await write(checker.page, 'POST', '/datasets/' + ds + '/publish', {
      data: { acknowledge_unconfirmed: true },
    });
    const mapped = await read(p, '/api/data-instances/' + standard.id);
    expect(
      mapped.filters.datasets.map((d) => d.id),
      JSON.stringify({
        available: mapped.available,
        sources: mapped.sources.length,
        filters: mapped.filters.datasets,
        version: mapped.standard.version,
      }),
    ).toContain(ds);
    await p.goto('/assets/' + standard.id);
    const panel = p.getByRole('region', { name: '关联的原表数据', exact: true });
    await expect(panel.getByRole('heading', { name: '关联的原表数据' })).toBeVisible();
    await panel.getByLabel('筛选实例来源台账').selectOption(ds);
    await expect(panel.getByRole('link', { name, exact: true })).toBeVisible();
    await expect(panel.getByRole('link', { name: '实例关系图' })).toHaveAttribute(
      'href',
      new RegExp(encodeURIComponent(standard.id)),
    );
    await button(panel, '刷新关联数据实例').click();
    await expect(panel.getByRole('link', { name: '核对字段方案' })).toHaveAttribute('href', new RegExp(ds));
    await button(panel, '查看全部记录').click();
    const modal = p.getByRole('dialog', { name: '原字段的全部记录' });
    await expect(modal).toBeVisible();
    await button(modal, '下一页数据实例').click();
    await expect(modal.getByText('交接事项11', { exact: true }).first()).toBeVisible();
    await modal.locator('summary').filter({ hasText: '展开全部原字段' }).first().click();
    await expect(modal.getByText('经办11', { exact: true }).first()).toBeVisible();
    await modal.screenshot({ path: test.info().outputPath('record-source-row.png') });
    await button(modal, '上一页数据实例').click();
    await expect(modal.getByText('交接事项1', { exact: true }).first()).toBeVisible();
    await p.keyboard.press('Escape');
    await expect(modal).toHaveCount(0);
    await panel.getByRole('link', { name: '实例关系图' }).click();
    await expect(p.getByRole('heading', { name: '数据实例穿透' })).toBeVisible();
    await expect(p.getByLabel('实例导入数据表')).toHaveValue(ds);
    const canvas = p.getByRole('img', { name: '实例关系图画布' });
    await expect(canvas).toHaveAttribute('aria-busy', 'false');
    const examples = p.getByRole('region', { name: '原行样例' });
    await expect(examples.getByText('已显示 2 / 18 行')).toBeVisible();
    await expect(examples.getByRole('row').nth(1)).toContainText('交接事项1');
    await expect(examples.getByRole('link', { name: '查看完整原行' }).first()).toHaveAttribute(
      'href',
      new RegExp(ds),
    );
    await p.getByText('关系方向', { exact: true }).click();
    await expect(p.getByText('已确认对应', { exact: false }).first()).toBeVisible();
    await button(p, '放大实例图').click();
    await expect(p).toHaveURL((u) => Number(u.searchParams.get('ivz')) > 0);
    const viewState = () => {
      const url = new URL(p.url());
      url.searchParams.delete('via'); // The navigation trail issues a fresh visit id on reload.
      url.searchParams.sort();
      return url.pathname + url.search;
    };
    const bookmarked = viewState();
    // Hit-test the same two known node centers against the real canvas before
    // and after reload. The old bookmark stores origin offsets to 0.1 CSS px.
    const checkPositions = async () => {
      const params = new URL(p.url()).searchParams;
      const x = Number(params.get('ivx')),
        y = Number(params.get('ivy')),
        zoom = Number(params.get('ivz'));
      const graphRegion = p.getByRole('region', { name: '实例关系图画布' });
      for (const [center, label, target] of [
        [118, '标准数据项', standard.title],
        [438, '已确认原字段', '签收事项'],
      ]) {
        await canvas.click({ position: { x: x + center * zoom, y: y + 256 * zoom } });
        await expect(graphRegion.locator('strong')).toHaveText(label + ' · ' + target);
      }
    };
    await checkPositions();
    await p.reload();
    await expect(canvas).toHaveAttribute('aria-busy', 'false');
    expect(viewState()).toBe(bookmarked);
    await checkPositions();
    await button(p, '适应实例图').click();
    await canvas.screenshot({
      path: test.info().outputPath('instance-source-graph.png'),
    });
    await examples.getByRole('link', { name: '查看完整原行' }).first().click();
    await expect(p).toHaveURL((u) => u.pathname === '/datasets/' + ds && u.searchParams.has('row'));
    await expect(p.getByText('经办1', { exact: true }).first()).toBeVisible();
  } finally {
    await checker.context.close();
    await maker.context.close();
  }
});

test('R12 资产各类分面、历史口径、翻页与两份模板', async ({ browser }) => {
  test.setTimeout(120_000);
  const { context, page: p } = await login(browser, 'modeler');
  try {
    const prefix = unique('目录分页签收');
    for (let i = 1; i <= 21; i++)
      await invoke(p, 'element.create_draft', {
        kind: 'data',
        title: prefix + ' ' + String(i).padStart(2, '0'),
        payload: { ownership: '项目经办' },
      });
    const prior = await read(p, '/api/entities/R12-HISTORIC-HANDOVER');
    await p.goto('/assets?kind=data');
    await button(p, new RegExp(c.r12_asset_select_all)).click();
    await expect(p).toHaveURL((u) => u.searchParams.get('display') === 'all');
    const input = p.getByLabel(c.r12_asset_search, { exact: true });
    await input.fill(prefix);
    await input.press('Enter');
    await expect(p.getByRole('link', { name: prefix + ' 01', exact: true })).toBeVisible();
    await expect(p.getByRole('link', { name: prefix + ' 21', exact: true })).toHaveCount(0);
    await p.locator('.ant-pagination-next').click();
    await expect(p.getByRole('link', { name: prefix + ' 21', exact: true })).toBeVisible();
    await input.fill(prior.title);
    await input.press('Enter');
    await expect(p.getByRole('link', { name: prior.title, exact: true })).toHaveCount(0);
    await p.getByRole('checkbox', { name: new RegExp(c.r12_asset_with_history) }).click();
    await expect(p).toHaveURL((u) => u.searchParams.get('history') === 'all' && !u.searchParams.has('page'));
    const historical = p.getByRole('link', { name: prior.title, exact: true });
    await expect(historical).toHaveAttribute('href', '/assets/' + prior.id);
    await p.getByRole('checkbox', { name: new RegExp(c.r12_asset_current) }).click();
    await expect(p).toHaveURL((u) => !u.searchParams.has('history'));
    await input.fill('');
    await expect(p).toHaveURL((u) => !u.searchParams.has('q'));
    await p.goto('/assets/' + prior.id);
    await expect(p.getByText(c.r12_asset_previous, { exact: false })).toBeVisible();
    await expect(button(p, c.r12_asset_edit)).toHaveCount(0);
    await expect(p.getByRole('region', { name: '关联的原表数据', exact: true })).toHaveCount(0);
    await p.getByRole('link', { name: c.r12_asset_merged }).click();
    await expect(
      p
        .getByRole('heading', {
          name: (await read(p, '/api/entities/' + prior.payload.merged_into)).title,
          exact: true,
        })
        .first(),
    ).toBeVisible();
    const classLabels = {
      data: c.r12_asset_data,
      rule: c.r12_asset_rule,
      skill: c.r12_asset_skill,
      knowledge: c.r12_asset_knowledge,
    };
    const facets = {
      data: [['ownership', c.r12_asset_owner]],
      rule: [
        ['status', c.r4bl_status],
        ['asset_source', c.r12_asset_source],
        ['source_kind', c.r12_asset_method],
        ['rule_type', c.r12_asset_ruletype],
      ],
      skill: [['skill_type', c.r12_asset_skilltype]],
      knowledge: [],
    };
    await p.goto('/assets?kind=data');
    for (const [kind, fields] of Object.entries(facets)) {
      await p
        .getByRole('radiogroup', { name: c.r12_asset_classes })
        .getByRole('radio', { name: new RegExp(classLabels[kind]) })
        .click();
      if (kind === 'knowledge') {
        await expect(p.getByRole('heading', { name: c.r4bl_topic, exact: true })).toBeVisible();
        continue;
      }
      for (const [key, label] of fields) {
        const combo = p.getByRole('combobox', { name: label, exact: true });
        await combo.click();
        const options = p.locator('.ant-select-dropdown:visible .ant-select-item-option');
        await expect(options.nth(1)).toBeVisible();
        await combo.press('ArrowDown');
        await combo.press('Enter');
        await expect(p).toHaveURL((u) => !!u.searchParams.get(key));
        await expect(p.locator('main article h3 a').first()).toBeVisible();
        await combo.click();
        await combo.press('ArrowUp');
        await combo.press('Enter');
        await expect(p).toHaveURL((u) => !u.searchParams.has(key));
      }
      if (kind === 'skill') {
        await expect(p.getByRole('link', { name: c.r12_asset_skill_desk })).toHaveAttribute(
          'href',
          '/build/skills',
        );
        await p.getByRole('link', { name: c.r12_asset_graph, exact: true }).click();
        await expect(p).toHaveURL(/\/ontology\/graph/);
        await p.goBack();
      }
    }
    await p.goto('/assets?kind=rule');
    const tree = await read(p, '/api/asset-catalog/tree?kind=rule');
    const root = tree.nodes.find((n) => n.children.length);
    expect(root).toBeTruthy();
    await button(p, root.label + ' (' + root.count + ')').click();
    const leaf = root.children[0];
    await button(p, leaf.label + ' (' + leaf.count + ')').click();
    await expect(p).toHaveURL((u) =>
      Object.entries(leaf.path).every(([k, v]) => u.searchParams.get(k) === v),
    );
    await p.locator('summary').filter({ hasText: c.r12_asset_branch }).click();
    await button(p, c.r12_asset_clear).click();
    await expect(p).toHaveURL((u) => !u.searchParams.has('category') && !u.searchParams.has('domain'));
    const download = async (section, label) => {
      const result = p.waitForEvent('download');
      await section.getByRole('link', { name: label, exact: true }).click();
      const file = await result;
      expect(await file.failure()).toBeNull();
      expect(file.suggestedFilename()).toMatch(/\.xlsx$/i);
    };
    await download(p, c.r12_asset_template);
    await p.getByLabel(c.r12_asset_choose_rule, { exact: true }).setInputFiles({
      name: '旧模板.xls',
      mimeType: 'application/vnd.ms-excel',
      buffer: Buffer.from('旧格式'),
    });
    const modal = p.getByRole('dialog');
    await expect(modal.getByRole('alert')).toContainText(c.r12_asset_type_error);
    await download(modal, c.r12_asset_empty_template);
    const choosing = p.waitForEvent('filechooser');
    await button(modal, c.r12_asset_reselect).click();
    const next = await choosing;
    expect(await next.isMultiple()).toBe(false);
    await next.setFiles([]);
    await button(modal, c.r4bl_confirm).click();
    await expect(modal).toHaveCount(0);
  } finally {
    await context.close();
  }
});

test('R12 四种知识视图、专题专栏和附理由的收录移除', async ({ browser }) => {
  test.setTimeout(90_000);
  const { context, page: p } = await login(browser, 'modeler');
  try {
    const article = (
      await invoke(p, 'element.create_draft', {
        kind: 'knowledge',
        title: unique('取证作业明细'),
        payload: {
          article_sections: [{ title: '验收手续', content: '经现场双方签字确认。' }],
        },
      })
    ).entity;
    const project = (await read(p, '/api/entities?kind=project&page_size=1')).items[0];
    expect(project).toBeTruthy();
    await p.goto('/ontology/collections');
    for (const [key, label] of [
      ['all', c.r12_asset_knowledge_all],
      ['experience', c.r4bl_experience],
      ['topic', c.r4bl_topic],
      ['project', c.r4bl_project],
    ]) {
      await p.getByRole('radio', { name: label, exact: true }).click();
      await expect(p).toHaveURL((u) => u.searchParams.get('view') === key);
      await expect(p.getByRole('heading', { name: label, exact: true })).toBeVisible();
    }
    const shelfTitle = unique('专项签收成果');
    await button(p, c.r4bl_collection_new).click();
    const dialog = p.getByRole('dialog');
    await dialog.getByLabel(c.r4bl_collection_name).fill(shelfTitle);
    await dialog.getByLabel(c.r4bl_intro).fill('收录经办人逐项复核的交接依据。');
    await expect(button(dialog, c.r4bl_confirm)).toBeDisabled();
    const chooser = dialog.getByRole('combobox', {
      name: c.r4bl_collection_project,
    });
    await chooser.fill(project.title);
    await p.locator('.ant-select-dropdown:visible').getByText(project.title, { exact: true }).first().click();
    await button(dialog, c.r4bl_confirm).click();
    await expect(p.getByRole('heading', { name: shelfTitle, exact: true })).toBeVisible();
    const shelf = new URL(p.url()).pathname.split('/').pop();
    await expect(p.getByRole('link', { name: project.title, exact: true })).toHaveAttribute(
      'href',
      '/projects/' + project.id,
    );
    await button(p, c.r4bl_member_add).click();
    await dialog.getByRole('combobox', { name: c.r4bl_article }).fill(article.title);
    await p.locator('.ant-select-dropdown:visible').getByText(article.title, { exact: true }).click();
    await expect(button(dialog, c.r4bl_confirm)).toBeDisabled();
    await dialog.getByLabel(c.r4bl_membership_reason).fill('核对原表后收录。');
    await button(dialog, c.r4bl_confirm).click();
    await expect(button(p, article.title)).toBeVisible();
    for (const [key, label, visible] of [
      ['published', c.r4bl_published, false],
      ['working', c.r4bl_working, true],
      ['all', c.r4bl_all, true],
    ]) {
      await p.getByRole('radio', { name: new RegExp('^' + label + ' ') }).click();
      await expect(p).toHaveURL((u) => u.searchParams.get('state') === key);
      if (visible) await expect(button(p, article.title)).toBeVisible();
      else await expect(button(p, article.title)).toHaveCount(0);
    }
    await p.goto('/assets/' + article.id);
    await p.locator('summary').filter({ hasText: c.r12_asset_membership }).click();
    await button(p, c.r12_asset_membership).click();
    await dialog.getByRole('combobox', { name: c.r12_asset_pick_collection }).fill(shelfTitle);
    await p.locator('.ant-select-dropdown:visible').getByText(shelfTitle, { exact: true }).click();
    await expect(button(dialog, c.r4bl_member_remove)).toBeDisabled();
    await dialog.getByLabel(c.r4bl_reason).fill('本版退回资料室，专项另收正式签字件。');
    const removed = p.waitForResponse(
      (r) => r.url().includes('collection.manage_member:invoke') && r.request().method() === 'POST',
    );
    await button(dialog, c.r4bl_member_remove).click();
    expect((await removed).ok()).toBe(true);
    await p.goto('/ontology/collections/' + shelf + '?state=all');
    await expect(p.getByText(c.r4bl_no_articles, { exact: true })).toBeVisible();
    expect((await read(p, '/api/knowledge/memberships/' + article.id)).items.map((s) => s.id)).not.toContain(
      shelf,
    );
  } finally {
    await context.close();
  }
});

test('R12 外部字段血缘、权责对象、技能与分析档案保留业务去向', async ({ browser }) => {
  test.setTimeout(105_000);
  const { context, page: p } = await login(browser, 'admin');
  try {
    const field = 'DEMO07-FIELD-CONTRACT_ID';
    const lineage = await read(p, '/api/sources/lineage/' + field);
    expect(lineage.items.length).toBeGreaterThan(0);
    const mapping = lineage.items[0];
    expect(mapping.matched_fields.some((v) => v.asset_id === field)).toBe(true);
    await p.goto('/assets/' + field);
    const external = p
      .locator('section')
      .filter({ has: p.getByRole('heading', { name: '外部数据来源', exact: true }) })
      .last();
    const entry = external
      .getByRole('article')
      .filter({ has: p.getByRole('heading', { name: mapping.title, exact: true }) })
      .first();
    await expect(entry).toBeVisible();
    await expect(entry).toContainText(mapping.matched_fields[0].column);
    await expect(entry).toContainText('v' + mapping.version);
    await external.getByRole('link', { name: '查看映射与源端查询' }).first().click();
    await expect(p).toHaveURL(
      (u) => u.pathname.includes(mapping.source_id) && u.searchParams.get('mapping') === mapping.id,
    );
    const authority = await read(p, '/api/entities/R-AUTH-5b0009c34f1e');
    await p.goto('/assets/' + authority.id);
    await expect(p.getByRole('link', { name: c.r12_asset_authority, exact: true })).toHaveAttribute(
      'href',
      '/authority/' + authority.id,
    );
    for (const [key, path] of [
      ['org_ids', '/assets/'],
      ['person_ids', '/authority?person='],
    ]) {
      for (const id of authority.payload.authority_spec[key])
        await expect(p.locator('a[href="' + path + encodeURIComponent(id) + '"]').first()).toBeVisible();
    }
    await p.getByRole('link', { name: c.r12_asset_organization, exact: true }).click();
    await expect(
      p
        .getByRole('heading', {
          name: (await read(p, '/api/entities/' + authority.org_id)).title,
          exact: true,
        })
        .first(),
    ).toBeVisible();
    const skill = (await read(p, '/api/entities?kind=skill&page_size=60')).items.find(
      (r) => r.payload.managed_skill,
    );
    expect(skill).toBeTruthy();
    await p.goto('/assets/' + skill.id);
    await expect(button(p, c.r12_asset_edit)).toHaveCount(0);
    await p.getByRole('link', { name: c.r12_asset_method_open }).click();
    await expect(p).toHaveURL((u) => u.pathname === '/build/skills/' + skill.id);
    const ordinary = (
      await invoke(p, 'element.create_draft', {
        kind: 'skill',
        title: unique('签收技能草案'),
        payload: { method: '核对原表并记录签收时间。' },
      })
    ).entity;
    await p.goto('/assets/' + ordinary.id);
    await p.getByRole('link', { name: c.r12_asset_method_upgrade }).click();
    await expect(p.getByRole('dialog', { name: '继续建设已有技能' })).toBeVisible();
    const incident = (
      await invoke(p, 'element.create_draft', {
        kind: 'case',
        title: unique('签收调查实例'),
        payload: { scenario: '当面交接原件' },
      })
    ).entity;
    await p.goto('/assets/' + incident.id);
    await p.getByRole('link', { name: c.r12_asset_experience }).click();
    await expect(p).toHaveURL((u) => u.searchParams.get('case') === incident.id);
    const issue = (
      await invoke(p, 'element.create_draft', {
        kind: 'issue',
        title: unique('签收核对结果'),
        payload: {
          record_type: 'analysis_run',
          dataset_id: 'DEMO07-DATASET-CONTRACTS',
          findings: [
            {
              title: '回单待复核',
              description: '复核第三行',
              row_numbers: [3],
              values: { 单号: '核对三号' },
            },
          ],
        },
      })
    ).entity;
    await p.goto('/assets/' + issue.id);
    await expect(p.getByRole('heading', { name: '回单待复核', exact: true })).toBeVisible();
    await p.getByText(c.r3_main_view_original, { exact: true }).first().click();
    await expect(p.getByText('核对三号', { exact: true })).toBeVisible();
    await expect(p.getByRole('link', { name: c.r12_asset_inspect_row + ' 3' })).toHaveAttribute(
      'href',
      '/datasets/DEMO07-DATASET-CONTRACTS?row=3',
    );
    await p.getByRole('link', { name: c.r12_asset_analysis }).click();
    await expect(p).toHaveURL(
      (u) => u.pathname === '/apply/assistant' && u.searchParams.get('element') === issue.id,
    );
  } finally {
    await context.close();
  }
});

test('R12 关联列表在分页、候选与已排除之间保留真实对象', async ({ browser }) => {
  test.setTimeout(120_000);
  const { context, page: p } = await login(browser, 'admin');
  try {
    const subject = (
      await invoke(p, 'element.create_draft', {
        kind: 'data',
        title: unique('移交总账索引'),
        payload: { definition: '逐项统计经办人签收件' },
      })
    ).entity;
    const available = [];
    for (const kind of ['data', 'rule', 'knowledge']) {
      const hits = await read(p, '/api/asset-catalog/items?kind=' + kind + '&page_size=60');
      available.push(
        ...hits.items.filter(
          (x) =>
            x.id !== subject.id &&
            !x.payload.managed_skill &&
            !x.payload.authority_spec &&
            x.status !== 'archived',
        ),
      );
    }
    expect(available.length).toBeGreaterThan(60);
    const targets = available.slice(0, 62);
    const edges = [];
    for (const row of targets)
      edges.push(
        await invoke(p, 'relation.propose', {
          source: subject.id,
          target: row.id,
          type: 'related_to',
          reason: '核对移交索引中本项原件',
        }),
      );
    const reviewer = await login(browser, 'reviewer');
    try {
      await invoke(reviewer.page, 'relation.decide', {
        relation_id: edges[0].id,
        status: 'rejected',
        reason: '核对原件，此项属另一交接批次。',
      });
    } finally {
      await reviewer.context.close();
    }
    await p.goto('/assets/' + subject.id + '?tab=relations');
    const area = p
      .locator('section')
      .filter({ has: p.getByRole('heading', { name: c.r12_asset_relations, exact: true }) })
      .last();
    await area.locator('.ant-pagination-next').click();
    await expect(p).toHaveURL((u) => u.searchParams.get('relation_page') === '2');
    const second = (await read(p, '/api/relations?node=' + subject.id + '&page=2&page_size=60')).items;
    expect(second.length).toBeGreaterThan(0);
    await expect(area.getByRole('link', { name: second[0].target_title, exact: true }).first()).toBeVisible();
    await area.getByText(c.r4bl_candidate_edge, { exact: true }).first().click();
    await expect(p).toHaveURL(
      (u) =>
        u.searchParams.get('relation_filter') === 'candidate' && u.searchParams.get('relation_page') === '1',
    );
    await area.getByText(c.r4bl_excluded, { exact: true }).first().click();
    const rejected = area.getByRole('link', { name: targets[0].title, exact: true });
    await expect(rejected).toBeVisible();
    await rejected.click();
    await expect(p.getByRole('heading', { name: targets[0].title, exact: true }).first()).toBeVisible();
  } finally {
    await context.close();
  }
});

test('R12 知识搜索按办理状态翻页并从法规来源回到原文', async ({ browser }) => {
  test.setTimeout(90_000);
  const { context, page: p } = await login(browser, 'modeler');
  try {
    const prefix = unique('档案业务指引');
    for (let i = 1; i <= 25; i++) {
      await invoke(p, 'element.create_draft', {
        kind: 'knowledge',
        title: prefix + ' ' + String(i).padStart(2, '0'),
        payload: { content: '业务办理原文' },
      });
    }
    await p.goto('/ontology/collections?view=all');
    const search = p.locator('input[aria-label="' + c.r4bl_collections + '"]');
    await search.fill(prefix);
    await search.press('Enter');
    await expect(p.getByRole('link', { name: prefix + ' 01', exact: true })).toBeVisible();
    await p.locator('.ant-pagination-next').click();
    await expect(p.getByRole('link', { name: prefix + ' 25', exact: true })).toBeVisible();
    const status = p.getByRole('combobox', { name: c.r4bl_status, exact: true });
    await status.click();
    await p
      .locator('.ant-select-dropdown:visible .ant-select-item-option')
      .filter({ hasText: '已发布' })
      .click();
    await expect(p).toHaveURL(
      (u) => u.searchParams.get('status') === 'published' && !u.searchParams.has('page'),
    );
    await expect(p.getByText(c.r4bl_no_collections, { exact: true })).toBeVisible();
    const ref = 'DEMO07-MATERIAL-RULES';
    const law = (
      await invoke(p, 'element.create_draft', {
        kind: 'rule',
        title: unique('核对合同依据'),
        payload: {
          content: '核对原件中的合同付款要求。',
          law_id: ref,
          clause: '第二条',
          source_url: 'https://example.org/fixture-contract-rules',
        },
      })
    ).entity;
    await p.goto('/assets/' + law.id);
    await p.locator('summary').filter({ hasText: c.r12_asset_sources }).click();
    await expect(p.getByRole('link', { name: c.r12_asset_source_site })).toHaveAttribute(
      'href',
      'https://example.org/fixture-contract-rules',
    );
    await p.getByRole('link', { name: c.r12_asset_law_source }).click();
    await expect(p).toHaveURL((u) => u.pathname.includes(ref) && u.searchParams.get('locator') === '第二条');
    await expect(
      p.getByRole('heading', { name: (await read(p, '/api/entities/' + ref)).title, exact: true }).first(),
    ).toBeVisible();
  } finally {
    await context.close();
  }
});
