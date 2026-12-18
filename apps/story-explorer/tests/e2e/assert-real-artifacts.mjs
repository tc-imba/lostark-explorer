import fs from "node:fs";
import path from "node:path";

const args = process.argv.slice(2);
const requireCandidate = args.includes("--require-candidate");
const storyDataIndex = args.indexOf("--story-data");
if (
  storyDataIndex >= 0 &&
  (!args[storyDataIndex + 1] ||
    args[storyDataIndex + 1].startsWith("--"))
) {
  console.error("--story-data requires a directory path");
  process.exit(1);
}

const root = process.cwd();
const dist = path.join(root, "dist");
const storyData =
  storyDataIndex >= 0
    ? path.resolve(root, args[storyDataIndex + 1])
    : path.join(dist, "story-data");
const errors = [];

function isObject(value) {
  return (
    value !== null &&
    typeof value === "object" &&
    !Array.isArray(value)
  );
}

function absolute(relativePath) {
  return path.join(storyData, ...relativePath.split("/"));
}

function requireFile(relativePath, message) {
  const file = absolute(relativePath);
  if (!fs.existsSync(file) || !fs.statSync(file).isFile()) {
    errors.push(message ?? `missing required artifact: ${relativePath}`);
    return false;
  }
  return true;
}

function readJson(relativePath, message) {
  if (!requireFile(relativePath, message)) {
    return null;
  }
  try {
    return JSON.parse(fs.readFileSync(absolute(relativePath), "utf8"));
  } catch (error) {
    errors.push(
      `invalid JSON artifact ${relativePath}: ${
        error instanceof Error ? error.message : String(error)
      }`,
    );
    return null;
  }
}

function requireSchema(value, label) {
  if (!isObject(value) || value.schemaVersion !== 2) {
    errors.push(`${label} schemaVersion must be 2`);
  }
}

function requireExact(value, expected, label) {
  if (value !== expected) {
    errors.push(`${label} must equal ${expected}`);
  }
}

function requireNonEmptyString(value, label) {
  if (typeof value !== "string" || value.trim() === "") {
    errors.push(`${label} must be a non-empty string`);
  }
}

function arraysEqual(left, right) {
  return (
    Array.isArray(left) &&
    Array.isArray(right) &&
    left.length === right.length &&
    left.every((value, index) => value === right[index])
  );
}

if (storyDataIndex < 0 && !fs.existsSync(path.join(dist, "index.html"))) {
  errors.push(
    "Real-artifact E2E requires an existing production build: missing dist/index.html",
  );
}
if (!fs.existsSync(storyData) || !fs.statSync(storyData).isDirectory()) {
  errors.push(
    `Real-artifact E2E requires story data: missing ${storyData}`,
  );
}

const fixtureMarker = absolute("fixture-build.json");
if (fs.existsSync(fixtureMarker)) {
  errors.push(
    "Real-artifact E2E refuses a fixture build. Use test:e2e:fixtures:root or test:e2e:fixtures:pages.",
  );
}

const manifest = readJson(
  "manifest.json",
  "Real-artifact E2E requires story-data/manifest.json",
);
if (manifest?.sourceDigest === "source-fixture") {
  errors.push(
    "Real-artifact E2E refuses the known app fixture manifest. Use test:e2e:fixtures:root or test:e2e:fixtures:pages.",
  );
}

