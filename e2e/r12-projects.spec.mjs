import { writeFile } from "node:fs/promises";
import { test, expect } from "./runtime.mjs";
import { button, login, read, terms, unique } from "./r3-support.mjs";

test("R12 共建专题与工作任务从原书签创建、筛选和继续办理", async ({
  browser,
}) => {
  const { page, context } = await login(browser, "modeler");
  const t = terms.workProjects;
  const name = unique("单位签收共建"),
    taskName = unique("核对三月原始交单");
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
    await expect(
      page.getByRole("heading", { name, exact: true }),
    ).toBeVisible();
    const pid = new URL(page.url()).pathname.split("/").pop();
    const project = (await read(page, "/api/projects/" + pid + "/workspace"))
      .entity;
    expect(project.payload.expected_outputs).toEqual(["核对底稿", "原件目录"]);
    expect(project.payload.owner).toBe("资料经办人");
    await button(page, "分解任务").first().click();
    dialog = page.getByRole("dialog");
    await dialog.getByLabel("任务名称").fill(taskName);
    await dialog
      .getByLabel("具体办理要求")
      .fill("逐行核对签收人与归档原件，保留出处。");
    await dialog.getByLabel("责任人").fill("资料经办人");
    await button(dialog, "确认建立任务").click();
    await expect(dialog).not.toBeVisible();
    const tasks = (await read(page, "/api/projects/" + pid + "/workspace"))
      .tasks;
    const task = tasks.find((r) => r.title === taskName);
    expect(task.payload.project_id).toBe(pid);
    await page.goto(
      "/work?" +
        new URLSearchParams({
          q: name,
          type: task.payload.task_type,
          status: "active",
          task: task.id,
        }),
    );
    await expect(page.locator("[data-page-title]")).toHaveText(t.work);
    await expect(
      page
        .locator("[data-split-main]")
        .getByRole("heading", { name: taskName }),
    ).toBeVisible();
    await expect(
      page
        .locator("[data-split-main]")
        .getByRole("link", { name, exact: true }),
    ).toHaveAttribute("href", "/projects/" + pid);
    await page.getByRole("link", { name: t.taskDetail }).click();
    await expect(page).toHaveURL((u) => u.pathname === "/tasks/" + task.id);
    await expect(
      page.getByRole("heading", { name: taskName, exact: true }).first(),
    ).toBeVisible();
    await page.goto(
      "/projects?" +
        new URLSearchParams({ mode: "co_build", source: "user", q: name }),
    );
    const row = page
      .getByRole("article")
      .filter({ has: page.getByRole("link", { name, exact: true }) });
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
    await expect(page).toHaveURL(
      (u) =>
        u.pathname.startsWith("/build/specials/") &&
        u.searchParams.get("panel") === "materials",
    );
    const sid = new URL(page.url()).pathname.split("/").pop();
    const record = (
      await read(page, "/api/special-projects/" + sid + "/workspace")
    ).project;
    expect([
      record.title,
      record.payload.owner,
      record.payload.work_period,
      record.payload.original_work_status,
    ]).toEqual([special, "专项经办人", "三月", t.originalDone]);
  } finally {
    await context.close();
  }
});

