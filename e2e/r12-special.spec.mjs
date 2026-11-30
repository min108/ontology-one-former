import { test, expect } from "./runtime.mjs";
import { c, login, read, terms, unique } from "./r3-support.mjs";

async function write(person, method, url, options) {
  const session = await read(person, "/api/auth/session");
  const response = await person.request.fetch(url, {
    method,
    ...options,
    headers: {
      "X-CSRF-Token": session.csrf_token,
      "X-Workspace-Id": session.workspace.tenant_id,
    },
  });
  expect(response.ok(), await response.text()).toBeTruthy();
  return response.json();
}

test("R12 专项冻结交付可从旧书签下载三种文件，业务汇报显示本机构成果", async ({
  browser,
}) => {
  const owner = await login(browser, "modeler");
  const reviewer = await login(browser, "reviewer");
  const page = owner.page;
  try {
    const { project } = await write(page, "POST", "/api/special-projects", {
      data: {
        title: unique("到期承兑专项"),
        scope: "核对已归集的本期签收件",
        original_work_conclusion: "签收日期已按原件记录。",
      },
    });
    const base = "/api/special-projects/" + project.id;
    const source = await write(page, "POST", "/api/materials/upload", {
      multipart: {
        file: {
          name: "签收件.txt",
          mimeType: "text/plain",
          buffer: Buffer.from("本期资料以签收原件为准。"),
        },
      },
    });
    await write(page, "POST", base + "/materials", {
      data: {
        material_ids: [source.id],
        registration: {
          category: "working_paper",
          disposition: "usable",
          reviewed: true,
          classification_confirmed: true,
        },
      },
    });
    const { entity } = await write(page, "POST", base + "/matters", {
      data: { title: "次年到期票据" },
    });
    await write(reviewer.page, "PATCH", base + "/matters/" + entity.id, {
      data: {
        review_state: "excluded",
        review_note: "次年到期，归入下一核对期间。",
      },
    });
    const archived = await write(reviewer.page, "POST", base + "/deliveries", {
      data: { note: "经核对，归集清单与签收件一致。", archive: true },
    });
    await page.goto("/projects/" + project.id + "?panel=delivery");
    const url = base + "/deliveries/" + archived.id + "/export";
    for (const [name, format] of [
      ["交付报告", "html"],
      ["完整清单", "json"],
      ["下载 Word", "docx"],
    ]) {
      const link = page.getByRole("link", { name, exact: true });
      await expect(link).toBeVisible();
      const href = new URL(await link.getAttribute("href"), page.url());
      expect(href.pathname).toBe(url);
      expect(href.searchParams.get("format") ?? "html").toBe(format);
      const ready = page.waitForEvent("download");
      await link.click();
      const download = await ready;
      expect(download.suggestedFilename()).toBe(
        "special-delivery-v1." + format,
      );
      expect(await download.failure()).toBeNull();
    }
    await page.goto("/briefing");
    await expect(
      page.getByRole("heading", { name: c.home_briefing, exact: true }),
    ).toBeVisible();
    await expect(
      page.getByRole("heading", { name: c.r11_reports, exact: true }),
    ).toBeVisible();
    await page
      .getByRole("link", { name: c.r11_tour, exact: true })
      .last()
      .click();
    await expect(page).toHaveURL(/\/showcase/);
  } finally {
    await Promise.all([owner.context.close(), reviewer.context.close()]);
  }
});

test("R12 管理员下载六份模拟原件并归档恢复相同编号", async ({ browser }) => {
  const { page, context } = await login(browser, "superadmin");
  try {
    await page.goto("/admin/demo");
    await page.getByText(c.r5_demo_micro, { exact: true }).click();
    const samples = page.locator("#demo");
    await samples.getByText(c.r12_sample_files, { exact: true }).click();
    const files = samples.locator("a[download]");
    await expect(files).toHaveCount(6);
    for (const file of await files.all()) {
      const downloading = page.waitForEvent("download");
      await file.click();
      const received = await downloading;
      expect(received.suggestedFilename()).toMatch(/\.(md|csv)$/);
      expect(await received.failure()).toBeNull();
      const stream = await received.createReadStream();
      const chunks = [];
      for await (const chunk of stream) chunks.push(chunk);
      expect(
        Buffer.concat(chunks).toString("utf8").trim().length,
      ).toBeGreaterThan(20);
    }
    async function change(action, open, confirm) {
      await samples.getByRole("button", { name: open, exact: true }).click();
      const response = page.waitForResponse(
        (r) =>
          new URL(r.url()).pathname === "/api/demo/" + action &&
          r.request().method() === "POST",
      );
      await page
        .getByRole("dialog")
        .getByRole("button", { name: confirm, exact: true })
        .click();
      const result = await response;
      expect(result.ok(), await result.text()).toBeTruthy();
      await expect(page.getByRole("dialog")).toHaveCount(0);
      return result.json();
    }
    const prepared = await change(
      "load",
      c.r12_sample_load,
      c.r12_sample_confirm_prepare,
    );
    expect(prepared.loaded).toBe(true);
    const ids = prepared.items.map((item) => item.id).sort();
    expect(ids.length).toBeGreaterThan(6);
    const archived = await change(
      "clear",
      c.r12_sample_clear,
      c.r12_sample_confirm_archive,
    );
    expect(archived.archived).toBe(true);
    const restored = await change(
      "load",
      c.r12_sample_restore,
      c.r12_sample_confirm_prepare,
    );
    expect(restored.restored).toBe(true);
    expect(restored.items.map((item) => item.id).sort()).toEqual(ids);
    await expect(
      samples.getByRole("link", { name: c.r12_sample_assets }),
    ).toBeVisible();
  } finally {
    await context.close();
  }
});