if (manifest) {
  requireSchema(manifest, "root manifest");
  requireNonEmptyString(manifest.sourceDigest, "manifest sourceDigest");
  const counts = isObject(manifest.counts) ? manifest.counts : {};
  requireExact(counts.quests, 4006, "manifest counts.quests");
  requireExact(
    counts.mainQuests,
    631,
    "manifest counts.mainQuests",
  );
  requireExact(
    counts.mainStorylines,
    22,
    "manifest counts.mainStorylines",
  );
  requireExact(
    counts.nonMainQuests,
    3375,
    "manifest counts.nonMainQuests",
  );

  const main = isObject(manifest.main) ? manifest.main : {};
  const side = isObject(manifest.side) ? manifest.side : {};
  const rootDeclaresPrologue =
    counts.prologueChapters !== undefined ||
    counts.mainChapters !== undefined ||
    main.prologueCount !== undefined ||
    main.chapterCount !== undefined;
  if (rootDeclaresPrologue) {
    requireExact(
      counts.prologueChapters,
      1,
      "manifest counts.prologueChapters",
    );
    requireExact(
      counts.mainChapters,
      23,
      "manifest counts.mainChapters",
    );
    requireExact(
      main.prologueCount,
      1,
      "manifest main.prologueCount",
    );
    requireExact(
      main.chapterCount,
      23,
      "manifest main.chapterCount",
    );
  }
  const narrativeQuestCount = side.narrativeQuestCount;
  if (
    !Number.isInteger(narrativeQuestCount) ||
    narrativeQuestCount <= 0
  ) {
    errors.push(
      "manifest side.narrativeQuestCount must be a positive integer",
    );
  }
  requireExact(main.questCount, 631, "manifest main.questCount");
  requireExact(
    main.storylineCount,
    22,
    "manifest main.storylineCount",
  );
  requireExact(
    side.classifiedNonMainQuestCount,
    3375,
    "manifest side.classifiedNonMainQuestCount",
  );
  requireExact(
    counts.narrativeSideQuests,
    narrativeQuestCount,
    "manifest narrative side quest counts",
  );
  requireExact(
    counts.sideStories,
    side.storyCount,
    "manifest side story counts",
  );

  const artifacts = isObject(manifest.artifacts)
    ? manifest.artifacts
    : {};
  const requiredArtifactKeys = [
    "searchIndexPath",
    "auditReportPath",
    "releaseAttestationPath",
    "questRoot",
    "matchByMainRoot",
    "matchBySideRoot",
    "allSideSummariesJsonPath",
    "allSideScreenplaysJsonPath",
  ];
  for (const key of requiredArtifactKeys) {
    requireNonEmptyString(artifacts[key], `manifest artifacts.${key}`);
  }

  const audit = readJson(
    String(artifacts.auditReportPath ?? "audit-report.json"),
  );
  const auditCoverage = isObject(audit?.coverage) ? audit.coverage : {};
  const auditDeclaresPrologue =
    auditCoverage.prologueChapters !== undefined;
  if (audit) {
    requireSchema(audit, "audit report");
    if (audit.sourceDigest !== manifest.sourceDigest) {
      errors.push("manifest and audit sourceDigest values must match");
    }
    const coverage = auditCoverage;
    const expectedCoverage = {
      quests: "4006 / 4006",
      ...(rootDeclaresPrologue
        ? { prologueChapters: "1 / 1" }
        : {}),
      mainQuests: "631 / 631",
      mainStorylines: "22 / 22",
      classifiedNonMainQuests: "3375 / 3375",
      narrativeSideSummaries: "all / all",
      sideScreenplays: "all / all",
    };
    for (const [key, expected] of Object.entries(expectedCoverage)) {
      requireExact(
        coverage[key],
        expected,
        `audit coverage.${key}`,
      );
    }
    if (audit.candidateContentPassed !== true) {
      errors.push("audit candidateContentPassed must be true");
    }
    if (audit.publishable !== false) {
      errors.push("candidate audit publishable must be false");
    }
    if (
      !Array.isArray(audit.issues) ||
      audit.issues.some(
        (issue) => isObject(issue) && issue.severity === "error",
      )
    ) {
      errors.push("audit issues must contain no errors");
    }
  }

  const questRoot = String(artifacts.questRoot ?? "quests");
  const questDirectory = absolute(questRoot);
  const questFiles =
    fs.existsSync(questDirectory) &&
    fs.statSync(questDirectory).isDirectory()
      ? fs
          .readdirSync(questDirectory)
          .filter((name) => /^Q\d+\.json$/.test(name))
          .sort((left, right) =>
            left.localeCompare(right, undefined, { numeric: true }),
          )
      : [];
  requireExact(questFiles.length, 4006, "source quest shard count");
  const questIds = new Set();
  for (const fileName of questFiles) {
    const relativePath = `${questRoot}/${fileName}`;
    const shard = readJson(relativePath);
    if (!shard) {
      continue;
    }
    const fileQuestId = Number(fileName.slice(1, -5));
    if (shard.questId !== fileQuestId) {
      errors.push(`${relativePath} questId must match its filename`);
    }
    if (questIds.has(shard.questId)) {
      errors.push(`duplicate quest shard: Q${shard.questId}`);
    }
    questIds.add(shard.questId);
  }

  const mainManifestPath = String(
    main.manifestPath ?? "main/manifest.json",
  );
  const mainManifest = readJson(mainManifestPath);
  const mainEntries = Array.isArray(mainManifest?.storylines)
    ? mainManifest.storylines
    : [];
  const mainManifestDeclaresPrologue =
    mainManifest?.totals?.prologueChapters !== undefined ||
    mainEntries.some(
      (entry) =>
        isObject(entry) &&
        (
          entry.chapterType === "prologue" ||
          String(entry.storylineId ?? "") === "0"
        ),
    );
  const mainDeclaresPrologue =
    rootDeclaresPrologue ||
    mainManifestDeclaresPrologue ||
    auditDeclaresPrologue;
  const declarationCount = [
    rootDeclaresPrologue,
    mainManifestDeclaresPrologue,
    auditDeclaresPrologue,
  ].filter(Boolean).length;
  if (declarationCount !== 0 && declarationCount !== 3) {
    errors.push(
      "prologue metadata must be declared consistently by root manifest, main manifest, and audit",
    );
  }
  if (mainDeclaresPrologue) {
    requireExact(
      counts.prologueChapters,
      1,
      "manifest counts.prologueChapters",
    );
    requireExact(
      counts.mainChapters,
      23,
      "manifest counts.mainChapters",
    );
    requireExact(
      main.prologueCount,
      1,
      "manifest main.prologueCount",
    );
    requireExact(
      main.chapterCount,
      23,
      "manifest main.chapterCount",
    );
    requireExact(
      auditCoverage.prologueChapters,
      "1 / 1",
      "audit coverage.prologueChapters",
    );
  }
  if (mainManifest) {
    requireSchema(mainManifest, "main manifest");
    if (mainManifest.sourceDigest !== manifest.sourceDigest) {
      errors.push("main manifest sourceDigest must match root manifest");
    }
    requireExact(
      mainManifest.totals?.mainQuests,
      "631 / 631",
      "main manifest totals.mainQuests",
    );
    requireExact(
      mainManifest.totals?.mainStorylines,
      "22 / 22",
      "main manifest totals.mainStorylines",
    );
    if (mainDeclaresPrologue) {
      requireExact(
        mainManifest.totals?.prologueChapters,
        "1 / 1",
        "main manifest totals.prologueChapters",
      );
    }
  }
  if (mainDeclaresPrologue) {
    const firstId = String(mainEntries[0]?.storylineId ?? "");
    const secondId = String(mainEntries[1]?.storylineId ?? "");
    const prologueEntries = mainEntries.filter(
      (entry) => isObject(entry) && entry.chapterType === "prologue",
    );
    const canonicalEntries = mainEntries.filter(
      (entry) => isObject(entry) && entry.chapterType === "main",
    );
    if (
      mainEntries.length !== 23 ||
      firstId !== "0" ||
      secondId !== "1" ||
      prologueEntries.length !== 1 ||
      canonicalEntries.length !== 22
    ) {
      errors.push(
        "declared prologue requires 23 ordered main chapters",
      );
    }
  } else {
    requireExact(mainEntries.length, 22, "main storyline count");
  }
  const mainStorylineIds = new Set();
  const mainQuestIds = [];
  for (const entry of mainEntries) {
    if (!isObject(entry)) {
      errors.push("main manifest contains a non-object storyline");
      continue;
    }
    const storylineId = String(entry.storylineId ?? "");
    requireNonEmptyString(storylineId, "main storylineId");
    if (mainStorylineIds.has(storylineId)) {
      errors.push(`duplicate main storyline: ${storylineId}`);
    }
    mainStorylineIds.add(storylineId);
    if (
      !Array.isArray(entry.questIds) ||
      entry.questCount !== entry.questIds.length
    ) {
      errors.push(
        `main storyline ${storylineId} questCount must match questIds`,
      );
    } else if (
      !mainDeclaresPrologue ||
      entry.chapterType !== "prologue"
    ) {
      mainQuestIds.push(...entry.questIds);
    }
    if (mainDeclaresPrologue) {
      const expectedChapterType =
        storylineId === "0" ? "prologue" : "main";
      if (entry.chapterType !== expectedChapterType) {
        errors.push(
          `main storyline ${storylineId} chapterType must be ${expectedChapterType}`,
        );
      }
    }
    for (const [key, kind] of [
      ["storyPath", "story"],
      ["jsonPath", "JSON download"],
      ["markdownPath", "Markdown download"],
    ]) {
      const relativePath = String(entry[key] ?? "");
      if (!requireFile(
        relativePath,
        `missing main ${kind} path: ${relativePath}`,
      )) {
        continue;
      }
      if (key !== "markdownPath") {
        const document = readJson(relativePath);
        if (document) {
          requireSchema(
            document,
            `main storyline ${storylineId} document`,
          );
          const documentStoryline = isObject(document.storyline)
            ? document.storyline
            : {};
          if (
            String(documentStoryline.storylineId ?? "") !== storylineId
          ) {
            errors.push(
              `main storyline ${storylineId} document storylineId must match its manifest entry`,
            );
          }
          if (
            mainDeclaresPrologue &&
            documentStoryline.chapterType !== entry.chapterType
          ) {
            errors.push(
              `main storyline ${storylineId} document chapterType must match its manifest entry`,
            );
          }
          if (!arraysEqual(document.questIds, entry.questIds)) {
            errors.push(
              `main storyline ${storylineId} document questIds must match its manifest entry`,
            );
          }
          if (storylineId === "1" && key === "storyPath") {
            const supportingQuestIds = Array.isArray(
              document.supportingQuestIds,
            )
              ? document.supportingQuestIds
              : [];
            const screenplayText = Array.isArray(document.scenes)
              ? document.scenes
                  .flatMap((scene) =>
                    Array.isArray(scene?.shots) ? scene.shots : [],
                  )
                  .flatMap((shot) =>
                    Array.isArray(shot?.blocks) ? shot.blocks : [],
                  )
                  .map((block) => String(block?.textZh ?? ""))
                  .join("\n")
              : "";
            if (
              !supportingQuestIds.includes(201002) ||
              !supportingQuestIds.includes(201003) ||
              !screenplayText.includes("悬崖") ||
              !/[拽拉]/u.test(screenplayText) ||
              !screenplayText.includes("大殿堂")
            ) {
              errors.push(
                "storyline 1 must include the cliff rescue and cathedral continuation",
              );
            }
          }
        }
      }
    }
  }
  requireExact(mainQuestIds.length, 631, "main quest membership count");
  requireExact(
    new Set(mainQuestIds).size,
    631,
    "unique main quest membership count",
  );
  const canonicalMainStorylineIds = new Set(
    mainEntries
      .filter(
        (entry) =>
          isObject(entry) &&
          (
            !mainDeclaresPrologue ||
            entry.chapterType === "main"
          ),
      )
      .map((entry) => String(entry.storylineId ?? "")),
  );

  const sideManifestPath = String(
    side.manifestPath ?? "side/manifest.json",
  );
  const sideManifest = readJson(sideManifestPath);
  const sideEntries = Array.isArray(sideManifest?.stories)
    ? sideManifest.stories
    : [];
  if (sideManifest) {
    requireSchema(sideManifest, "side manifest");
    if (sideManifest.sourceDigest !== manifest.sourceDigest) {
      errors.push("side manifest sourceDigest must match root manifest");
    }
    requireExact(
      sideManifest.totals?.classifiedNonMainQuests,
      3375,
      "side manifest totals.classifiedNonMainQuests",
    );
    requireExact(
      sideManifest.totals?.narrativeQuestSummaries,
      narrativeQuestCount,
      "side manifest totals.narrativeQuestSummaries",
    );
    requireExact(
      sideManifest.totals?.sideStories,
      sideEntries.length,
      "side manifest totals.sideStories",
    );
  }
  requireExact(
    sideEntries.length,
    side.storyCount,
    "root and side manifest story counts",
  );

  const sideStoryIds = new Set();
  for (const entry of sideEntries) {
    if (!isObject(entry)) {
      errors.push("side manifest contains a non-object story");
      continue;
    }
    const sideStoryId = String(entry.sideStoryId ?? "");
    requireNonEmptyString(sideStoryId, "side storyId");
    requireNonEmptyString(
      entry.shortSummaryZh,
      `side story ${sideStoryId} shortSummaryZh`,
    );
    if (sideStoryIds.has(sideStoryId)) {
      errors.push(`duplicate side story: ${sideStoryId}`);
    }
    sideStoryIds.add(sideStoryId);
    for (const [key, kind] of [
      ["storyPath", "screenplay"],
      ["jsonPath", "JSON download"],
      ["markdownPath", "Markdown download"],
    ]) {
      const relativePath = String(entry[key] ?? "");
      if (!requireFile(
        relativePath,
        `missing side ${kind} path: ${relativePath}`,
      )) {
        continue;
      }
      if (key !== "markdownPath") {
        const document = readJson(relativePath);
        if (document) {
          requireSchema(
            document,
            `side story ${sideStoryId} document`,
          );
          requireNonEmptyString(
            document.shortSummaryZh,
            `side story ${sideStoryId} document shortSummaryZh`,
          );
          requireNonEmptyString(
            document.fullSummaryZh,
            `side story ${sideStoryId} document fullSummaryZh`,
          );
          if (!arraysEqual(document.questIds, entry.questIds)) {
            errors.push(
              `side story ${sideStoryId} document questIds must match its manifest entry`,
            );
          }
        }
      }
    }
  }

  const summariesPath = String(
    artifacts.allSideSummariesJsonPath ??
      "downloads/all-side-summaries.json",
  );
  const summaries = readJson(summariesPath);
  if (summaries) {
    requireSchema(summaries, "side summary aggregate");
  }
  const summaryEntries = Array.isArray(summaries?.summaries)
    ? summaries.summaries
    : [];
  if (summaryEntries.length !== narrativeQuestCount) {
    errors.push(
      `narrative side summaries must cover ${narrativeQuestCount} quests`,
    );
  }
  const summarizedQuestIds = new Set();
  for (const summary of summaryEntries) {
    if (!isObject(summary)) {
      errors.push("side summary aggregate contains a non-object entry");
      continue;
    }
    if (summarizedQuestIds.has(summary.questId)) {
      errors.push(`duplicate side summary for quest ${summary.questId}`);
    }
    summarizedQuestIds.add(summary.questId);
    requireNonEmptyString(
      summary.shortSummaryZh,
      `side summary Q${summary.questId}`,
    );
  }

  const screenplayAggregatePath = String(
    artifacts.allSideScreenplaysJsonPath ??
      "downloads/all-side-screenplays.json",
  );
  const screenplayAggregate = readJson(screenplayAggregatePath);
  if (screenplayAggregate) {
    requireSchema(screenplayAggregate, "side screenplay aggregate");
  }
  const aggregateStories = Array.isArray(screenplayAggregate?.stories)
    ? screenplayAggregate.stories
    : [];
  requireExact(
    aggregateStories.length,
    sideEntries.length,
    "side screenplay aggregate story count",
  );
  const aggregateStoryIds = new Set(
    aggregateStories.map((document) =>
      String(document?.sideStory?.sideStoryId ?? ""),
    ),
  );
  for (const sideStoryId of sideStoryIds) {
    if (!aggregateStoryIds.has(sideStoryId)) {
      errors.push(
        `side screenplay aggregate is missing ${sideStoryId}`,
      );
    }
  }

  const matchByMainRoot = String(
    artifacts.matchByMainRoot ?? "matches/by-main",
  );
  const matchBySideRoot = String(
    artifacts.matchBySideRoot ?? "matches/by-side",
  );
  if (
    mainDeclaresPrologue &&
    fs.existsSync(absolute(`${matchByMainRoot}/0.json`))
  ) {
    errors.push(
      "prologue chapter 0 must not have a by-main match shard",
    );
  }
  let matchCount = 0;
  for (const storylineId of canonicalMainStorylineIds) {
    const relativePath = `${matchByMainRoot}/${storylineId}.json`;
    const shard = readJson(
      relativePath,
      `missing main match shard: ${relativePath}`,
    );
    if (!shard) {
      continue;
    }
    requireSchema(shard, `main match shard ${storylineId}`);
    const matches = Array.isArray(shard.matches) ? shard.matches : [];
    matchCount += matches.length;
    for (const match of matches) {
      if (!isObject(match)) {
        errors.push(`${relativePath} contains a non-object match`);
        continue;
      }
      if (
        match.defaultRecommendation === true &&
        (!Array.isArray(match.evidenceSignals) ||
          match.evidenceSignals.length === 0)
      ) {
        errors.push(
          "default recommendation must include evidenceSignals",
        );
      }
      if (
        match.defaultRecommendation === true &&
        !["confirmed", "high"].includes(match.level)
      ) {
        errors.push(
          "default recommendation level must be confirmed or high",
        );
      }
      if (match.defaultRecommendation === true) {
        requireNonEmptyString(
          match.placement,
          "default recommendation placement",
        );
        requireNonEmptyString(
          match.explanationZh,
          "default recommendation explanationZh",
        );
      }
      if (!sideStoryIds.has(String(match.sideStoryId ?? ""))) {
        errors.push(
          `${relativePath} references an unknown side story`,
        );
      }
      const target = isObject(match.target) ? match.target : {};
      if (
        !canonicalMainStorylineIds.has(
          String(target.storylineId ?? ""),
        )
      ) {
        errors.push(
          `${relativePath} references an unknown main storyline`,
        );
      }
    }
  }
  requireExact(matchCount, counts.matches, "root match count");
  requireExact(
    matchCount,
    sideManifest?.totals?.matches,
    "side manifest match count",
  );
  for (const sideStoryId of sideStoryIds) {
    const relativePath = `${matchBySideRoot}/${sideStoryId}.json`;
    const shard = readJson(
      relativePath,
      `missing side match shard: ${relativePath}`,
    );
    if (shard) {
      requireSchema(shard, `side match shard ${sideStoryId}`);
    }
  }

  const attestationPath = String(
    artifacts.releaseAttestationPath ??
      "release-attestation.json",
  );
  const hasAttestation = fs.existsSync(absolute(attestationPath));
  if (requireCandidate && hasAttestation) {
    errors.push(
      "candidate must not contain release-attestation.json",
    );
  } else if (hasAttestation) {
    const attestation = readJson(attestationPath);
    if (attestation) {
      requireSchema(attestation, "release attestation");
      if (attestation.publishable !== true) {
        errors.push("release attestation publishable must be true");
      }
      const checks = isObject(attestation.checks)
        ? attestation.checks
        : {};
      for (const key of [
        "candidateContentGate",
        "unitTests",
        "componentTests",
        "endToEndTests",
        "productionBuild",
        "secretScan",
      ]) {
        if (checks[key] !== true) {
          errors.push(`release attestation check ${key} must pass`);
        }
      }
    }
  }
}

if (errors.length > 0) {
  console.error([...new Set(errors)].join("\n"));
  process.exit(1);
}
