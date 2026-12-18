import { expect, test } from "@playwright/test";

test("existing production artifacts load one prologue and all 22 canonical main storylines", async ({
  page,
  request,
}) => {
  const rootResponse = await request.get("story-data/manifest.json");
  expect(rootResponse.ok()).toBeTruthy();
  const root = await rootResponse.json();
  expect(root.schemaVersion).toBe(2);
  expect(root.counts).toMatchObject({
    quests: 4006,
    prologueChapters: 1,
    mainChapters: 23,
    mainQuests: 631,
    mainStorylines: 22,
    nonMainQuests: 3375,
  });
  expect(root.main).toMatchObject({
    prologueCount: 1,
    chapterCount: 23,
    storylineCount: 22,
    questCount: 631,
  });

  const mainResponse = await request.get(
    `story-data/${root.main.manifestPath}`,
  );
  expect(mainResponse.ok()).toBeTruthy();
  const main = await mainResponse.json();
  expect(main.schemaVersion).toBe(2);
  expect(main.storylines).toHaveLength(23);
  expect(
    main.storylines
      .slice(0, 2)
      .map((entry: { storylineId: string }) => entry.storylineId),
  ).toEqual(["0", "1"]);
  expect(main.storylines.filter(
    (entry: { chapterType: string }) => entry.chapterType === "prologue",
  ))
    .toHaveLength(1);
  expect(main.storylines.filter(
    (entry: { chapterType: string }) => entry.chapterType === "main",
  ))
    .toHaveLength(22);
  expect(main.totals).toEqual({
    prologueChapters: "1 / 1",
    mainQuests: "631 / 631",
    mainStorylines: "22 / 22",
  });

  for (const entry of main.storylines) {
    await page.goto(`./#/main/${encodeURIComponent(entry.storylineId)}`);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(
      entry.displayTitle,
    );
  }
});

test("existing production side-story routes survive direct load and reload", async ({
  page,
  request,
}) => {
  const root = await (
    await request.get("story-data/manifest.json")
  ).json();
  const side = await (
    await request.get(`story-data/${root.side.manifestPath}`)
  ).json();

  expect(side.schemaVersion).toBe(2);
  expect(side.totals.classifiedNonMainQuests).toBe(3375);
  expect(side.totals.narrativeQuestSummaries).toBe(
    root.side.narrativeQuestCount,
  );
  expect(side.stories).toHaveLength(root.side.storyCount);

  const sampleIndexes = [
    0,
    Math.floor(side.stories.length / 2),
    side.stories.length - 1,
  ];
  for (const index of sampleIndexes) {
    const entry = side.stories[index];
    await page.goto(
      `./#/side/${encodeURIComponent(entry.sideStoryId)}`,
    );
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(
      entry.titleZh,
    );
    await page.reload();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(
      entry.titleZh,
    );
  }
});

test("existing production downloads contain schema-v2 main and side screenplays", async ({
  request,
}) => {
  const root = await (
    await request.get("story-data/manifest.json")
  ).json();
  const main = await (
    await request.get(`story-data/${root.main.manifestPath}`)
  ).json();
  const side = await (
    await request.get(`story-data/${root.side.manifestPath}`)
  ).json();

  for (const entry of main.storylines) {
    const jsonResponse = await request.get(
      `story-data/${entry.jsonPath}`,
    );
    const markdownResponse = await request.get(
      `story-data/${entry.markdownPath}`,
    );
    expect(jsonResponse.ok()).toBeTruthy();
    expect(markdownResponse.ok()).toBeTruthy();

    const document = await jsonResponse.json();
    expect(document.schemaVersion).toBe(2);
    expect(document.storyline.storylineId).toBe(entry.storylineId);
    expect(document.storyline.chapterType).toBe(entry.chapterType);
    expect(document.questIds).toEqual(entry.questIds);

    const markdown = await markdownResponse.text();
    expect(markdown).toContain(`# ${entry.displayTitle}`);
  }

  const sampleSideEntries = [
    side.stories[0],
    side.stories[Math.floor(side.stories.length / 2)],
    side.stories.at(-1),
  ];
  for (const entry of sampleSideEntries) {
    const jsonResponse = await request.get(
      `story-data/${entry.jsonPath}`,
    );
    const markdownResponse = await request.get(
      `story-data/${entry.markdownPath}`,
    );
    expect(jsonResponse.ok()).toBeTruthy();
    expect(markdownResponse.ok()).toBeTruthy();

    const document = await jsonResponse.json();
    expect(document.schemaVersion).toBe(2);
    expect(document.sideStory.sideStoryId).toBe(entry.sideStoryId);
    expect(document.questIds).toEqual(entry.questIds);

    const markdown = await markdownResponse.text();
    expect(markdown).toContain(`# ${entry.titleZh}`);
  }
});

test("existing production audit renders the complete corpus totals", async ({
  page,
  request,
}) => {
  const root = await (
    await request.get("story-data/manifest.json")
  ).json();
  const audit = await (
    await request.get(
      `story-data/${root.artifacts.auditReportPath}`,
    )
  ).json();

  expect(audit.schemaVersion).toBe(2);
  expect(audit.coverage).toEqual({
    quests: "4006 / 4006",
    prologueChapters: "1 / 1",
    mainQuests: "631 / 631",
    mainStorylines: "22 / 22",
    classifiedNonMainQuests: "3375 / 3375",
    narrativeSideSummaries: "all / all",
    sideScreenplays: "all / all",
  });

  await page.goto("./#/audit");
  await expect(page.getByText("4006 / 4006")).toBeVisible();
  await expect(page.getByText("631 / 631")).toBeVisible();
  await expect(page.getByText("3375 / 3375")).toBeVisible();
});

test("existing production browser traffic remains base-aware and static-only", async ({
  page,
}) => {
  const requests: string[] = [];
  page.on("request", (request) => requests.push(request.url()));

  await page.goto("./#/audit");
  await expect(
    page.getByRole("heading", {
      level: 1,
      name: "完整剧情语料审计",
    }),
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
