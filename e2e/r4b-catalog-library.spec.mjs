import { resolve } from "node:path";
import { test, expect } from "./runtime.mjs";
import { evidence } from "./fixture.mjs";
import { selectSavedViewMode } from "./select-saved-view-mode.mjs";
import { button, c, createUser, initialPassword, login, loginCredentials, postResponse, read, unique } from "./r3-support.mjs";

const shot = (page, name) => page.screenshot({ path: resolve(evidence, "r4bl-" + name + ".png"), animations: "disabled" });
async function select(page, field, label) {
  await field.click();
  await page.locator(".ant-select-item-option-content").getByText(label,{exact:true}).or(
    page.locator(".ant-select-item-option-content").filter({hasText:label})).first().click();
}
async function persist(page, suffix, action) {
  const pending=postResponse(page,suffix);
  await action();
  const response=await pending;
  expect(response.status(),await response.text()).toBe(200);
  return response.json();
}

test("R4BL catalog, knowledge chapters and pinned shelf survive reload",async({browser})=>{
  const {context,page}=await login(browser,"modeler");
  try {
    const article="付款验收的交接记录", shelf="采购付款工作笔记";
    const catalogResponse=page.waitForResponse(r=>new URL(r.url()).pathname==="/api/v2/elements" && new URL(r.url()).searchParams.has("include_facets"));
    await page.goto("/ontology/catalog?kind=knowledge");
    const response=await catalogResponse;
    expect(response.status(),await response.text()).toBe(200);
    expect((await response.json()).data.facets).toHaveProperty("domain");
    await expect(page.getByRole("heading",{name:c.r2_catalog_title,exact:true})).toBeVisible();
    await button(page,c.r4bl_new_element).click();
    const modal=page.getByRole("dialog");
    await modal.getByLabel(c.r4a1_legacy_name,{exact:true}).fill(article);
    await modal.getByLabel(c.r4a1_legacy_content,{exact:true}).fill("签收凭据随付款单一同归档。");
    const created=await persist(page,"/element.create_draft:invoke",()=>button(modal,c.r4a1_legacy_create_save).click());
    const id=created.data.entity.id;
    await expect(page).toHaveURL(new RegExp("/ontology/elements/"+id+"$"));
    await expect(page.getByRole("heading",{name:article,exact:true})).toBeVisible();
    await shot(page,"element");
    const editor=page.getByRole("region",{name:c.r4bl_edit_general});
    await button(editor,c.r4bl_add_row+" · "+c.r4bl_field_article_sections).click();
    await editor.getByLabel(c.r4bl_field_title,{exact:true}).fill("验收归档");
    await editor.getByLabel(c.r4bl_field_content,{exact:true}).fill("交接双方核对附件份数，并在登记簿上签字。");
    const saved=await persist(page,"/element.update_draft:invoke",()=>button(editor,c.r4bl_save).click());
    expect(saved.data.entity.payload.article_sections[0].title).toBe("验收归档");
    await page.goto("/ontology/catalog?kind=knowledge");
    await expect(page.getByRole("link",{name:article,exact:true}).first()).toBeVisible();
    await shot(page,"catalog");
    await page.goto("/ontology/collections");
    await button(page,c.r4bl_collection_new).click();
    await modal.getByLabel(c.r4bl_collection_name).fill(shelf);
    await modal.getByLabel(c.r4bl_intro).fill("从验收、签收到归档，按办理顺序阅读。");
    const newShelf=await persist(page,"/collection.create:invoke",()=>button(modal,c.r4bl_confirm).click());
    await expect(page.getByRole("heading",{name:shelf,exact:true})).toBeVisible();
    await button(page,c.r4bl_member_add).click();
    const choose=modal.getByRole("combobox",{name:c.r4bl_article});
    await choose.fill(article);
    await select(page,choose,article);
    await modal.getByLabel(c.r4bl_membership_reason).fill("保存验收归档的办理依据");
    await persist(page,"/collection.manage_member:invoke",()=>button(modal,c.r4bl_confirm).click());
    await button(page,article).click();
    await expect(page.getByRole("heading",{name:"验收归档"})).toBeVisible();
    await page.reload();
    await expect(page.getByText("交接双方核对附件份数，并在登记簿上签字。",{exact:true})).toBeVisible();
    const receipt=await read(page,"/api/v2/knowledge/collections/"+newShelf.collection_id+"?state=working&article_id="+id);
    expect(receipt.reading.version).toBe(saved.data.entity.version);
    await shot(page,"collection");
    await page.goto("/ontology/collections");
    await expect(page.getByRole("link",{name:shelf,exact:true})).toBeVisible();
    await shot(page,"collections");
  } finally {await context.close();}
});

