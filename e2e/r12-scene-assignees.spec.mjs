import { resolve } from "node:path";
import { test, expect } from "./runtime.mjs";
import { evidence } from "./fixture.mjs";
import {
  button,
  c,
  createUser,
  initialPassword,
  login,
  loginCredentials,
  unique,
} from "./r3-support.mjs";

async function choose(page, label, name) {
  const input = page.getByRole("combobox", { name: label, exact: true });
  await page.locator(".ant-select").filter({ has: input }).click();
  if (await input.isEditable()) await page.keyboard.insertText(name);
  await page
    .locator(".ant-select-dropdown:visible")
    .getByText(name, { exact: true })
    .last()
    .click();
}
async function expand(page, name) {
  const details = page
    .locator("details")
    .filter({ has: page.locator("summary").filter({ hasText: name }) });
  if (!(await details.evaluate((row) => row.open)))
    await details.locator("summary").click();
  return details;
}
const saveShot = (page, name) =>
  page.screenshot({
    path: resolve(evidence, "r12-u10-" + name + ".png"),
    animations: "disabled",
  });

test("R12 场景请教按姓名确认、正式发送、同名选择与任务人员范围", async ({
  browser,
}) => {
  const { page, context } = await login(browser, "superadmin");
  const finance = unique("r12.finance"),
    peer = unique("r12.coauthor"),
    name = "财务部王某";
  const recipient = await browser.newContext({
    baseURL: process.env.E2E_BASE_URL,
    viewport: { width: 1366, height: 768 },
  });
  try {
    await createUser(page, finance, { name, role: "analyst", org: "hq" });
    await createUser(page, peer, { name, role: "modeler", org: "hq" });
    const financePage = await recipient.newPage();
    await loginCredentials(financePage, finance, initialPassword);
    await page.goto("/build/scenarios");
    await page.locator("summary").filter({ hasText: c.r6_scene_start }).click();
    await page
      .getByLabel(c.r6_scene_name, { exact: true })
      .fill("保证金退还审批会商");
    await page
      .getByLabel(c.r6_proposition, { exact: true })
      .fill("请财务核实保证金退还审批的现行依据");
    await button(page, c.r6_scene_start).click();
    await expect(page.getByLabel(c.r6_goal, { exact: true })).toBeVisible();
    const studio = page.url();
    async function invite(member, role) {
      await expand(page, c.r6_members);
      await choose(page, c.r6_select_person, name + "（" + member + "）");
      await choose(page, c.r6_my_role, role);
      await button(page, c.r6_invite).click();
      await button(page, c.r6_confirm_action).click();
      await expect(page.getByText(c.r6_saved, { exact: true })).toBeVisible();
    }
    await invite(finance, c.r6_contributor);
    await page.getByRole("link", { name: c.r8_guide, exact: true }).click();
    await page
      .getByRole("link", { name: c.r8_scene_assistant, exact: true })
      .click();
    const question = "请财务部的王某帮忙确认退还审批的规定。";
    await page.getByLabel(c.r7_question, { exact: true }).fill(question);
    await button(page, c.r7_send).click();
    await expect(button(page, c.r7_confirm)).toBeEnabled({ timeout: 65000 });
    await expect(
      page.getByText(c.r8_ask_who + " · " + name, { exact: true }),
    ).toBeVisible();
    await expect(
      page.getByText(c.r8_question + " · 保证金退还审批需要哪份依据？", {
        exact: true,
      }),
    ).toBeVisible();
    await saveShot(page, "named-confirmation");
    await button(page, c.r7_confirm).click();
    const draftLink = page.getByRole("link", { name: c.r8_send, exact: true });
    await expect(draftLink).toBeVisible({ timeout: 30000 });
    await draftLink.click();
    await expect(page).toHaveURL(/\/guide(?:\?[^#]*)?#ask-ASK-/);
    const draft = page.getByRole("article").filter({
      has: page.getByRole("heading", {
        name: "保证金退还审批需要哪份依据？",
        exact: true,
      }),
    });
    await expect(
      draft.getByText(c.r8_ask_who + " · " + name, { exact: true }),
    ).toBeVisible();
    await button(draft, c.r8_send).click();
    await button(page, c.r6_confirm_action).click();
    await expect(button(draft, c.r8_send)).toHaveCount(0);
    await financePage.goto("/");
    const inbox = financePage.getByRole("link", {
      name: /保证金退还审批会商.*保证金退还审批需要哪份依据/,
    });
    await expect(inbox).toBeVisible();
    await inbox.click();
    const received = financePage.getByRole("article").filter({
      has: financePage.getByRole("heading", {
        name: "保证金退还审批需要哪份依据？",
        exact: true,
      }),
    });
    await received
      .getByLabel(c.r8_answer)
      .fill("请留存合同、验收单和财务审批记录。");
    await button(received, c.r8_reply).click();
    await button(financePage, c.r6_confirm_action).click();
    await expect(received.getByText(new RegExp(c.r8_answered))).toBeVisible();
    await saveShot(financePage, "finance-reply");

    await page.goto(studio);
    await invite(peer, c.r6_builder);
    const tasks = await expand(page, c.r6_task_center);
    await tasks
      .locator(".ant-select")
      .filter({
        has: page.getByRole("combobox", { name: c.r6_owner, exact: true }),
      })
      .click();
    const options = page.locator(
      ".ant-select-dropdown:visible .ant-select-item-option-content",
    );
    await expect(options.filter({ hasText: peer })).toBeVisible();
    await expect(options.filter({ hasText: finance })).toHaveCount(0);
    await saveShot(page, "task-assignees");
    await page.keyboard.press("Escape");
    await page.getByRole("link", { name: c.r8_guide, exact: true }).click();
    await page
      .getByRole("link", { name: c.r8_scene_assistant, exact: true })
      .click();
    await page.getByLabel(c.r7_question, { exact: true }).fill(question);
    await button(page, c.r7_send).click();
    await expect(
      page.getByText(/请在“选择业务操作”中选择“草拟成员请教”/),
    ).toBeVisible({ timeout: 65000 });
    await expect(button(page, c.r7_confirm)).toHaveCount(0);
    await choose(page, c.r7_operation, "草拟成员请教");
    await page
      .getByLabel(c.r8_question, { exact: true })
      .fill("请确认电子审批记录的存放位置。");
    await page.getByLabel(c.r8_why, { exact: true }).fill("补齐退还审批档案。");
    await page
      .locator(".ant-select")
      .filter({
        has: page.getByRole("combobox", { name: c.r8_ask_who, exact: true }),
      })
      .click();
    await expect(options.filter({ hasText: finance })).toBeVisible();
    await expect(options.filter({ hasText: peer })).toBeVisible();
    await saveShot(page, "same-name-picker");
    await options.filter({ hasText: peer }).click();
    const compose = page
      .locator("form")
      .filter({
        has: page.getByRole("combobox", { name: c.r7_operation, exact: true }),
      });
    const submit = compose.locator("button[type=submit]");
    await expect(submit).toBeEnabled();
    await expect(submit).toHaveAccessibleName(c.r7_send);
    await submit.click();
    await expect(
      page.getByText(c.r8_ask_who + " · " + name + "（" + peer + "）", {
        exact: true,
      }),
    ).toBeVisible({ timeout: 30000 });
    await button(page, c.r7_confirm).click();
    await expect(draftLink).toHaveCount(2, { timeout: 30000 });
    await draftLink.last().click();
    const selected = page.getByRole("article").filter({
      has: page.getByRole("heading", {
        name: "请确认电子审批记录的存放位置。",
        exact: true,
      }),
    });
    await expect(
      selected.getByText(c.r8_ask_who + " · " + name + "（" + peer + "）", {
        exact: true,
      }),
    ).toBeVisible();
  } finally {
    await recipient.close();
    await context.close();
  }
});
