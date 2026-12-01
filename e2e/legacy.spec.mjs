import { mkdirSync } from "node:fs";
import { resolve } from "node:path";
import { test, expect } from "./runtime.mjs";
import {
  authDirectory,
  evidence,
  legacyRoutes,
  roles,
  target,
} from "./fixture.mjs";

for (const role of roles) {
  test.describe(`${role}: retained 0.7.0 pages`, () => {
    test.use({ storageState: resolve(authDirectory, `${role}.json`) });
    for (const [key, path] of legacyRoutes) {
      test(`${key} opens with real APIs and no browser errors`, async ({
        page,
      }, testInfo) => {
        const errors = [];
        const failures = [];
        page.on("pageerror", (error) => errors.push(error.message));
        page.on("console", (message) => {
          if (message.type() === "error") errors.push(message.text());
        });
        page.on("response", (response) => {
          if (
            new URL(response.url()).pathname.startsWith("/api/") &&
            response.status() >= 400
          ) {
            failures.push(
              `${response.status()} ${new URL(response.url()).pathname}`,
            );
          }
        });
        page.on("requestfailed", (request) => {
          // Route navigation deliberately aborts obsolete requests; all other failures matter.
          if (!request.failure()?.errorText.includes("ERR_ABORTED"))
            failures.push(request.url());
        });
        await page.goto(path);
        await page.waitForLoadState("networkidle");
        const content = page.locator("main").first();
        await expect(content).toBeVisible();
        await expect(content.locator("h1, h2, h3").first()).toHaveText(/\S/);
        await expect(
          page.getByText("内容暂时未能加载", { exact: true }),
        ).toHaveCount(0);
        await expect(
          page.getByText("没有找到这个页面", { exact: true }),
        ).toHaveCount(0);
        if (target === "foundation") {
          if (key === "integration-applications") {
            await expect(
              page.locator('[data-page-template="list"]'),
            ).toBeVisible();
            await expect(page.locator("[data-page-header]")).toHaveCount(1);
            await expect(page.locator("[data-page-title]")).toHaveText(
              "集成应用",
            );
          } else if (["assets","asset","collection"].includes(key)) {
            await expect(page.locator('[data-page-header]')).toHaveCount(1);
            if (key === "assets") {
              await expect(page.getByRole("heading", {name:"业务资产",exact:true})).toBeVisible();
              await expect(page.getByRole("radiogroup", {name:"资产类型"})).toBeVisible();
            } else if (key === "asset") {
              await expect(page.getByRole("button", {name:"修订历史",exact:true})).toBeVisible();
            } else {
              await expect(page.getByRole("heading",{name:"阅读目录",exact:true})).toBeVisible();
            }
          } else if (key === "project" || key === "task") {
            await expect(content.locator('[data-page-template="archive"]')).toBeVisible();
            await expect(content.locator("[data-page-title]")).toHaveText(/\S/);
            await expect(content.getByRole("heading",{name:key==="project"?"任务分解与办理":"办理指引与核对项",exact:true})).toBeVisible();
            await expect(content.getByRole("heading",{name:key==="project"?"推进记录":"办理记录",exact:true})).toBeVisible();
          } else if (key === "datasets") {
            await expect(content.locator('[data-page-template="list"]')).toBeVisible();
            await expect(content.locator('[data-page-title]')).toHaveText("数据台账导入");
            await expect(content.getByRole("searchbox", {name:"搜索台账"})).toBeVisible();
            await expect(content.getByRole("combobox", {name:"按单位筛选"})).toBeVisible();
            await expect(content.locator('[data-ledger-entries] [data-ledger-entry]')).toHaveCount(2);
          } else if (key === "materials") {
            await expect(page.locator('[data-page-template="list"] [data-page-title]')).toHaveText("素材整理");
            await expect(content.getByRole("searchbox", {name:"搜索材料名称或摘要",exact:true})).toBeVisible();
            await expect(content.getByRole("combobox", {name:"整理状态",exact:true})).toBeVisible();
            await expect(content.getByRole("combobox", {name:"材料来源",exact:true})).toBeVisible();
          } else if (key === "impact") {
            const content = page.locator('[data-page-template="workbench"]');
            await expect(content.locator("[data-page-title]")).toHaveText("变更复核");
            await expect(content.getByRole("searchbox", {name: "搜索变化来源",exact:true})).toBeVisible();
          } else if (key === "projects" || key === "work") {
            await expect(page.locator("[data-page-title]")).toHaveText(key === "projects" ? "专题工作室" : "我的工作台");
            await expect(content.getByRole("combobox", { name: key === "projects" ? "工作方式" : "办理状态", exact: true })).toBeVisible();
            await expect(content.getByRole("combobox", { name: key === "projects" ? "业务领域" : "任务类型", exact: true })).toBeVisible();
            await expect(content.getByRole("searchbox", { name: key === "projects" ? "搜索专题" : "搜索待办", exact: true })).toBeVisible();
          } else if (key === "briefing") {
            await expect(page.locator('[data-page-template="workbench"]')).toBeVisible();
            await expect(page.locator("[data-page-title]")).toHaveText("业务汇报导览");
            await expect(content.getByRole("heading", { name: "可查阅的成果", exact: true })).toBeVisible();
            await expect(content.getByRole("link", { name: "查阅已发布内容" })).toHaveAttribute("href", "/ontology/catalog");
            await expect(content.getByRole("link", { name: "领导导览", exact: true })).toHaveAttribute("href", "/showcase");
          } else if (key === "group") {
            await expect(page.locator('[data-page-template="workbench"]')).toBeVisible();
            await expect(page.locator('[data-page-title]')).toHaveText("集团大本体");
            await page.locator('a[href="/group/links"]').click();
            await expect(page.locator("[data-legacy-page]")).toBeVisible();
          } else if (key === "applications") {
            await expect(page).toHaveURL((url) => url.pathname === "/apply/assistant");
            await expect(page.getByRole("heading",{name:"应用助手",exact:true})).toBeVisible();
            await page.locator('a[href="/apply/assistant?workflow=source_report"]').click();
            await expect(page.locator("[data-legacy-page]")).toBeVisible();
          } else {
            await expect(page.locator("[data-legacy-page]")).toBeVisible();
          }
        }
        await page.evaluate(() => document.fonts.ready);
        const directory = resolve(evidence, "screenshots", role);
        mkdirSync(directory, { recursive: true });
        const screenshot = resolve(directory, `${key}.png`);
        await page.screenshot({
          path: screenshot,
          fullPage: true,
          animations: "disabled",
        });
        await testInfo.attach("page", {
          path: screenshot,
          contentType: "image/png",
        });
        expect(failures, "All business requests must succeed").toEqual([]);
        expect(errors, "No console or uncaught errors").toEqual([]);
      });
    }
  });
}
