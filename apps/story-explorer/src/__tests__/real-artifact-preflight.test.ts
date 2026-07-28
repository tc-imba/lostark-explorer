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
}) {
  const root = fs.mkdtempSync(
    path.join(os.tmpdir(), "story-explorer-preflight-"),
  );
  temporaryRoots.push(root);
  const dist = path.join(root, "dist");
  const storyData = path.join(dist, "story-data");
  fs.mkdirSync(storyData, { recursive: true });
  fs.writeFileSync(path.join(dist, "index.html"), "<!doctype html>");

  const storylineIds = Array.from({ length: 22 }, (_, index) =>
    String(index + 1),
  );
  let nextQuestId = 1;
  let remainingMainQuests = 631;
  const mainEntries = storylineIds.map((storylineId, index) => {
    const remainingStorylines = storylineIds.length - index;
    const questCount = Math.ceil(
      remainingMainQuests / remainingStorylines,
    );
    remainingMainQuests -= questCount;
    const questIds = Array.from(
      { length: questCount },
      () => nextQuestId++,
    );
    const entry = {
      storylineId,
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
        displayTitle: entry.displayTitle,
      },
      questIds,
      scenes: [],
    };
    writeJson(root, entry.storyPath, document);
    writeJson(root, entry.jsonPath, document);
    fs.writeFileSync(
      path.join(storyData, entry.markdownPath),
      `# ${entry.displayTitle}\n`,
      "utf8",
    );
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
      mainStorylines: 22,
      nonMainQuests: 3375,
      narrativeSideQuests: narrativeQuestCount,
      sideStories: sideEntries.length,
      matches: 1,
    },
    main: {
      manifestPath: "main/manifest.json",
      questCount: 631,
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
  });
});
