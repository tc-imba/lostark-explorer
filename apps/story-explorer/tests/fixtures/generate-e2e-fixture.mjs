import fs from "node:fs";
import path from "node:path";

const root = path.resolve(
  path.dirname(
    new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1"),
  ),
  "story-data-v2",
);
fs.rmSync(root, { recursive: true, force: true });

function writeJson(relativePath, value) {
  const output = path.join(root, relativePath);
  fs.mkdirSync(path.dirname(output), { recursive: true });
  fs.writeFileSync(output, `${JSON.stringify(value)}\n`, "utf8");
}

function writeText(relativePath, value) {
  const output = path.join(root, relativePath);
  fs.mkdirSync(path.dirname(output), { recursive: true });
  fs.writeFileSync(output, value, "utf8");
}

const storylineIds = [
  "0",
  "1",
  "2",
  "3",
  "4",
  "4+19",
  "5",
  "6",
  "7",
  "8",
  "9",
  "10",
  "11",
  "12",
  "13",
  "14",
  "15",
  "16",
  "17",
  "18",
  "19",
  "19+20",
  "20",
];
const titles = {
  "0": "序幕：遗忘之地",
  "1": "钥之石板与边境灾祸",
  "2": "尤狄亚：失落古都莫拉伊",
  "3": "希里安的王者之路",
  "4": "卢特兰的阴影",
  "4+19": "遗留之风，奔向大海",
  "5": "托托克之心",
  "6": "安忆谷比武大会",
  "7": "阿尔泰因危机",
  "8": "贝隆的黑暗追踪",
  "9": "冰封之海的黎明",
  "10": "洛恒戴尔：方舟拉迪切",
  "11": "永恩：巴魂托尔",
  "12": "费顿：黑雨与希望",
  "13": "帕普妮卡：霞光之歌",
  "14": "贝隆南部联盟军",
  "15": "罗温：殷红大地",
  "16": "破碎光明下的选择",
  "17": "普雷切：艾伦的记忆",
  "18": "弗尔代克：贤者之塔",
  "19": "命运之光",
  "19+20": "走向命运之日",
  "20": "秩序与混沌之后",
};

let remainingQuests = 631;
const mainEntries = storylineIds.map((storylineId, index) => {
  const prologue = storylineId === "0";
  const remainingStories = storylineIds.length - index;
  const questCount = prologue
    ? 1
    : Math.ceil(remainingQuests / remainingStories);
  if (!prologue) {
    remainingQuests -= questCount;
  }
  const start = (index + 1) * 100000;
  const questIds = prologue
    ? [101901]
    : Array.from(
        { length: questCount },
        (_, offset) => start + offset + 1,
      );
  const slug = storylineId.replaceAll("+", "-");
  return {
    storylineId,
    chapterType: prologue ? "prologue" : "main",
    groupIds: prologue ? [] : storylineId.split("+").map(Number),
    slug,
    displayTitle: titles[storylineId],
    questCount,
    questIds,
    cutsceneCount: storylineId === "1" ? 1 : 0,
    storyPath: `main/storylines/${slug}.json`,
    jsonPath: `main/downloads/${slug}.json`,
    markdownPath: `main/downloads/${slug}.md`,
  };
});

function mainDocument(entry) {
  const questId = entry.questIds[0];
  const cutscene = entry.storylineId === "1";
  const evidenceId = cutscene
    ? "C1:dialogue:0001"
    : `Q${questId}:summary:0001`;
  const shotId = `shot-${entry.slug}-001`;
  return {
    schemaVersion: 2,
    storyline: {
      storylineId: entry.storylineId,
      chapterType: entry.chapterType,
      groupIds: entry.groupIds,
      slug: entry.slug,
      displayTitle: entry.displayTitle,
    },
    titleZh: entry.displayTitle,
    synopsisZh: `${entry.displayTitle}的电影剧情。`,
    synopsisProvenance: [
      {
        textZh: `${entry.displayTitle}的电影剧情。`,
        evidenceIds: [`Q${questId}:summary:0001`],
      },
    ],
    questIds: entry.questIds,
    cutsceneIds: cutscene ? ["C1"] : [],
    scenes: [
      {
        sceneId: `scene-${entry.slug}-001`,
        sequence: 1,
        headingZh: `外景 · ${entry.displayTitle} · 黄昏`,
        questIds: [questId],
        cutsceneIds: cutscene ? ["C1"] : [],
        shots: [
          {
            shotId,
            sequence: 1,
            characterAssessment: cutscene ? "identified" : "unknown",
            characters: [
              cutscene
                ? {
                    characterId: "CHR1",
                    displayName: "艾伦",
                    status: "inferred",
                    confidence: 0.82,
                    evidenceIds: [
                      `Q${questId}:summary:0001`,
                      "C1:dialogue:0001",
                    ],
                    rationaleZh: "任务和过场共同支持。",
                  }
                : {
                    characterId: "unknown",
                    displayName: "未知角色",
                    status: "unknown",
                    confidence: 0,
                    evidenceIds: [`Q${questId}:summary:0001`],
                    rationaleZh: "来源没有明确身份。",
                  },
            ],
            blocks: [
              {
                blockId: `block-${entry.slug}-001`,
                type: cutscene ? "dialogue" : "fact",
                textZh: cutscene
                  ? "边境的风已经变了。"
                  : `${entry.displayTitle}的故事继续推进。`,
                provenance: {
                  mode: cutscene ? "verbatim" : "normalized",
                  evidenceIds: [evidenceId],
                },
              },
            ],
            provenance: {
              questEvidenceIds: [`Q${questId}:summary:0001`],
              cutsceneEvidenceIds: cutscene ? ["C1:dialogue:0001"] : [],
            },
          },
        ],
      },
    ],
    dispositions: [],
    metrics: {
      questCount: entry.questCount,
      cutsceneCount: cutscene ? 1 : 0,
      sceneCount: 1,
      shotCount: 1,
      narrativeEvidenceCount: cutscene ? 2 : 1,
      disposedEvidenceCount: cutscene ? 2 : 1,
    },
  };
}

