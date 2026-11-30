import { resolve } from 'node:path';
import { expect,test } from './runtime.mjs';
import { c,button,login,read,unique } from './r3-support.mjs';
async function invoke(page,name,body){
 const identity=await read(page,'/api/auth/session');
 const response=await page.request.post('/api/v2/capabilities/'+name+':invoke',{headers:{'X-CSRF-Token':identity.csrf_token,'X-Workspace-Id':identity.workspace.tenant_id},data:body});
 expect(response.ok(),await response.text()).toBe(true);const payload=await response.json();return payload.data??payload;
}
test('R12 资产分类按业务和依据浏览，定位条目并回查原表',async({browser})=>{
 const {context,page}=await login(browser,'modeler');
 try{
  await page.goto('/assets?kind=rule');
  await expect(page.getByRole('heading',{name:'业务资产',exact:true})).toBeVisible();
  const tree=await read(page,'/api/asset-catalog/tree?kind=rule');
  expect(tree.nodes.length).toBeGreaterThan(0);
  const node=tree.nodes[0];
  await button(page,node.label+' ('+node.count+')').click();
  for(const [k,v] of Object.entries(node.path))await expect(page).toHaveURL(url=>url.searchParams.get(k)===v);
  await page.getByText(c.r12_asset_law,{exact:true}).click();
  await expect(page).toHaveURL(url=>url.searchParams.get('view')==='source'&&!url.searchParams.has('domain'));
  const match=(await read(page,'/api/asset-catalog/items?kind=rule&page_size=1')).items[0];
  await page.getByLabel(c.r12_asset_search,{exact:true}).fill(match.id);
  await page.getByLabel(c.r12_asset_search,{exact:true}).press('Enter');
  await expect(page.getByRole('link',{name:match.title,exact:true}).first()).toBeVisible();
  await page.getByRole('link',{name:match.title,exact:true}).first().click();
  await expect(page).toHaveURL(url=>url.pathname==='/ontology/elements/'+match.id);
  await page.goto('/assets?kind=data');
  await page.locator('summary').filter({hasText:c.r12_asset_summary}).click();
  await expect(page.getByRole('link',{name:c.r12_asset_original})).toHaveAttribute('href','/datasets');
  await page.screenshot({path:resolve(process.env.E2E_EVIDENCE_DIR,'r12-library.png'),animations:'disabled'});
 }finally{await context.close();}
});
test('R12 知识全文、收录版本与章节，独立于后续改写',async({browser})=>{
 const {context,page}=await login(browser,'modeler');
 try {
  const title=unique('现场验收手册'), original='盘点人员按清点表签收原件。';
  const created=await invoke(page,'element.create_draft',{kind:'knowledge',title,summary:'按实际签收单复核。',payload:{content:original,article_sections:[{title:'原件交接',content:original}]}});
  const id=created.entity.id;const shelf=await invoke(page,'collection.create',{title:unique('交接专题'),intro:'按收录版本复核。',scope:'topic'});
  await page.goto('/assets/'+id);
  await page.locator('summary').filter({hasText:c.r12_asset_membership}).click();
  await button(page,c.r12_asset_membership).click();
  const modal=page.getByRole('dialog');await modal.getByRole('combobox',{name:c.r12_asset_pick_collection}).click();
  const shelfTitle=(await read(page,'/api/v2/knowledge/collections/'+shelf.collection_id+'?state=all')).collection.title;
  await modal.getByRole('combobox',{name:c.r12_asset_pick_collection}).fill(shelfTitle);
  await page.getByText(shelfTitle,{exact:true}).last().click();
  await modal.getByLabel(c.r4bl_reason,{exact:true}).fill('以本次归档的交接要求为准。');
  const added=page.waitForResponse(r=>r.request().method()==='POST'&&r.url().includes('collection.manage_member:invoke'));
  await button(modal,c.r4bl_member_add).click();expect((await added).ok()).toBe(true);
  await page.goto('/ontology/collections/'+shelf.collection_id+'?state=all&article='+id);
  await expect(page.getByRole('navigation',{name:c.r12_asset_chapters}).getByRole('link',{name:'原件交接'})).toHaveAttribute('href','#chapter-1');
  await page.getByRole('link',{name:c.r4bl_view_source_record,exact:true}).click();
  await expect(page).toHaveURL(url=>url.searchParams.get('version')==='1'&&url.searchParams.get('collection')===shelf.collection_id);
  await expect(page.getByText(original,{exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:c.r12_asset_edit,exact:true})).toHaveCount(0);
  await page.goto('/assets?kind=knowledge&knowledge_view=all&q='+encodeURIComponent(id));
  await expect(page.getByRole('link',{name:title,exact:true})).toBeVisible();
  await page.goto('/assets/'+id);
  await button(page,c.r12_asset_edit).click();
  const edit=page.getByRole('dialog');await edit.getByLabel(c.r12_asset_chapter_body+' 1',{exact:true}).fill('改版后由两名经办人分别签收。');
  await edit.getByLabel(c.r12_asset_reason,{exact:true}).fill('调整现行交接分工。');
  const modified=page.waitForResponse(r=>r.request().method()==='PATCH'&&r.url().endsWith('/entities/'+id));
  await button(edit,c.r12_asset_save).click();expect((await modified).ok()).toBe(true);
  await page.goto('/ontology/elements/'+id+'?version=1&collection='+shelf.collection_id);
  await expect(page.getByText(original,{exact:true})).toBeVisible();
  await expect(page.getByText('改版后由两名经办人分别签收。',{exact:true})).toHaveCount(0);
  await page.screenshot({path:resolve(process.env.E2E_EVIDENCE_DIR,'r12-pinned-article.png'),animations:'disabled'});
 }finally{await context.close();}
});

