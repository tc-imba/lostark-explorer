import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { afterEach, describe, expect, it } from "vitest";

const scriptPath = path.resolve(
  process.cwd(),
  "tests/e2e/assert-real-artifacts.mjs",
);
const temporaryRoots: string[] = [];

type JsonObject = Record<string, unknown>;

function writeJson(root: string, relativePath: string, value: unknown) {
  const output = path.join(root, "dist", "story-data", relativePath);
  fs.mkdirSync(path.dirname(output), { recursive: true });
  fs.writeFileSync(output, `${JSON.stringify(value)}\n`, "utf8");
}

function readJson(root: string, relativePath: string) {
  return JSON.parse(
    fs.readFileSync(
      path.join(root, "dist", "story-data", relativePath),
      "utf8",
    ),
  ) as JsonObject;
}

function createBuild(options?: {
  sourceDigest?: string;
  fixtureMarker?: boolean;
  narrativeQuestCount?: number;
  includePrologue?: boolean;
}) {
  const root = fs.mkdtempSync(
    path.join(os.tmpdir(), "story-explorer-preflight-"),
  );
  temporaryRoots.push(root);
  const dist = path.join(root, "dist");
  const storyData = path.join(dist, "story-data");
  fs.mkdirSync(storyData, { recursive: true });
  fs.writeFileSync(path.join(dist, "index.html"), "<!doctype html>");

  const canonicalStorylineIds = Array.from({ length: 22 }, (_, index) =>
    String(index + 1),
  );
  const storylineIds = options?.includePrologue
    ? ["0", ...canonicalStorylineIds]
    : canonicalStorylineIds;
  let nextQuestId = 1;
  let remainingMainQuests = 631;
  const mainEntries = storylineIds.map((storylineId, index) => {
    const prologue = storylineId === "0";
    const remainingStorylines = storylineIds.length - index;
    const questCount = prologue
      ? 1
      : Math.ceil(remainingMainQuests / remainingStorylines);
    if (!prologue) {
      remainingMainQuests -= questCount;
    }
    const questIds = prologue
      ? [101901]
      : Array.from(
          { length: questCount },
          () => nextQuestId++,
        );
    const entry = {
      storylineId,
      ...(options?.includePrologue
        ? { chapterType: prologue ? "prologue" : "main" }
        : {}),
      displayTitle: `主线 ${storylineId}`,
      questCount,
      questIds,
      storyPath: `main/storylines/${storylineId}.json`,
      jsonPath: `main/downloads/${storylineId}.json`,
      markdownPath: `main/downloads/${storylineId}.md`,
    };
    const document = {
      schemaVersion: 2,
      storyline: {
        storylineId,
        ...(options?.includePrologue
          ? { chapterType: prologue ? "prologue" : "main" }
          : {}),
        displayTitle: entry.displayTitle,
      },
      questIds,
      supportingQuestIds: storylineId === "1" ? [201002, 201003] : [],
      scenes:
        storylineId === "1"
          ? [
              {
                sceneId: "scene-1-001",
                sequence: 1,
                headingZh: "外景 · 通往莱恩哈特的山路 · 夜",
                questIds: [questIds[0], 201002, 201003],
                cutsceneIds: [],
                shots: [
                  {
                    shotId: "shot-1-001",
                    sequence: 1,
                    characterAssessment: "identified",
                    characters: [],
                    blocks: [
                      {
                        blockId: "block-1-001",
                        type: "action",
                        textZh:
                          "马车冲到悬崖边，冒险家将艾伦一把拽了上来，随后两人继续前往大殿堂。",
                        provenance: {
                          mode: "adapted",
                          evidenceIds: [
                            "Q201002:stageObjective:0002",
                            "Q201003:summary:0001",
                          ],
                        },
                      },
                    ],
                    provenance: {
                      questEvidenceIds: [
                        "Q201002:stageObjective:0002",
                        "Q201003:summary:0001",
                      ],
                      cutsceneEvidenceIds: [],
                    },
                  },
                ],
              },
            ]
          : [],
    };
    writeJson(root, entry.storyPath, document);
    writeJson(root, entry.jsonPath, document);
    fs.writeFileSync(
      path.join(storyData, entry.markdownPath),
      `# ${entry.displayTitle}\n`,
      "utf8",
    );
    if (!prologue) {
      writeJson(root, `matches/by-main/${storylineId}.json`, {
        schemaVersion: 2,
        storylineId,
        matches:
          storylineId === "1"
            ? [
                {
                  sideStoryId: "S632",
                  level: "high",
                  target: {
                    storylineId: "1",
                    sceneId: "scene-1",
                    shotId: "shot-1",
                  },
                  placement: "after",
                  explanationZh: "共享地点与任务依赖。",
                  evidenceSignals: [
                    {
                      kind: "shared-zone",
                      values: ["阿尔忒弥斯"],
                    },
                  ],
                  defaultRecommendation: true,
                },
              ]
            : [],
      });
    }
    return entry;
  });

  const sideEntries = [632, 633].map((questId) => {
    const sideStoryId = `S${questId}`;
    const entry = {
      sideStoryId,
      titleZh: `支线 ${questId}`,
      shortSummaryZh: `支线 ${questId} 的摘要。`,
      questCount: 1,
      questIds: [questId],
      storyPath: `side/stories/${sideStoryId}.json`,
      jsonPath: `side/downloads/${sideStoryId}.json`,
      markdownPath: `side/downloads/${sideStoryId}.md`,
    };
    const document = {
      schemaVersion: 2,
      sideStory: {
        sideStoryId,
        orderedQuestIds: [questId],
      },
      titleZh: entry.titleZh,
      shortSummaryZh: entry.shortSummaryZh,
      fullSummaryZh: `${entry.titleZh}的完整电影剧情。`,
      questIds: [questId],
      scenes: [],
    };
    writeJson(root, entry.storyPath, document);
    writeJson(root, entry.jsonPath, document);
    fs.writeFileSync(
      path.join(storyData, entry.markdownPath),
      `# ${entry.titleZh}\n`,
      "utf8",
    );
    writeJson(root, `matches/by-side/${sideStoryId}.json`, {
      schemaVersion: 2,
      sideStoryId,
      matches: sideStoryId === "S632"
        ? [
            {
              sideStoryId,
              level: "high",
              target: {
                storylineId: "1",
                sceneId: "scene-1",
                shotId: "shot-1",
              },
              placement: "after",
              explanationZh: "共享地点与任务依赖。",
              evidenceSignals: [
                {
                  kind: "shared-zone",
                  values: ["阿尔忒弥斯"],
                },
              ],
              defaultRecommendation: true,
            },
          ]
        : [],
    });
    return entry;
  });

  for (let questId = 1; questId <= 4006; questId += 1) {
    writeJson(root, `quests/Q${questId}.json`, {
      questId,
      title: `任务 ${questId}`,
    });
  }

  const sourceDigest =
    options?.sourceDigest ??
    "sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";
  const narrativeQuestCount = options?.narrativeQuestCount ?? 3325;
  writeJson(root, "main/manifest.json", {
    schemaVersion: 2,
    sourceDigest,
    totals: {
      ...(options?.includePrologue
        ? { prologueChapters: "1 / 1" }
        : {}),
      mainQuests: "631 / 631",
      mainStorylines: "22 / 22",
    },
    storylines: mainEntries,
  });
  writeJson(root, "side/manifest.json", {
    schemaVersion: 2,
    sourceDigest,
    totals: {
      classifiedNonMainQuests: 3375,
      narrativeQuestSummaries: narrativeQuestCount,
      sideStories: sideEntries.length,
      matches: 1,
    },
    stories: sideEntries,
  });
  writeJson(root, "downloads/all-side-summaries.json", {
    schemaVersion: 2,
    summaries: Array.from({ length: narrativeQuestCount }, (_, index) => ({
      questId: 632 + index,
      shortSummaryZh: `叙事支线 ${632 + index} 的摘要。`,
    })),
  });
  writeJson(root, "downloads/all-side-screenplays.json", {
    schemaVersion: 2,
    stories: sideEntries.map((entry) =>
      readJson(root, entry.storyPath),
    ),
  });
  writeJson(root, "search-index.json", {
    schemaVersion: 2,
    results: [],
  });
  writeJson(root, "audit-report.json", {
    schemaVersion: 2,
    sourceDigest,
    coverage: {
      quests: "4006 / 4006",
      ...(options?.includePrologue
        ? { prologueChapters: "1 / 1" }
        : {}),
      mainQuests: "631 / 631",
      mainStorylines: "22 / 22",
      classifiedNonMainQuests: "3375 / 3375",
      narrativeSideSummaries: "all / all",
      sideScreenplays: "all / all",
    },
    issues: [],
    candidateContentPassed: true,
    publishable: false,
  });
  writeJson(root, "manifest.json", {
    schemaVersion: 2,
    sourceDigest,
    counts: {
      quests: 4006,
      mainQuests: 631,
      ...(options?.includePrologue
        ? { prologueChapters: 1, mainChapters: 23 }
        : {}),
      mainStorylines: 22,
      nonMainQuests: 3375,
      narrativeSideQuests: narrativeQuestCount,
      sideStories: sideEntries.length,
      matches: 1,
    },
    main: {
      manifestPath: "main/manifest.json",
      questCount: 631,
      ...(options?.includePrologue
        ? { prologueCount: 1, chapterCount: 23 }
        : {}),
      storylineCount: 22,
    },
    side: {
      manifestPath: "side/manifest.json",
      classifiedNonMainQuestCount: 3375,
      narrativeQuestCount,
      storyCount: sideEntries.length,
    },
    artifacts: {
      searchIndexPath: "search-index.json",
      auditReportPath: "audit-report.json",
      releaseAttestationPath: "release-attestation.json",
      questRoot: "quests",
      matchByMainRoot: "matches/by-main",
      matchBySideRoot: "matches/by-side",
      allSideSummariesJsonPath:
        "downloads/all-side-summaries.json",
      allSideScreenplaysJsonPath:
        "downloads/all-side-screenplays.json",
    },
  });

  if (options?.fixtureMarker) {
    writeJson(root, "fixture-build.json", { fixture: true });
  }
  return root;
}

