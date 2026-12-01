import { resolve } from "node:path";
import { expect, test } from "./runtime.mjs";
import { evidence } from "./fixture.mjs";
import { completeGuide } from "./r12-guide-steps.mjs";
import { capability } from "./r4b-search-support.mjs";
import {
  a,
  button,
  c,
  createUser,
  initialPassword,
  login,
  loginCredentials,
  read,
  terms,
  unique,
} from "./r3-support.mjs";

const words = terms.readerIntake;
const shot = (page, name) =>
  page.screenshot({
    path: resolve(evidence, "reader-" + name + ".png"),
    animations: "disabled",
  });
const entryBox = (page) =>
  page
    .getByRole("textbox", { name: c.r2_catalog_search })
    .or(page.getByRole("searchbox", { name: c.r2_catalog_search }));
const request = (page, path) =>
  page.waitForResponse(
    (r) =>
      new URL(r.url()).pathname === "/api/v2/" + path &&
      r.request().method() === "POST",
  );
async function person(browser, admin, role, fullName) {
  const account = unique("r12.reader." + role);
  await createUser(admin, account, { name: fullName, role, org: "dept-01" });
  const context = await browser.newContext({
    baseURL: process.env.E2E_BASE_URL,
    viewport: { width: 1366, height: 768 },
  });
  const page = await context.newPage();
  await loginCredentials(page, account, initialPassword);
  return { context, page };
}

test("R12 reader intake from file to personal receipt and the institution construction desk", async ({
  browser,
}) => {
  const admin = await login(browser, "admin");
  const builder = await login(browser, "modeler");
  const analyst = await person(
    browser,
    admin.page,
    "analyst",
    "业务材料提供人",
  );
  const viewer = await person(browser, admin.page, "viewer", "业务材料查阅人");
  try {
    const page = analyst.page;
    const title = "签收材料归档规定";
    const file = {
      name: title + ".txt",
      mimeType: "text/plain",
      buffer: Buffer.from(
        "第一条 经办人应在签收当天核对交接清单并保存原始签收凭证。",
      ),
    };
    expect((await read(page, "/api/auth/session")).permissions.can_edit).toBe(
      false,
    );
    await expect(button(page, words.submit)).toBeVisible();
    await expect(
      page.getByRole("banner").getByText(c.r3_ui_readonly, { exact: true }),
    ).toHaveCount(0);
    await expect(button(page, c.r6_scene_start)).toBeVisible();
    await shot(page, "home");
    await entryBox(page).fill(
      "我是业务人员，没有建设权限。我有一份材料想让平台用上。",
    );
    await entryBox(page).press("Enter");
    const form = page.getByRole("dialog", { name: words.submit });
    await expect(form).toBeVisible();
    await form.getByLabel(c.r2_choose_file).setInputFiles(file);
    const upload = request(page, "sources/upload");
    await button(form, words.confirm).click();
    const saved = await upload;
    expect(saved.status(), await saved.text()).toBe(200);
    await expect(form).toHaveCount(0);
    const receipts = page.locator("#my-materials");
    await expect(receipts).toContainText(title);
    await expect(receipts).toContainText(/已整理出 \d+ 条/, { timeout: 90000 });
    await page.reload();
    await expect(receipts).toContainText(title);
    await expect(receipts.getByRole("link")).toHaveCount(0);
    await shot(page, "material-receipt");
    await page.getByRole("link", { name: c.r4bl_browse, exact: true }).click();
    await expect(
      page.getByRole("heading", { name: c.r2_catalog_title, exact: true }),
    ).toBeVisible();
    const transfer = await page.evaluateHandle(() => {
      const drag = new DataTransfer();
      drag.items.add(
        new File(["原件未确认前只留在浏览器。"], "暂存清单.txt", {
          type: "text/plain",
        }),
      );
      return drag;
    });
    await page.dispatchEvent("body", "dragenter", { dataTransfer: transfer });
    await expect(
      page.getByRole("heading", { name: c.drop_title, exact: true }),
    ).toBeVisible();
    await page.dispatchEvent("body", "drop", { dataTransfer: transfer });
    await expect(form.getByText("暂存清单.txt", { exact: true })).toBeVisible();
    await expect(page).toHaveURL(
      (u) => u.pathname === "/" && u.searchParams.get("upload") === "1",
    );
    await page.keyboard.press("Escape");
    await expect(form).toHaveCount(0);
    await transfer.dispose();
    await page.reload();
    await expect(receipts).toContainText(title);
    await expect(receipts.getByText("暂存清单", { exact: true })).toHaveCount(
      0,
    );
    await builder.page.goto("/");
    const proposal = builder.page.getByRole("link", {
      name: "《" + title + "》整理",
      exact: true,
    });
    await expect(proposal).toHaveAttribute("href", /\/build\/changesets\/CS-/);
    await proposal.click();
    await expect(
      builder.page.getByRole("heading", {
        name: c.r2_changeset_title,
        exact: true,
      }),
    ).toBeVisible();
    await expect(
      builder.page.getByText("《" + title + "》整理", { exact: true }),
    ).toBeVisible();
    await shot(builder.page, "construction-review");
    await expect(button(viewer.page, words.submit)).toHaveCount(0);
    await expect(
      viewer.page.getByRole("banner").getByText(c.r4bl_browse, { exact: true }),
    ).toBeVisible();
    await expect(button(viewer.page, c.r6_scene_start)).toHaveCount(0);
    await expect(viewer.page.locator("#my-materials")).toHaveCount(0);
    await expect(
      viewer.page.getByRole("heading", { name: c.r4bl_reader_overview }),
    ).toBeVisible();
    await page.goto("/build/sources");
    await expect(button(page, c.r6_upload_doc)).toHaveCount(0);
    await expect(
      page.getByRole("button", { name: a.shell_back_home }),
    ).toBeVisible();
  } finally {
    await Promise.all([
      admin.context.close(),
      builder.context.close(),
      analyst.context.close(),
      viewer.context.close(),
    ]);
  }
});