test('R12 业务档案保存后关联、检索原件并由审核人审定',async({browser})=>{
 const maker=await login(browser,'admin'), page=maker.page;
 try{
  const rule=await invoke(page,'element.create_draft',{kind:'rule',title:'移交签收复核规则',payload:{content:'每次移交必须签收登记。'}});
  const record=await invoke(page,'element.create_draft',{kind:'data',title:'卷宗移交签收数量',payload:{definition:'按卷宗实际签收数量登记。',grain:'每次移交',unit:'份'}});
  const id=record.entity.id, target=rule.entity.id;
  await page.goto('/assets/'+id);
  await button(page,c.r12_asset_edit).click();
  const form=page.getByRole('dialog');
  await form.getByLabel(c.r12_asset_description,{exact:true}).fill('以本次移交清册和签收记录为准。');
  await form.getByLabel(c.r12_asset_reason,{exact:true}).fill('补录清册与签收记录的核对要求。');
  const saved=page.waitForResponse(r=>r.url().endsWith('/entities/'+id)&&r.request().method()==='PATCH');
  await button(form,c.r12_asset_place).click();expect((await saved).ok()).toBe(true);
  const placement=page.getByRole('dialog',{name:'资产关联定位与人工审定'});
  await expect(placement).toBeVisible();
  await expect(placement.getByText('AI 关联定位',{exact:true}).last()).toBeVisible();
  await placement.getByText('本地关联检索',{exact:true}).click();
  await placement.getByLabel('关联定位关注点').fill(target);
  const suggestion=page.waitForResponse(r=>r.url().endsWith('/suggest')&&r.request().method()==='POST');
  await button(placement,'检索关联候选').click();const proposed=await suggestion;expect(proposed.ok(),await proposed.text()).toBe(true);
  const proposal=await proposed.json();
  expect(proposal.candidates.some(r=>r.id===target)).toBe(true);
  await placement.getByLabel('补充检索关联对象').fill(target);
  const found=page.waitForResponse(r=>r.url().includes('/candidates?'));
  await placement.getByLabel('补充检索关联对象').press('Enter');expect((await found).ok()).toBe(true);
  const review=placement.locator('.placement-review-item').filter({hasText:rule.entity.title}).first();
  await review.getByRole('checkbox').check();
  await placement.getByLabel('关联审定意见',{exact:true}).fill('逐项核对签收范围，数据项依据该规则。');
  const confirmed=page.waitForResponse(r=>r.url().endsWith('/confirm')&&r.request().method()==='POST');
  await placement.getByRole('button',{name:/审定并建立/}).click();
  const response=await confirmed;expect(response.ok(),await response.text()).toBe(true);
  expect((await response.json()).created).toBe(1);
  await button(page,c.r12_asset_relations).click();
  await expect(page.getByRole('link',{name:rule.entity.title,exact:true})).toBeVisible();
  await page.getByText(c.r4bl_confirmed,{exact:true}).first().click();
  await expect(page).toHaveURL(u=>u.searchParams.get('relation_filter')==='confirmed');
  await expect(page.getByRole('link',{name:c.r12_asset_graph_object,exact:true}).first()).toHaveAttribute('href',new RegExp(encodeURIComponent(target)));
  await button(page,c.r12_asset_location).click();
  await page.getByText(/已审定 · 查看记录/).first().click();
  await expect(page.getByRole('dialog').getByText(rule.entity.title,{exact:true}).first()).toBeVisible();
 }finally{await maker.context.close();}
});