for (const entry of mainEntries) {
  const document = mainDocument(entry);
  writeJson(entry.storyPath, document);
  writeJson(entry.jsonPath, document);
  writeText(
    entry.markdownPath,
    `# ${entry.displayTitle}\n\n## 场景 1\n\n电影剧本镜头。\n`,
  );
}

const sideEntry = {
  sideStoryId: "S100",
  titleZh: "守望者的请求",
  shortSummaryZh: "守望者回忆灾祸前夜。",
  questCount: 1,
  questIds: [900100],
  cutsceneCount: 0,
  availability: {
    classKeys: [],
    repeatable: false,
    historicalEvent: false,
    warnings: [],
  },
  categories: ["narrative-world"],
  regions: ["阿尔忒弥斯"],
  matchedMainStorylineIds: ["1"],
  storyPath: "side/stories/S100.json",
  jsonPath: "side/downloads/S100.json",
  markdownPath: "side/downloads/S100.md",
};
const sideDocument = {
  schemaVersion: 2,
  sideStory: {
    sideStoryId: "S100",
    rootQuestIds: [900100],
    orderedQuestIds: [900100],
    branches: [],
    classVariants: [],
    orderingBasis: "standalone",
    warnings: [],
  },
  availability: sideEntry.availability,
  titleZh: sideEntry.titleZh,
  shortSummaryZh: sideEntry.shortSummaryZh,
  fullSummaryZh: "守望者讲述边境红光升起时发生的事。",
  fullSummaryProvenance: [
    {
      textZh: "守望者讲述边境红光升起时发生的事。",
      evidenceIds: ["Q900100:summary:0001"],
    },
  ],
  questIds: [900100],
  cutsceneIds: [],
  scenes: [
    {
      sceneId: "scene-S100-001",
      sequence: 1,
      headingZh: "外景 · 边境岗哨 · 夜",
      questIds: [900100],
      cutsceneIds: [],
      shots: [
        {
          shotId: "shot-S100-001",
          sequence: 1,
          characterAssessment: "unknown",
          characters: [
            {
              characterId: "unknown",
              displayName: "未知角色",
              status: "unknown",
              confidence: 0,
              evidenceIds: ["Q900100:summary:0001"],
              rationaleZh: "来源没有明确身份。",
            },
          ],
          blocks: [
            {
              blockId: "block-S100-001",
              type: "fact",
              textZh: "守望者看见红光从边境升起。",
              provenance: {
                mode: "normalized",
                evidenceIds: ["Q900100:summary:0001"],
              },
            },
          ],
          provenance: {
            questEvidenceIds: ["Q900100:summary:0001"],
            cutsceneEvidenceIds: [],
          },
        },
      ],
    },
  ],
  dispositions: [],
  metrics: {
    questCount: 1,
    cutsceneCount: 0,
    sceneCount: 1,
    shotCount: 1,
    narrativeEvidenceCount: 1,
    disposedEvidenceCount: 1,
  },
};
writeJson(sideEntry.storyPath, sideDocument);
writeJson(sideEntry.jsonPath, sideDocument);
writeText(
  sideEntry.markdownPath,
  "# 守望者的请求\n\n## 电影剧本\n\n守望者看见红光。\n",
);

const match = {
  sideStoryId: "S100",
  level: "high",
  target: {
    storylineId: "1",
    sceneId: "scene-1-001",
    shotId: "shot-1-001",
  },
  placement: "during",
  supplementType: "worldbuilding",
  explanationZh: "共享区域与角色，并得到文本支持。",
  evidenceSignals: [
    { kind: "shared-zone" },
    { kind: "shared-character" },
  ],
  availabilityWarnings: [],
  defaultRecommendation: true,
};
writeJson("matches/by-main/1.json", {
  schemaVersion: 2,
  storylineId: "1",
  matches: [match],
});
writeJson("matches/by-side/S100.json", {
  schemaVersion: 2,
  sideStoryId: "S100",
  matches: [match],
});

