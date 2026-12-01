import { writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { expect } from "./runtime.mjs";
import { button, c } from "./r3-support.mjs";
import { evidence } from "./fixture.mjs";

export async function completeGuide(page, sceneId, startedAt) {
  const guide = page
    .locator("section")
    .filter({
      has: page.getByRole("heading", { name: c.r8_guide, exact: true }),
    })
    .first();
  const field = guide.getByLabel(c.r8_narrative);
  const url = "/build/scenarios/" + sceneId + "/guide";
  const visibleQuestion = async (q) =>
    expect(guide.getByRole("heading", { name: q, exact: true })).toBeVisible();
  let decisions = 2; // the signed proposition and the first boundary answer
  async function save(capability, action) {
    const response = page.waitForResponse(
      (r) =>
        new URL(r.url()).pathname ===
          "/api/v2/capabilities/scenario." + capability + ":invoke" &&
        r.request().method() === "POST",
    );
    await action();
    const result = await response;
    expect(result.status(), await result.text()).toBe(200);
    await expect(page).toHaveURL((u) => u.pathname === url);
    decisions++;
  }
  async function choose(label, title) {
    await guide.getByRole("combobox", { name: label, exact: true }).click();
    await page
      .locator(".ant-select-dropdown:visible")
      .getByText(title, { exact: true })
      .click();
    await page.keyboard.press("Escape");
  }
  for (const [question, answer] of [
    ["看到什么结果，经办人就可以结束这项办理？", "财务核对到账回执并归档。"],
    ["本次先核对哪一类业务？", "本机构已到期的履约保证金。"],
    ["办完这件事，希望解决什么具体问题？", "逐笔查清到期后尚未退还的原因。"],
  ]) {
    await visibleQuestion(question);
    await field.fill(answer);
    await save("guide_record", () =>
      button(guide, c.r12_answer_guide_question).click(),
    );
  }
  await visibleQuestion("开始办理后，经办人先做哪一步？");
  const steps = [
    ["登记到期通知", "合同经办人"],
    ["核对到账凭证", "财务经办人"],
    ["归档签收回执", "档案经办人"],
  ];
  for (const [i, [name, actor]] of steps.entries()) {
    if (i) {
      await expect(
        guide.getByText("已登记 " + i + " 个办理步骤", { exact: true }),
      ).toBeVisible();
      await visibleQuestion("按已记录的顺序，接下来还有哪一步？");
    }
    await field.fill(name);
    await expect(button(guide, "登记办理步骤")).toBeVisible();
    if (i) await guide.getByLabel(c.r6_actor, { exact: true }).fill(actor);
    await save("panorama_update", () => button(guide, "登记办理步骤").click());
    if (!i) {
      await visibleQuestion("“登记到期通知”由谁经办？");
      await field.fill(actor);
      await save("panorama_update", () => button(guide, "登记经办方").click());
    }
  }
  async function advance(third = false) {
    await button(guide, third ? c.r6_next_build : c.r6_next).click();
    await save("advance", () => button(page, c.r6_confirm_action).click());
  }
  await visibleQuestion(
    "业务全景已经有步骤和经办方，现在开始梳理容易返工的问题吗？",
  );
  await advance();
  await visibleQuestion("已登记的办理步骤里，哪一步最容易耽误或返工？");
  const problem = "经办人要反复核对到账凭证。";
  await field.fill(problem);
  await expect(button(guide, c.r6_save_problem)).toBeDisabled();
  await choose(c.r6_select_step, steps[1][0]);
  await expect(button(guide, c.r6_save_problem)).toBeDisabled();
  await guide
    .getByRole("spinbutton", { name: c.r6_priority, exact: true })
    .fill("2");
  await save("problem_save", () => button(guide, c.r6_save_problem).click());
  await visibleQuestion("已登记优先问题，现在明确希望怎样用它来核对业务吗？");
  await advance();
  const question = "哪些到期保证金还缺到账凭证？";
  await visibleQuestion(
    "围绕“经办人要反复核对到账凭证”，经办人需要回答哪个问题？",
  );
  await field.fill(question);
  await expect(button(guide, c.r6_save_usage)).toBeDisabled();
  await choose(c.r6_select_problem, problem);
  await guide.getByRole("radio", { name: c.r6_check, exact: true }).check();
  await guide
    .getByLabel(c.r6_standard)
    .fill("列明合同、到期日及可复核的到账回执。");
  await guide
    .getByLabel(c.r6_decision, { exact: true })
    .fill("是否通知财务催办由负责人决定。");
  const viewport = page.viewportSize();
  await page.setViewportSize({
    width: viewport.width,
    height: Math.max(viewport.height, 1000),
  });
  await guide.getByRole("heading", { name: /围绕.*经办人需要回答/ }).click();
  await expect(page.locator(".ant-select-dropdown:visible")).toHaveCount(0);
  await button(guide, c.r6_save_usage).scrollIntoViewIfNeeded();
  await page.screenshot({
    path: resolve(evidence, "guide-register-usage.png"),
    animations: "disabled",
  });
  await page.setViewportSize(viewport);
  await save("usage_save", () => button(guide, c.r6_save_usage).click());
  await visibleQuestion("各项问题都有对应的用法，现在核对这些用法的依据吗？");
  await advance(true);
  await expect(
    guide.getByText("第 4 步 · " + c.r6_step4, { exact: true }),
  ).toBeVisible();
  const seconds = (Date.now() - startedAt) / 1000;
  const dossier = page.waitForResponse(
    (r) =>
      new URL(r.url()).pathname === "/api/v2/capabilities/scenario.get:invoke",
  );
  await page.reload();
  const state = (await (await dossier).json()).data;
  expect(state.current_step).toBe(4);
  expect(state.lifecycle).toBe("building");
  expect(
    state.steps.map((s) => [s.name, s.actors[0].note, s.confirmed]),
  ).toEqual(steps.map((s) => [...s, false]));
  expect(state.problems[0]).toMatchObject({
    title: problem,
    priority: 2,
    step_keys: [state.steps[1].key],
  });
  expect(state.usages[0]).toMatchObject({
    question,
    problem_ids: [state.problems[0].id],
    usage_type: "check",
    acceptance: { text: "列明合同、到期日及可复核的到账回执。" },
    human_decisions: ["是否通知财务催办由负责人决定。"],
  });
  expect(
    state.decisions.filter((s) => !s.is_decision).map((s) => s.text),
  ).toEqual(
    expect.arrayContaining([steps[0][0], steps[0][1], problem, question]),
  );
  await expect(
    guide.getByText("第 4 步 · " + c.r6_step4, { exact: true }),
  ).toBeVisible();
  await page.screenshot({ path: resolve(evidence, "guide-three-steps.png") });
  writeFileSync(
    resolve(evidence, "guide-journey.json"),
    JSON.stringify(
      {
        elapsed_seconds: seconds,
        confirmed_writes: decisions,
        dashboard_to_step: 4,
        steps: steps.length,
        problems: state.problems.length,
        usages: state.usages.length,
        global_build: false,
        input_via_browser: true,
      },
      null,
      2,
    ) + "\n",
  );
}
