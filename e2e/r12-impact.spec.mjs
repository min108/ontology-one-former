import { test, expect } from "./runtime.mjs";
import { button, login, read, terms, unique } from "./r3-support.mjs";
import { capability } from "./r4b-search-support.mjs";

test("R12 变更复核沿两段已审关系建立同一份版本任务", async ({ browser }) => {
  const builder = await login(browser, "modeler");
  const reviewer = await login(browser, "reviewer");
  const p = reviewer.page,
    labels = terms.impactWork;
  const invoke = async (page, id, args) =>
    (await capability(page, id, args)).data;
  try {
    const rows = [];
    for (const title of ["签收制度", "台账填写说明", "季度对账结论"]) {
      const response = await invoke(builder.page, "element.create_draft", {
        kind: "knowledge",
        title: unique(title),
        summary: "按季度核对已签名的回执",
        payload: { content: "回执日期按原件登记。" },
      });
      rows.push(response.entity);
    }
    const [source, middle, last] = rows;
    for (const [left, right] of [
      [source, middle],
      [middle, last],
    ]) {
      const edge = await invoke(builder.page, "relation.propose", {
        source: left.id,
        target: right.id,
        type: "supports",
        reason: "该台账用于支持季度核对",
      });
      await invoke(p, "relation.decide", {
        relation_id: edge.id,
        status: "confirmed",
        reason: "按原件确认依据",
      });
    }
    const href =
      "/impact?" +
      new URLSearchParams({
        node: source.id,
        depth: "2",
        level: "indirect",
        relation_status: "confirmed",
      });
    await builder.page.goto(href);
    await expect(
      builder.page.getByRole("link", { name: last.title, exact: true }),
    ).toBeVisible();
    await expect(button(builder.page, labels.assign)).toHaveCount(0);
    await p.goto(href);
    await expect(p.locator("[data-page-title]")).toHaveText(labels.title);
    await p.getByText(labels.paths + " (1)", { exact: true }).click();
    await expect(
      p.getByRole("link", { name: middle.title, exact: true }).first(),
    ).toBeVisible();
    await p.getByRole("checkbox", { name: last.title, exact: true }).check();
    await button(p, labels.assign).click();
    const form = p.getByRole("dialog", { name: labels.assign });
    await form.getByLabel(labels.reason, { exact: true }).fill("签收制度换版");
    await form
      .getByLabel(labels.requirements, { exact: true })
      .fill("核对本期原件和支撑台账");
    await form.getByLabel(labels.owner, { exact: true }).fill("签收核对岗位");
    await button(form, labels.assign).click();
    await expect(form).toHaveCount(0);
    const result = p.getByRole("region", { name: labels.receipt });
    await expect(result).toContainText(labels.created + " 1");
    const task = result.getByRole("link").first();
    const target = await task.getAttribute("href");
    expect(target).toMatch(/^\/tasks\/TASK-IMPACT-/);
    const original = await read(
      p,
      "/api/impact/history?source_id=" + encodeURIComponent(source.id),
    );
    expect(original.items).toHaveLength(1);
    const row = original.items[0];
    expect(target).toBe("/tasks/" + row.id);
    expect(row.payload.target_snapshot.id).toBe(last.id);
    expect(row.payload.relation_paths[0].map((edge) => edge.to_id)).toEqual([
      middle.id,
      last.id,
    ]);
    await p.goto(href + "&tab=history");
    await p.getByRole("link", { name: row.title, exact: true }).click();
    await expect(p.locator("[data-page-title]")).toHaveText(row.title);
    await expect(
      p.getByRole("heading", { name: terms.workProjects.impact }),
    ).toBeVisible();
    await expect(
      p.getByRole("link", { name: last.title, exact: true }).first(),
    ).toBeVisible();
  } finally {
    await builder.context.close();
    await reviewer.context.close();
  }
});