writeJson("quests/Q900100.json", {
  questId: 900100,
  title: "守望者的请求",
  inferredMainStory: true,
  fullArcCombination: [],
  referencedQuestIds: [],
  evidence: [
    {
      evidenceId: "Q900100:summary:0001",
      questId: 900100,
      localizationKey: "que.900100.summary",
      kind: "summary",
      rawChinese: "守望者看见红光从边境升起。",
      normalizedChinese: "守望者看见红光从边境升起。",
      explicitlyReferenced: true,
      sourceOrder: 0,
    },
  ],
});
writeJson("cutscenes/C1.json", {
  cutsceneId: "C1",
  status: "confirmed",
  questIds: [100001],
  characterIds: ["CHR1"],
  entries: [
    {
      evidenceId: "C1:dialogue:0001",
      sequence: 1,
      textZh: "边境的风已经变了。",
      characterId: "CHR1",
    },
  ],
});

const mainManifest = {
  schemaVersion: 2,
  sourceDigest: "sha256:e2e-v2",
  totals: {
    prologueChapters: "1 / 1",
    mainQuests: "631 / 631",
    mainStorylines: "22 / 22",
  },
  artifacts: {
    allJsonPath: "downloads/all-main.json",
    allMarkdownPath: "downloads/all-main.md",
  },
  storylines: mainEntries,
};
const sideManifest = {
  schemaVersion: 2,
  sourceDigest: "sha256:e2e-v2",
  totals: {
    classifiedNonMainQuests: 3375,
    narrativeQuestSummaries: 3325,
    sideStories: 1,
    matches: 1,
  },
  artifacts: {},
  mainDocumentDigests: { "1": "sha256:main-e2e" },
  stories: [sideEntry],
};
writeJson("main/manifest.json", mainManifest);
writeJson("side/manifest.json", sideManifest);
writeJson("downloads/all-main.json", {
  schemaVersion: 2,
  storylines: mainEntries.map(mainDocument),
});
writeText(
  "downloads/all-main.md",
  mainEntries.map((entry) => `# ${entry.displayTitle}`).join("\n\n"),
);
writeJson("downloads/all-side-summaries.json", {
  schemaVersion: 2,
  summaries: [
    {
      questId: 900100,
      shortSummaryZh: sideEntry.shortSummaryZh,
    },
  ],
});
writeText(
  "downloads/all-side-summaries.md",
  "# 支线摘要\n\n守望者回忆灾祸前夜。\n",
);
writeJson("downloads/all-side-screenplays.json", {
  schemaVersion: 2,
  stories: [sideDocument],
});

writeJson("search-index.json", {
  schemaVersion: 2,
  results: [
    {
      id: "main-0",
      kind: "main-screenplay",
      titleZh: "序幕：遗忘之地",
      textZh: "贝拉在遗忘之地为冒险家的命运揭开序幕。",
      storyKind: "main",
      storyId: "0",
    },
    {
      id: "side-S100",
      kind: "side-screenplay",
      titleZh: "守望者的请求",
      textZh: "守望者回忆灾祸前夜。",
      storyKind: "side",
      storyId: "S100",
    },
    {
      id: "cutscene-C1",
      kind: "cutscene-evidence",
      titleZh: "边境过场",
      textZh: "边境的风已经变了。",
      storyKind: "main",
      storyId: "1",
      shotId: "shot-1-001",
      reference: {
        type: "cutscene",
        refId: "C1",
        itemId: "C1:dialogue:0001",
      },
    },
  ],
});
writeJson("audit-report.json", {
  schemaVersion: 2,
  sourceDigest: "sha256:e2e-v2",
  coverage: {
    quests: "4006 / 4006",
    prologueChapters: "1 / 1",
    mainQuests: "631 / 631",
    mainStorylines: "22 / 22",
    classifiedNonMainQuests: "3375 / 3375",
    narrativeSideSummaries: "3325 / 3325",
    sideScreenplays: "1 / 1",
  },
  categoryCounts: { "narrative-world": 1 },
  matchLevelCounts: { confirmed: 0, high: 1, thematic: 0 },
  issues: [],
  candidateContentPassed: true,
  publishable: false,
});
writeJson("manifest.json", {
  schemaVersion: 2,
  sourceDigest: "sha256:e2e-v2",
  main: {
    manifestPath: "main/manifest.json",
    prologueCount: 1,
    chapterCount: 23,
    storylineCount: 22,
  },
  side: {
    manifestPath: "side/manifest.json",
    storyCount: 1,
  },
  artifacts: {
    searchIndexPath: "search-index.json",
    auditReportPath: "audit-report.json",
    allMainJsonPath: "downloads/all-main.json",
    allMainMarkdownPath: "downloads/all-main.md",
    allSideSummariesJsonPath: "downloads/all-side-summaries.json",
    allSideSummariesMarkdownPath: "downloads/all-side-summaries.md",
    allSideScreenplaysJsonPath: "downloads/all-side-screenplays.json",
  },
});