test("R4BL institution releases and a newly provisioned reader",async({browser})=>{
  const {context,page}=await login(browser,"admin");
  const reader=await browser.newContext({viewport:{width:1366,height:768},baseURL:process.env.E2E_BASE_URL});
  try{
    await page.goto("/ontology/institution");
    await expect(page.getByRole("heading",{name:c.r4bl_institution,exact:true})).toBeVisible();
    await expect(page.getByRole("link",{name:c.r4bl_common})).toBeVisible();
    await shot(page,"institution");
    await page.getByRole("link",{name:c.r4bl_common}).click();
    await button(page,c.r4bl_create_release).click();
    const modal=page.getByRole("dialog");
    await modal.getByLabel(c.r4bl_changelog).fill("汇总本机构已发布的办理依据。");
    const draft=await persist(page,"/release.create_draft:invoke",()=>button(modal,c.r4bl_confirm).click());
    await expect(page.getByRole("heading",{name:c.r4bl_release_detail+" · "+draft.version})).toBeVisible();
    await shot(page,"release");
    await button(page,c.r4bl_discard_release).click();
    await persist(page,"/release.discard_draft:invoke",()=>button(modal,c.r4bl_confirm).click());
    expect((await read(page,"/api/v2/releases/"+draft.id)).status).toBe("discarded");
    const username=unique("r4bl.reader");
    await createUser(page,username,{name:"本体查阅员",role:"viewer",org:"dept-01"});
    await shot(page,"users");
    const tab=await reader.newPage();
    await loginCredentials(tab,username,initialPassword);
    await expect(tab.getByRole("heading",{name:c.r4bl_reader_overview})).toBeVisible();
    await shot(tab,"reader-home");
    await tab.goto("/govern/reviews");
    await expect(tab.getByText(c.r4bl_reader_overview)).toHaveCount(0);
    expect((await read(tab,"/api/v2/elements?status=published")).data.items.every(row=>row.status==="published")).toBe(true);
  } finally {await reader.close();await context.close();}
});

test("R4BL typed drafts, process steps and executable rule cases survive reload", async ({browser}) => {
  test.setTimeout(180000);
  const {context,page} = await login(browser,"modeler");
  async function createDraft(kind, title) {
    await page.goto("/ontology/catalog?kind="+kind);
    await button(page,c.r4bl_new_element).click();
    const modal=page.getByRole("dialog");
    await modal.getByLabel(c.r4a1_legacy_name,{exact:true}).fill(title);
    await modal.getByLabel(c.r4a1_legacy_content,{exact:true}).fill("由经办人按交接单核对。");
    const result=await persist(page,"/element.create_draft:invoke",()=>button(modal,c.r4a1_legacy_create_save).click());
    expect(result.data.entity.kind).toBe(kind);
    await expect(page.getByRole("heading",{name:title,exact:true})).toBeVisible();
    return result.data.entity.id;
  }
  const editor=page.getByRole("region",{name:c.r4bl_edit_general});
  try {
    for (const [kind,title] of Object.entries({term:"交接日",object_type:"交接单",link_type:"对应交接",metric:"交接份数",position:"交接经办人",party:"交接收件方",process:"登记交接流程"})) {
      const id=await createDraft(kind,title);
      await editor.locator("summary").filter({hasText:c.r4bl_show_fields}).click();
      const field=({position:"duties",party:"unified_code"})[kind] ?? "definition";
      const definition=editor.getByLabel(c["r4bl_field_"+field],{exact:true});
      const updated=kind==="party"?"SYNTHETIC-R4BL-001":title+"按已签字的单据登记。";
      await definition.fill(updated);
      if (kind==="process") {
        await button(editor,c.r4bl_add_row+" · "+c.r4bl_field_steps).click();
        await editor.getByRole("group",{name:c.r4bl_field_steps+" 1",exact:true}).getByLabel(c.r4bl_field_name,{exact:true}).fill("清点签收凭据");
      }
      const stored=await persist(page,"/element.update_draft:invoke",()=>button(editor,c.r4bl_save).click());
      expect(stored.data.entity.payload[field]).toBe(updated);
      await page.reload();
      await expect(page.getByRole("heading",{name:title,exact:true})).toBeVisible();
      const saved=await read(page,"/api/v2/elements/"+id);
      expect(saved.data.entity.payload[field]).toBe(updated);
      if (kind==="process") {
        expect(saved.data.entity.payload.steps[0]).toMatchObject({name:"清点签收凭据"});
        await editor.locator("summary").filter({hasText:c.r4bl_show_fields}).click();
        const step=editor.getByRole("group",{name:c.r4bl_field_steps+" 1",exact:true}).getByLabel(c.r4bl_field_name,{exact:true});
        await expect(step).toHaveValue("清点签收凭据");
        await step.scrollIntoViewIfNeeded();
        await shot(page,"process");
      }
    }
    await createDraft("rule","签收凭据的数量核对");
    await editor.locator("summary").filter({hasText:c.r4bl_judgement}).click();
    await editor.getByLabel(c.r4bl_condition_expr+" · "+c.r4_rule_expression,{exact:true}).fill("true");
    await editor.getByLabel(c.r4bl_requirement_expr+" · "+c.r4_rule_expression,{exact:true}).fill("1 == 1");
    for (const name of ["纸质签收","电子签收"]) {
      await button(editor,c.r4bl_add_row+" · "+c.r4_rule_cases).click();
      await editor.getByLabel(c.r4bl_field_name,{exact:true}).last().fill(name);
    }
    const stored=await persist(page,"/element.update_draft:invoke",()=>button(editor,c.r4bl_save).click());
    expect(stored.data.entity.payload.judgement.test_cases).toHaveLength(2);
    await page.reload();
    await editor.locator("summary").filter({hasText:c.r4bl_judgement}).click();
    await expect(editor.getByLabel(c.r4bl_field_name,{exact:true}).last()).toHaveValue("电子签收");
    await selectSavedViewMode(page, "professional");
    const tested=await persist(page,"/rule.test_cases:invoke",()=>button(page,c.r4_rule_run).click());
    expect(tested.data).toMatchObject({passed:true,total:2,passed_count:2});
    await expect(page.locator("[data-rule-test-result]")).toHaveAttribute("data-passed","true");
    await shot(page,"rule-cases");
  } finally {await context.close();}
});