test("R12 专项整理从建设导航建档、登记事项并在历史书签核对同一原件", async ({
  browser,
}) => {
  const maker = await login(browser, "modeler"),
    page = maker.page;
  try {
    const t = terms.specials;
    await page.goto("/build");
    await page.getByRole("link", { name: t.title, exact: true }).click();
    await page.getByRole("button", { name: t.new, exact: true }).click();
    let dialog = page.getByRole("dialog");
    const name = unique("现场交单专项");
    await dialog.getByLabel(t.name, { exact: true }).fill(name);
    await dialog
      .getByLabel(t.scope, { exact: true })
      .fill("核对合同包交接记录");
    await dialog.getByRole("button", { name: t.start, exact: true }).click();
    await expect(
      page.getByRole("heading", { name, exact: true }),
    ).toBeVisible();
    const id = new URL(page.url()).pathname.split("/").pop();
    await page.getByRole("link", { name: t.mattersStep, exact: true }).click();
    await page.getByRole("button", { name: t.newMatter, exact: true }).click();
    dialog = page.getByRole("dialog");
    await dialog.getByLabel(t.matter, { exact: true }).fill("合同包签收");
    await dialog.getByLabel(t.finding, { exact: true }).fill("签收记录已归集");
    await dialog.getByRole("button", { name: t.save, exact: true }).click();
    await expect(
      page.getByRole("heading", { name: "合同包签收", exact: true }),
    ).toBeVisible();
    const data = await read(page, "/api/special-projects/" + id + "/workspace");
    expect(data.matters.map((m) => m.title)).toContain("合同包签收");
    await page.getByRole("link", { name: t.deliveryStep, exact: true }).click();
    await expect(
      page.getByRole("heading", { name: t.assessment }),
    ).toBeVisible();
    await expect(page.getByText(/事项尚未完成核对/)).toBeVisible();
    await page.goto("/projects/" + id + "?panel=matters");
    await expect(
      page.getByText("合同包签收", { exact: true }).first(),
    ).toBeVisible();
  } finally {
    await maker.context.close();
  }
});

test("R12 专项经办人修改历史候选后保留两份原文并从建设方案采纳", async ({
  browser,
}) => {
  const { page, context } = await login(browser, "modeler");
  const t = terms.specials;
  const post = (path, data) => write(page, "POST", path, { data });
  try {
    const { project } = await post("/api/special-projects", {
      title: unique("入库登记"),
      scope: "核对清点与签收原件",
    });
    const base = "/api/special-projects/" + project.id;
    const quotes = ["入库物品须先行清点。", "本期两批物品均已完成签收。"];
    const sourceIds = [];
    for (const [i, quote] of quotes.entries()) {
      const source = await write(page, "POST", "/api/materials/upload", {
        multipart: {
          file: {
            name: "入库记录" + i + ".txt",
            mimeType: "text/plain",
            buffer: Buffer.from(quote),
          },
        },
      });
      sourceIds.push(source.id);
    }
    await post(base + "/materials", {
      material_ids: sourceIds,
      registration: {
        category: "working_paper",
        disposition: "usable",
        reviewed: true,
        classification_confirmed: true,
      },
    });
    const { entity } = await post(base + "/matters", { title: "核验本次入库" });
    const candidate = await post(base + "/candidates", {
      title: "核验两份原件",
      kind: "knowledge",
      content: "请分别核对入库清点原件与签收记录。",
      matter_ids: [entity.id],
      source_refs: quotes.map((quote, i) => ({
        source_id: sourceIds[i],
        quote,
        matter_id: entity.id,
      })),
    });
    const data = await read(page, base + "/workspace");
    const { data: changeset } = await post(
      "/api/v2/capabilities/special.form_proposal:invoke",
      {
        project_id: project.id,
        version: data.project.version,
        candidate_ids: [candidate.id],
      },
    );
    await page.goto("/build/changesets/" + changeset.changeset_id);
    await expect(
      page.getByRole("heading", { name: candidate.title, exact: true }),
    ).toBeVisible();
    await page.getByRole("button", { name: t.recheck, exact: true }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel(t.name, { exact: true }).fill("已复核的双份原件");
    await dialog.getByRole("button", { name: t.save, exact: true }).click();
    await expect(
      page.getByRole("heading", { name: "已复核的双份原件", exact: true }),
    ).toBeVisible();
    for (const q of quotes)
      await expect(
        page.getByRole("link", { name: q, exact: true }),
      ).toBeVisible();
    await page.getByRole("button", { name: t.adopt, exact: true }).click();
    await dialog
      .getByLabel(t.reason, { exact: true })
      .fill("两份入库原件已逐张核验。");
    await dialog.getByRole("button", { name: t.save, exact: true }).click();
    await expect(
      page.getByRole("link", { name: t.asset, exact: true }),
    ).toBeVisible();
    const current = await read(page, base + "/workspace");
    expect(current.outputs).toHaveLength(1);
    expect(current.outputs[0].payload.source_refs.map((r) => r.quote)).toEqual(
      quotes,
    );
    expect(current.outputs[0].status).toBe("draft");
  } finally {
    await context.close();
  }
});
