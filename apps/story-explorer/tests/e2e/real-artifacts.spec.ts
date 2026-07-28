import { expect, test } from "@playwright/test";

test("existing production artifacts load every canonical storyline", async ({
  page,
  request,
}) => {
  const response = await request.get("story-data/manifest.json");
  expect(response.ok()).toBeTruthy();
  const manifest = await response.json();
  expect(manifest.storylines).toHaveLength(manifest.totals.totalStorylines);
  expect(manifest.totals.coveredMainQuests).toBe(
    manifest.totals.totalMainQuests,
  );

  for (const entry of manifest.storylines) {
    await page.goto(`./#/story/${entry.storylineId}`);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(
      entry.displayTitle,
    );
  }
});

test("existing production downloads contain canonical JSON and Markdown", async ({
  request,
}) => {
  const manifest = await (
    await request.get("story-data/manifest.json")
  ).json();

  for (const entry of manifest.storylines) {
    const jsonResponse = await request.get(`story-data/${entry.jsonPath}`);
    const markdownResponse = await request.get(
      `story-data/${entry.markdownPath}`,
    );
    expect(jsonResponse.ok()).toBeTruthy();
    expect(markdownResponse.ok()).toBeTruthy();

    const document = await jsonResponse.json();
    expect(document.storyline.storylineId).toBe(entry.storylineId);
    expect(document.questIds).toEqual(entry.questIds);
    expect(document.metrics.questCount).toBe(entry.questCount);

    const markdown = await markdownResponse.text();
    expect(markdown).toContain(`# ${entry.displayTitle}`);
    expect(markdown).toContain(`故事线：\`${entry.storylineId}\``);
    expect(markdown).toContain("语料范围：推断主线");
    expect(markdown).toContain("## 剧本");
  }
});

test("existing production audit renders totals declared by its manifest audit", async ({
  page,
  request,
}) => {
  const manifest = await (
    await request.get("story-data/manifest.json")
  ).json();
  const audit = await (
    await request.get(`story-data/${manifest.artifacts.auditReportPath}`)
  ).json();
  const evidenceCoverage = `${audit.coverage.disposedEvidenceItems.toLocaleString(
    "zh-CN",
  )} / ${audit.coverage.totalEvidenceItems.toLocaleString("zh-CN")}`;

  await page.goto("./#/audit");
  await expect(page.getByText(evidenceCoverage)).toBeVisible();
});

test("existing production browser traffic remains base-aware and static-only", async ({
  page,
}) => {
  const requests: string[] = [];
  page.on("request", (request) => requests.push(request.url()));

  await page.goto("./#/audit");
  await expect(
    page.getByRole("heading", { level: 1, name: "覆盖与发布审计" }),
  ).toBeVisible();

  const current = new URL(page.url());
  for (const requestUrl of requests) {
    const url = new URL(requestUrl);
    expect(url.origin).toBe(current.origin);
    expect(url.pathname).not.toMatch(/\/api(?:\/|$)|auth|cliproxy/i);
    expect(
      url.pathname === current.pathname ||
        url.pathname === `${current.pathname}index.html` ||
        url.pathname.startsWith(`${current.pathname}assets/`) ||
        url.pathname.startsWith(`${current.pathname}story-data/`),
    ).toBeTruthy();
  }
});
