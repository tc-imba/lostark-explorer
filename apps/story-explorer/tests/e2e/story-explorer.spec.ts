import { expect, test } from "@playwright/test";

test("v2 navigation is natural and deep links survive new tabs and reloads", async ({
  context,
  page,
  request,
}) => {
  const manifest = await (
    await request.get("story-data/manifest.json")
  ).json();
  expect(manifest.schemaVersion).toBe(2);
  const mainManifest = await (
    await request.get(`story-data/${manifest.main.manifestPath}`)
  ).json();
  expect(mainManifest.storylines).toHaveLength(23);
  expect(mainManifest.totals).toEqual({
    prologueChapters: "1 / 1",
    mainQuests: "631 / 631",
    mainStorylines: "22 / 22",
  });

  await page.goto("./#/main/1");
  const mainLinks = page.getByTestId("main-storyline-link");
  await expect(mainLinks).toHaveCount(23);
  const mainLinkTexts = await mainLinks.allTextContents();
  const prologueIndex = mainLinkTexts.findIndex((text) =>
    /^0/.test(text.trim()),
  );
  const storylineOneIndex = mainLinkTexts.findIndex((text) =>
    /^1(?!0)/.test(text.trim()),
  );
  const storylineTenIndex = mainLinkTexts.findIndex((text) =>
    /^10/.test(text.trim()),
  );
  expect(prologueIndex).toBe(0);
  expect(storylineOneIndex).toBe(1);
  expect(storylineTenIndex).toBeGreaterThan(storylineOneIndex);
  await expect(
    page.getByRole("heading", {
      level: 1,
      name: "钥之石板与边境灾祸",
    }),
  ).toBeVisible();

  await page.getByRole("button", { name: "打开剧情参考" }).click();
  await page.getByRole("tab", { name: "补充建议" }).click();
  await expect(
    page.getByText("共享区域与角色，并得到文本支持。"),
  ).toBeVisible();
  await page
    .getByRole("link", { name: "打开支线电影剧本 S100" })
    .click();
  await expect(page).toHaveURL(/#\/side\/S100$/);
  await expect(
    page.getByRole("heading", { level: 1, name: "守望者的请求" }),
  ).toBeVisible();
  await expect(
    page
      .getByRole("main", { name: "完整剧本" })
      .getByText("守望者回忆灾祸前夜。"),
  ).toBeVisible();

  await page.goto("./#/main/1");
  await page
    .getByRole("button", { name: "查看本镜头参考" })
    .click();
  const cutsceneLink = page.getByRole("link", {
    name: "过场证据 C1",
  });
  const href = await cutsceneLink.getAttribute("href");
  expect(href).toContain("refType=cutscene");
  const referencePage = await context.newPage();
  await referencePage.goto(new URL(href!, page.url()).href);
  await expect(
    referencePage.getByRole("tab", { name: "过场参考" }),
  ).toHaveAttribute("aria-selected", "true");
  await expect(
    referencePage.getByTestId("reference-C1:dialogue:0001"),
  ).toBeVisible();
  await expect(
    referencePage.getByTestId("shot-shot-1-001"),
  ).toHaveAttribute("data-search-highlight", "true");

  await referencePage.reload();
  await expect(
    referencePage.getByRole("tab", { name: "过场参考" }),
  ).toHaveAttribute("aria-selected", "true");
  await expect(
    referencePage.getByTestId("reference-C1:dialogue:0001"),
  ).toBeVisible();
  await referencePage.getByRole("link", { name: "返回当前镜头" }).click();
  await expect(referencePage).toHaveURL(/#\/main\/1\?shot=shot-1-001$/);
  await expect(
    referencePage.getByTestId("shot-shot-1-001"),
  ).toHaveAttribute("data-search-highlight", "true");
});

test("v2 search, downloads, audit, and static-only traffic work", async ({
  page,
  request,
}) => {
  const requests: string[] = [];
  page.on("request", (requestEvent) => requests.push(requestEvent.url()));
  await page.goto("./#/main/1");

  await page.getByRole("button", { name: "搜索剧情档案" }).click();
  const search = page.getByRole("dialog", { name: "搜索剧情档案" });
  await search.getByRole("searchbox", { name: "搜索文字" }).fill("遗忘之地");
  await search
    .getByRole("button", { name: /序幕：遗忘之地 主线电影剧本/ })
    .click();
  await expect(page).toHaveURL(/#\/main\/0$/);
  await expect(
    page.getByRole("heading", { level: 1, name: "序幕：遗忘之地" }),
  ).toBeVisible();

  await page.getByRole("button", { name: "搜索剧情档案" }).click();
  await search.getByRole("searchbox", { name: "搜索文字" }).fill("守望者");
  await expect(search.getByText("支线电影剧本")).toBeVisible();
  await search
    .getByRole("button", { name: /守望者的请求 支线电影剧本/ })
    .click();
  await expect(page).toHaveURL(/#\/side\/S100$/);

  await page.getByRole("button", { name: "下载" }).click();
  const activeJson = page.getByRole("menuitem", {
    name: "当前支线 JSON",
  });
  const activeJsonHref = await activeJson.getAttribute("href");
  expect((await request.get(activeJsonHref!)).ok()).toBeTruthy();
  await page.keyboard.press("Escape");

  await page.getByRole("button", { name: "打开完整审计" }).click();
  await expect(
    page.getByRole("heading", { level: 1, name: "完整剧情语料审计" }),
  ).toBeVisible();
  await expect(page.getByText("4006 / 4006")).toBeVisible();
  await expect(page.getByText("序幕章节")).toBeVisible();
  await expect(
    page.getByLabel("序幕覆盖指标").getByText("1 / 1"),
  ).toBeVisible();
  await expect(page.getByText("22 / 22")).toBeVisible();
  await expect(page.getByText("3375 / 3375")).toBeVisible();

  const current = new URL(page.url());
  for (const requestUrl of requests) {
    const url = new URL(requestUrl);
    expect(url.origin).toBe(current.origin);
    expect(url.pathname).not.toMatch(/\/api(?:\/|$)|auth|cliproxy/i);
  }
});