function runPreflight(root: string, ...args: string[]) {
  return spawnSync(process.execPath, [scriptPath, ...args], {
    cwd: root,
    encoding: "utf8",
  });
}

afterEach(() => {
  for (const root of temporaryRoots.splice(0)) {
    fs.rmSync(root, { recursive: true, force: true });
  }
});

describe("real-artifact E2E preflight", () => {
  it("accepts a complete schema-v2 candidate corpus", () => {
    const result = runPreflight(createBuild(), "--require-candidate");

    expect(result.status).toBe(0);
    expect(result.stderr).toBe("");
  });

  it("accepts a complete corpus after narrative classification count changes", () => {
    const result = runPreflight(
      createBuild({ narrativeQuestCount: 3242 }),
      "--require-candidate",
    );

    expect(result.status).toBe(0);
    expect(result.stderr).toBe("");
  });

  it("rejects schema or exact snapshot count drift", () => {
    const root = createBuild();
    const manifest = readJson(root, "manifest.json");
    manifest.schemaVersion = 1;
    (manifest.counts as JsonObject).quests = 4005;
    writeJson(root, "manifest.json", manifest);

    const result = runPreflight(root);

    expect(result.status).toBe(1);
    expect(result.stderr).toContain("schemaVersion must be 2");
    expect(result.stderr).toContain("quests must equal 4006");
  });

  it("rejects incomplete narrative summaries and unresolved side screenplay paths", () => {
    const root = createBuild();
    const summaries = readJson(
      root,
      "downloads/all-side-summaries.json",
    );
    (summaries.summaries as unknown[]).pop();
    writeJson(
      root,
      "downloads/all-side-summaries.json",
      summaries,
    );
    fs.rmSync(
      path.join(
        root,
        "dist",
        "story-data",
        "side",
        "stories",
        "S633.json",
      ),
    );

    const result = runPreflight(root);

    expect(result.status).toBe(1);
    expect(result.stderr).toContain(
      "narrative side summaries must cover 3325 quests",
    );
    expect(result.stderr).toContain(
      "missing side screenplay path: side/stories/S633.json",
    );
  });

  it("rejects default supplement matches without structural evidence", () => {
    const root = createBuild();
    const matches = readJson(root, "matches/by-main/1.json");
    const first = (matches.matches as JsonObject[])[0];
    first.evidenceSignals = [];
    writeJson(root, "matches/by-main/1.json", matches);

    const result = runPreflight(root);

    expect(result.status).toBe(1);
    expect(result.stderr).toContain(
      "default recommendation must include evidenceSignals",
    );
  });

  it("rejects a candidate that loses the storyline-1 cliff rescue", () => {
    const root = createBuild();
    const story = readJson(root, "main/storylines/1.json");
    story.scenes = [];
    writeJson(root, "main/storylines/1.json", story);

    const result = runPreflight(root);

    expect(result.status).toBe(1);
    expect(result.stderr).toContain(
      "storyline 1 must include the cliff rescue and cathedral continuation",
    );
  });

  it("enforces 23 chapters when prologue totals are declared", () => {
    const root = createBuild();
    const mainManifest = readJson(root, "main/manifest.json");
    const manifest = readJson(root, "manifest.json");
    const audit = readJson(root, "audit-report.json");
    mainManifest.totals = {
      ...(mainManifest.totals as JsonObject),
      prologueChapters: "1 / 1",
    };
    manifest.counts = {
      ...(manifest.counts as JsonObject),
      prologueChapters: 1,
      mainChapters: 23,
    };
    manifest.main = {
      ...(manifest.main as JsonObject),
      prologueCount: 1,
      chapterCount: 23,
    };
    audit.coverage = {
      ...(audit.coverage as JsonObject),
      prologueChapters: "1 / 1",
    };
    writeJson(root, "main/manifest.json", mainManifest);
    writeJson(root, "manifest.json", manifest);
    writeJson(root, "audit-report.json", audit);

    const result = runPreflight(root);

    expect(result.status).toBe(1);
    expect(result.stderr).toContain(
      "declared prologue requires 23 ordered main chapters",
    );
  });

  it("rejects a prologue-aware main manifest with legacy root and audit metadata", () => {
    const root = createBuild({ includePrologue: true });
    const manifest = readJson(root, "manifest.json");
    const audit = readJson(root, "audit-report.json");
    manifest.counts = {
      quests: 4006,
      mainQuests: 631,
      mainStorylines: 22,
      nonMainQuests: 3375,
      narrativeSideQuests: 3325,
      sideStories: 2,
      matches: 1,
    };
    manifest.main = {
      manifestPath: "main/manifest.json",
      questCount: 631,
      storylineCount: 22,
    };
    audit.coverage = {
      quests: "4006 / 4006",
      mainQuests: "631 / 631",
      mainStorylines: "22 / 22",
      classifiedNonMainQuests: "3375 / 3375",
      narrativeSideSummaries: "all / all",
      sideScreenplays: "all / all",
    };
    writeJson(root, "manifest.json", manifest);
    writeJson(root, "audit-report.json", audit);

    const result = runPreflight(root);

    expect(result.status).toBe(1);
    expect(result.stderr).toContain(
      "prologue metadata must be declared consistently",
    );
  });

  it("rejects manifest/document chapter identity and type mismatches", () => {
    const root = createBuild({ includePrologue: true });
    const storyDocument = readJson(root, "main/storylines/0.json");
    storyDocument.storyline = {
      ...(storyDocument.storyline as JsonObject),
      chapterType: "main",
    };
    writeJson(root, "main/storylines/0.json", storyDocument);
    const downloadDocument = readJson(root, "main/downloads/1.json");
    downloadDocument.storyline = {
      ...(downloadDocument.storyline as JsonObject),
      storylineId: "2",
    };
    writeJson(root, "main/downloads/1.json", downloadDocument);

    const result = runPreflight(root);

    expect(result.status).toBe(1);
    expect(result.stderr).toContain(
      "main storyline 0 document chapterType must match its manifest entry",
    );
    expect(result.stderr).toContain(
      "main storyline 1 document storylineId must match its manifest entry",
    );
  });

  it("requires match shards only for canonical main chapters", () => {
    const root = createBuild({ includePrologue: true });

    const result = runPreflight(root);

    expect(result.status).toBe(0);
    expect(result.stderr).not.toContain("matches/by-main/0.json");
  });

  it("rejects a by-main shard for prologue chapter 0", () => {
    const root = createBuild({ includePrologue: true });
    writeJson(root, "matches/by-main/0.json", {
      schemaVersion: 2,
      storylineId: "0",
      matches: [],
    });

    const result = runPreflight(root);

    expect(result.status).toBe(1);
    expect(result.stderr).toContain(
      "prologue chapter 0 must not have a by-main match shard",
    );
  });

  it("still requires every canonical by-main shard with a prologue", () => {
    const root = createBuild({ includePrologue: true });
    fs.rmSync(
      path.join(root, "dist", "story-data", "matches", "by-main", "1.json"),
    );

    const result = runPreflight(root);

    expect(result.status).toBe(1);
    expect(result.stderr).toContain(
      "missing main match shard: matches/by-main/1.json",
    );
    expect(result.stderr).not.toContain(
      "missing main match shard: matches/by-main/0.json",
    );
  });

  it("requires candidate builds to omit release attestation", () => {
    const root = createBuild();
    writeJson(root, "release-attestation.json", {
      schemaVersion: 2,
      publishable: true,
    });

    const result = runPreflight(root, "--require-candidate");

    expect(result.status).toBe(1);
    expect(result.stderr).toContain(
      "candidate must not contain release-attestation.json",
    );
  });

  it("rejects the explicit fixture marker and known fixture source digest", () => {
    const marked = runPreflight(createBuild({ fixtureMarker: true }));
    expect(marked.status).toBe(1);
    expect(marked.stderr).toContain("refuses a fixture build");

    const fixtureSource = runPreflight(
      createBuild({ sourceDigest: "source-fixture" }),
    );
    expect(fixtureSource.status).toBe(1);
    expect(fixtureSource.stderr).toContain(
      "known app fixture manifest",
    );
  }, 15_000);
});