test("R12 共建档案分人签核任务、锁定交付版本和归档专题", async ({
  browser,
}) => {
  const writer = await login(browser, "modeler");
  const auditor = await login(browser, "reviewer");
  const p = writer.page,
    r = auditor.page,
    t = terms.workProjects;
  const pageErrors = [];
  for (const page of [p, r])
    page.on("pageerror", (error) => pageErrors.push(error.message));
  const { capability } = await import("./r4b-search-support.mjs");
  const invoke = async (client, name, body) =>
    (await capability(client, name, body)).data;
  const title = unique("签收月档"),
    taskName = unique("查阅签收凭证");
  try {
    const project = (
      await invoke(p, "element.create_draft", {
        kind: "project",
        title,
        summary: "核对三份原始回单",
        payload: { project_mode: "co_build" },
      })
    ).entity;
    const task = await invoke(p, "work.task_create", {
      entity_id: project.id,
      version: project.version,
      title: taskName,
      task_type: "impact_review",
      instruction: "核对本月签收名单和凭证",
    });
    const source = (
      await invoke(p, "element.create_draft", {
        kind: "knowledge",
        title: unique("原件核对经验"),
        summary: "附签收底稿",
        payload: { content: "确认登记日和原件签收日一致。" },
      })
    ).entity;
    await invoke(p, "work.object_link", {
      entity_id: task.id,
      version: task.version,
      target_id: source.id,
      role: "work_object",
      required: true,
    });
    const api = "/api/tasks/" + task.id + "/workspace",
      record = async (client = p) => (await read(client, api)).entity;
    await p.goto("/build/tasks/" + task.id);
    await expect(p.locator("[data-page-title]")).toHaveText(taskName);
    const decide = async (client, action, note) => {
      await button(client, t.actionLabels[action]).click();
      const dialog = client.getByRole("dialog", {
        name: t.actionLabels[action],
      });
      if (note) await dialog.getByLabel(t.reason, { exact: true }).fill(note);
      await button(dialog, t.actionLabels[action]).click();
      await expect(dialog).toHaveCount(0);
    };
    await decide(p, "claim", "");
    await expect.poll(async () => (await record()).status).toBe("active");
    const editor = await record();
    for (const c of editor.payload.checklist) {
      const check = p.getByRole("checkbox", { name: new RegExp(c.item) });
      await check.check();
      await expect(check).toBeChecked();
    }
    await button(p, t.mark).click();
    await expect(button(p, t.unmark)).toBeVisible();
    const note = "三份签收记录已逐份查阅，依据随任务一并送审。";
    await p.getByLabel(t.outcome, { exact: true }).fill(note);
    await button(p, t.saveDelivery).click();
    await expect
      .poll(async () => (await record()).payload.delivery_note)
      .toBe(note);
    await decide(p, "submit", "请独立核对签收依据。");
    await expect(
      p.getByRole("heading", { name: t.submission, exact: true }),
    ).toBeVisible();
    const snapshot = (await record()).payload.delivery_snapshot;
    expect(snapshot).toEqual([
      {
        id: source.id,
        title: source.title,
        kind: "knowledge",
        version: source.version,
        role: "work_object",
      },
    ]);
    await expect(button(p, t.actionLabels.approve)).toHaveCount(0);
    await r.goto("/tasks/" + task.id);
    await expect(
      r.getByRole("heading", { name: taskName, exact: true }),
    ).toBeVisible();
    await decide(r, "approve", "交付说明和签收依据一致。");
    await p.reload();
    await decide(p, "complete", "按独立审核过的版本交付。");
    expect((await record()).payload.delivery_snapshot).toEqual(snapshot);
    await p.goto("/projects/" + project.id + "?task_type=impact_review");
    await expect(
      p.getByRole("link", { name: taskName, exact: true }),
    ).toBeVisible();
    await button(p, t.archiveAction).click();
    const dialog = p.getByRole("dialog", { name: t.archiveAction });
    await dialog
      .getByLabel(t.reason, { exact: true })
      .fill("本月签收专题全部办结。");
    await button(dialog, t.archiveAction).click();
    await expect(dialog).toHaveCount(0);
    await expect(button(p, t.reopenProject)).toBeVisible();
    const final = await read(p, "/api/projects/" + project.id + "/workspace");
    expect(final.progress).toBe(100);
    expect(final.entity.status).toBe("archived");
    expect(
      final.tasks.find((x) => x.id === task.id).payload.delivery_note,
    ).toBe(note);
    expect(pageErrors).toEqual([]);
  } catch (error) {
    const path = test.info().outputPath("work-dossier-page.txt");
    await writeFile(
      path,
      [
        new URL(p.url()).pathname,
        ...pageErrors,
        await p.locator("body").ariaSnapshot(),
      ].join("\n"),
    );
    await test
      .info()
      .attach("work-dossier-page", { path, contentType: "text/plain" });
    throw error;
  } finally {
    await writer.context.close();
    await auditor.context.close();
  }
});
