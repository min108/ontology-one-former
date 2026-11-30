import { test, expect } from "./runtime.mjs";
import { button, login, read, terms, unique } from "./r3-support.mjs";

test("R12 共建专题与工作任务从原书签创建、筛选和继续办理", async ({ browser }) => {
  const { page, context } = await login(browser, "modeler");
  const t = terms.workProjects;
  const name = unique("单位签收共建"), taskName = unique("核对三月原始交单");
  try {
    await page.goto("/projects?source=user&mode=co_build");
    await expect(page.locator("[data-page-title]")).toHaveText(t.projects);
    await button(page, t.new).click();
    let dialog = page.getByRole("dialog");
    await dialog.getByLabel(t.name).fill(name);
    await dialog.getByLabel(t.objective).fill("整理三月签收清单");
    await dialog.getByLabel(t.scope).fill("限两家单位的本期原件");
    await dialog.getByLabel(t.organizer).fill("资料经办人");
    await dialog.getByLabel(t.outputs).fill("核对底稿；原件目录");
    await button(dialog, t.createCo).click();
    await expect(page.getByRole("heading", { name, exact: true })).toBeVisible();
    const pid = new URL(page.url()).pathname.split("/").pop();
    const project = (await read(page, "/api/projects/" + pid + "/workspace")).entity;
    expect(project.payload.expected_outputs).toEqual(["核对底稿", "原件目录"]);
    expect(project.payload.owner).toBe("资料经办人");
    await button(page, "分解任务").first().click();
    dialog = page.getByRole("dialog");
    await dialog.getByLabel("任务名称").fill(taskName);
    await dialog.getByLabel("具体办理要求").fill("逐行核对签收人与归档原件，保留出处。");
    await dialog.getByLabel("责任人").fill("资料经办人");
    await button(dialog, "确认建立任务").click();
    await expect(dialog).not.toBeVisible();
    const tasks = (await read(page, "/api/projects/" + pid + "/workspace")).tasks;
    const task = tasks.find((r) => r.title === taskName);
    expect(task.payload.project_id).toBe(pid);
    await page.goto("/work?" + new URLSearchParams({ q: name, type: task.payload.task_type, status: "active", task: task.id }));
    await expect(page.locator("[data-page-title]")).toHaveText(t.work);
    await expect(page.locator("[data-split-main]").getByRole("heading", { name: taskName })).toBeVisible();
    await expect(page.locator("[data-split-main]").getByRole("link", { name, exact: true })).toHaveAttribute("href", "/projects/" + pid);
    await page.getByRole("link", { name: t.taskDetail }).click();
    await expect(page).toHaveURL((u) => u.pathname === "/tasks/" + task.id);
    await expect(page.getByRole("heading", { name: taskName, exact: true }).first()).toBeVisible();
    await page.goto("/projects?" + new URLSearchParams({ mode: "co_build", source: "user", q: name }));
    const row = page.getByRole("article").filter({ has: page.getByRole("link", { name, exact: true }) });
    await expect(row).toContainText("0 / 1");
    await expect(page.getByRole("article")).toHaveCount(1);
    await page.goto("/projects?mode=special_review");
    await button(page, t.new).click();
    dialog = page.getByRole("dialog");
    const special = unique("三月专项归集");
    await dialog.getByLabel(t.name).fill(special);
    await dialog.getByLabel(t.organizer).fill("专项经办人");
    await dialog.getByLabel(t.objective).fill("核对原始文件的出处");
    await dialog.getByLabel(t.scope).fill("本期三月原件");
    await dialog.getByLabel(t.period).fill("三月");
    await button(dialog, t.createSpecial).click();
    await expect(page).toHaveURL((u) => u.pathname.startsWith("/build/specials/") && u.searchParams.get("panel") === "materials");
    const sid = new URL(page.url()).pathname.split("/").pop();
    const record = (await read(page, "/api/special-projects/" + sid + "/workspace")).project;
    expect([record.title, record.payload.owner, record.payload.work_period, record.payload.original_work_status])
      .toEqual([special, "专项经办人", "三月", t.originalDone]);
  } finally {
    await context.close();
  }
});