test("R12 reader intake keeps catalog search and starts a member guide from one sentence", async ({
  browser,
}) => {
  const admin = await login(browser, "superadmin");
  const analyst = await person(
    browser,
    admin.page,
    "analyst",
    "场景业务经办人",
  );
  const viewer = await person(browser, admin.page, "viewer", "场景查阅人");
  try {
    await admin.page.goto("/admin/demo");
    const mirror = admin.page.getByRole("row").filter({ hasText: "中信装备" });
    await expect(mirror).toBeVisible();
    if (await button(mirror, c.r5_demo_load).count()) {
      await button(mirror, c.r5_demo_load).click();
      const ready = request(admin.page, "capabilities/demo.manage_pack:invoke");
      await button(admin.page.getByRole("dialog"), c.r5_demo_confirm).click();
      const loaded = await ready;
      expect(loaded.status(), await loaded.text()).toBe(200);
    }
    await expect(
      mirror.getByText(c.r5_demo_ready, { exact: true }),
    ).toBeVisible();
    for (const [signed, role] of [
      [analyst, "analyst"],
      [viewer, "viewer"],
    ]) {
      await signed.page.goto("/demo-space");
      await signed.page
        .getByRole("combobox", { name: c.r5_demo_persona })
        .click();
      await signed.page
        .locator(".ant-select-dropdown:visible")
        .getByText(terms.roles[role], { exact: true })
        .click();
      await button(
        signed.page.getByRole("row").filter({ hasText: "中信装备" }),
        c.r5_demo_enter,
      ).click();
      await expect(signed.page).toHaveURL(
        (u) => u.pathname === "/ontology/objects",
      );
      await signed.page.goto("/");
      const session = await read(signed.page, "/api/auth/session");
      expect(session.workspace.tenant_id).toBe("demo-eqp");
      expect(session.user.role).toBe(role);
      expect(session.permissions.can_edit).toBe(false);
    }
    const page = analyst.page,
      entry = entryBox(page);
    await entry.fill("保证金退还");
    await entry.press("Enter");
    await expect(page).toHaveURL(
      (u) =>
        u.pathname === "/ontology/catalog" &&
        u.searchParams.get("q") === "保证金退还",
    );
    await page.goto("/");
    const startedAt = Date.now();
    const sentence = "我想让 AI 帮我们盯住保证金退还。";
    await entry.fill(sentence);
    await entry.press("Enter");
    const form = page.getByRole("dialog", { name: c.r6_scene_start });
    await expect(form.getByRole("textbox")).toHaveValue(sentence);
    await expect(button(form, words.asMaterial)).toBeVisible();
    const started = request(page, "capabilities/scenario.propose:invoke");
    await button(form, words.startGuide).click();
    const result = await started;
    expect(result.status(), await result.text()).toBe(200);
    const { scenario_id } = (await result.json()).data;
    await expect(page).toHaveURL(
      (u) => u.pathname === "/build/scenarios/" + scenario_id + "/guide",
    );
    await expect(page.getByRole("heading", { name: c.r8_guide })).toBeVisible();
    await expect(
      page.getByText(
        words.sceneStep.replace("{step}", "1").replace("{name}", c.r6_step1),
      ),
    ).toBeVisible();
    await expect(
      page.getByRole("heading", { name: "什么事情发生时，这项办理就开始了？" }),
    ).toBeVisible();
    await page.getByLabel(c.r8_narrative).fill("经办人收到保证金到期通知。");
    const recording = request(
      page,
      "capabilities/scenario.guide_record:invoke",
    );
    await button(page, c.r12_answer_guide_question).click();
    expect((await recording).status()).toBe(200);
    const nextQuestion = page.getByRole("heading", {
      name: "看到什么结果，经办人就可以结束这项办理？",
    });
    await expect(nextQuestion).toBeVisible();
    await page.reload();
    await expect(
      page.getByText("经办人收到保证金到期通知。", { exact: true }),
    ).toBeVisible();
    await expect(nextQuestion).toBeVisible();
    await shot(page, "scenario-guide");
    await completeGuide(page, scenario_id, startedAt);
    await viewer.page.goto("/build/scenarios/" + scenario_id + "/guide");
    await expect(
      viewer.page.getByText("经办人收到保证金到期通知。"),
    ).toHaveCount(0);
    await expect(button(viewer.page, c.r12_answer_guide_question)).toHaveCount(
      0,
    );
    await page.goto("/");
    const reopen = page.getByRole("link", { name: "保证金退还", exact: true });
    await expect(reopen).toHaveAttribute(
      "href",
      "/build/scenarios/" + scenario_id + "/guide",
    );
  } finally {
    await Promise.all([
      admin.context.close(),
      analyst.context.close(),
      viewer.context.close(),
    ]);
  }
});

test("R12 reader guide keeps a contributor's original statement separate from registered steps", async ({
  browser,
}) => {
  const admin = await login(browser, "admin");
  const owner = await person(browser, admin.page, "analyst", "资料交接负责人");
  const member = await person(browser, admin.page, "analyst", "资料交接补充人");
  try {
    const own = owner.page,
      page = member.page;
    const session = await read(page, "/api/auth/session");
    const created = await capability(own, "scenario.propose", {
      title: "资料交接",
      proposition: "登记实际签收步骤。",
    });
    const ref = { scenario_id: created.data.scenario_id };
    const snapshot = async () =>
      (await capability(own, "scenario.get", ref)).data;
    async function setup(name, fields) {
      const record = await snapshot();
      await capability(own, "scenario." + name, {
        ...ref,
        version: record.state_version,
        ...fields,
      });
    }
    await setup("member_invite", {
      user_id: session.user.id,
      role: "contributor",
    });
    await setup("save", {
      proposition: "登记实际签收步骤。",
      goal: "核对签收记录。",
      scope_in: "本机构的签收事项。",
      start_event: "收到原件。",
      end_result: "回执归档。",
    });
    await page.goto("/build/scenarios/" + ref.scenario_id + "/guide");
    const guide = page
      .locator("section")
      .filter({
        has: page.getByRole("heading", { name: c.r8_guide, exact: true }),
      })
      .first();
    await expect(
      guide.getByRole("heading", { name: "开始办理后，经办人先做哪一步？" }),
    ).toBeVisible();
    await guide.getByLabel(c.r8_narrative).fill("我收到原件后先签收。");
    await expect(button(guide, "登记办理步骤")).toHaveCount(0);
    const result = request(page, "capabilities/scenario.guide_record:invoke");
    await button(guide, c.r8_save_original).click();
    expect((await result).status()).toBe(200);
    await expect(
      guide.getByText("我收到原件后先签收。", { exact: true }),
    ).toBeVisible();
    const state = await snapshot();
    expect(state.steps).toHaveLength(0);
    expect(state.decisions[0]).toMatchObject({
      speaker_id: session.user.id,
      text: "我收到原件后先签收。",
      is_decision: 0,
    });
    await expect(
      guide.getByRole("heading", { name: "开始办理后，经办人先做哪一步？" }),
    ).toBeVisible();
    await expect(button(guide, "登记办理步骤")).toHaveCount(0);
    await page.screenshot({
      path: resolve(evidence, "guide-contributor-original.png"),
    });
  } finally {
    await Promise.all([
      admin.context.close(),
      owner.context.close(),
      member.context.close(),
    ]);
  }
});
