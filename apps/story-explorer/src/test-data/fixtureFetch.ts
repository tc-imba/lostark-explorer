import manifest from "../../tests/fixtures/story-data/manifest.json";
import auditReport from "../../tests/fixtures/story-data/audit-report.json";
import releaseAttestation from "../../tests/fixtures/story-data/release-attestation.json";
import searchIndex from "../../tests/fixtures/story-data/search-index.json";
import quest817001 from "../../tests/fixtures/story-data/evidence/Q817001.json";
import quest818001 from "../../tests/fixtures/story-data/evidence/Q818001.json";
import type {
  AuditReport,
  CutsceneSource,
  CinematicSearchIndex,
  FullAuditReport,
  MainManifest,
  MainStoryDocument,
  Manifest,
  ManifestV2,
  MatchShard,
  ReleaseAttestation,
  SideManifest,
  SideStoryDocument,
  SourceQuest,
} from "../types";

const storylineModules = import.meta.glob(
  "../../tests/fixtures/story-data/storylines/*.json",
  { eager: true, import: "default" },
) as Record<string, unknown>;

const payloads = new Map<string, unknown>([
  ["story-data/manifest.json", manifest],
  ["story-data/audit-report.json", auditReport],
  ["story-data/release-attestation.json", releaseAttestation],
  ["story-data/search-index.json", searchIndex],
  ["story-data/evidence/Q817001.json", quest817001],
  ["story-data/evidence/Q818001.json", quest818001],
]);

for (const [modulePath, payload] of Object.entries(storylineModules)) {
  const filename = modulePath.split("/").at(-1);
  if (filename) {
    payloads.set(`story-data/storylines/${filename}`, payload);
  }
}

interface FixtureFetchOptions {
  attestation?: boolean;
  manifest?: Manifest;
  audit?: AuditReport;
  releaseAttestation?: ReleaseAttestation;
}

export function installFixtureFetch(options?: FixtureFetchOptions) {
  const includeAttestation = options?.attestation ?? true;

  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    const rawUrl =
      typeof input === "string"
        ? input
        : input instanceof URL
          ? input.href
          : input.url;
    const url = new URL(rawUrl, "http://localhost/");
    const key = url.pathname.replace(/^\/+/, "");

    if (
      key === "story-data/release-attestation.json" &&
      !includeAttestation
    ) {
      return new Response("Not found", { status: 404 });
    }

    const override =
      key === "story-data/manifest.json"
        ? options?.manifest
        : key === "story-data/audit-report.json"
          ? options?.audit
          : key === "story-data/release-attestation.json"
            ? options?.releaseAttestation
            : undefined;
    const payload = override ?? payloads.get(key);

    if (payload === undefined) {
      return new Response("Not found", { status: 404 });
    }

    return new Response(JSON.stringify(payload), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  });
}

const cinematicMainStorylineIds = [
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

const cinematicManifest: ManifestV2 = {
  schemaVersion: 2,
  sourceDigest: "sha256:cinematic-fixture",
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
  video: {
    manifestPath: "video/manifest.json",
    available: true,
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
};

const cinematicVideoManifest = {
  schemaVersion: 1,
  catalogPath: "video-catalog.json",
  byShotPathTemplate: "alignments/by-shot/{shotId}.json",
};

const cinematicVideoCatalog = {
  schemaVersion: 1,
  videos: [
    {
      videoId: "video-a",
      displayName: "边境灾祸录像",
      relativePath: "主线录像/边境灾祸.mp4",
      durationMs: 10_000,
    },
  ],
};

const cinematicShotVideoReferences = {
  schemaVersion: 1,
  shotId: "shot-1-001",
  videoStatus: "available",
  reviewStatus: "reviewed",
  videoReferences: [
    {
      videoId: "video-a",
      segmentId: "seg-video-a-0001",
      startMs: 1_000,
      endMs: 5_000,
      confidence: 0.95,
      status: "high-confidence",
      usage: "usable",
      reviewStatus: "reviewed",
      referenceFramePaths: [
        "frames/video-a/seg-video-a-0001/first.jpg",
      ],
    },
  ],
};

const cinematicMainManifest: MainManifest = {
  schemaVersion: 2,
  sourceDigest: cinematicManifest.sourceDigest,
  totals: {
    prologueChapters: "1 / 1",
    mainQuests: "631 / 631",
    mainStorylines: "22 / 22",
  },
  artifacts: {},
  storylines: cinematicMainStorylineIds.map((storylineId) => {
    const slug = storylineId.replaceAll("+", "-");
    const prologue = storylineId === "0";
    return {
      storylineId,
      chapterType: prologue ? "prologue" : "main",
      groupIds: prologue ? [] : storylineId.split("+").map(Number),
      slug,
      displayTitle:
        storylineId === "0"
          ? "序幕：遗忘之地"
          : storylineId === "1"
            ? "钥之石板与边境灾祸"
            : `故事线 ${storylineId}`,
      questCount: 1,
      questIds: [prologue ? 101901 : Number(storylineId.split("+")[0])],
      cutsceneCount: storylineId === "1" ? 1 : 0,
      storyPath: `main/storylines/${slug}.json`,
      jsonPath: `main/downloads/${slug}.json`,
      markdownPath: `main/downloads/${slug}.md`,
    };
  }),
};

const cinematicSideManifest: SideManifest = {
  schemaVersion: 2,
  sourceDigest: cinematicManifest.sourceDigest,
  totals: {
    classifiedNonMainQuests: 1,
    narrativeQuestSummaries: 1,
    sideStories: 1,
    matches: 1,
  },
  artifacts: {},
  mainDocumentDigests: { "1": "sha256:main-fixture" },
  stories: [
    {
      sideStoryId: "S100",
      titleZh: "守望者的请求",
      shortSummaryZh: "守望者回忆灾祸前夜。",
      questCount: 1,
      questIds: [100],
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
    },
  ],
};

const cinematicMainDocument: MainStoryDocument = {
  schemaVersion: 2,
  storyline: {
    storylineId: "1",
    chapterType: "main",
    groupIds: [1],
    slug: "1",
    displayTitle: "钥之石板与边境灾祸",
  },
  titleZh: "钥之石板与边境灾祸",
  synopsisZh: "边境村庄遭到灾祸侵袭。",
  synopsisProvenance: [],
  questIds: [1],
  cutsceneIds: ["C1"],
  scenes: [
    {
      sceneId: "scene-1-001",
      sequence: 1,
      headingZh: "外景 · 罗格希尔 · 黄昏",
      questIds: [1],
      cutsceneIds: ["C1"],
      shots: [
        {
          shotId: "shot-1-001",
          sequence: 1,
          characterAssessment: "identified",
          characters: [
            {
              characterId: "CHR1",
              displayName: "艾伦",
              status: "inferred",
              confidence: 0.82,
              evidenceIds: [
                "Q1:summary:0001",
                "C1:dialogue:0001",
              ],
              rationaleZh: "任务与过场共同支持。",
            },
          ],
          blocks: [
            {
              blockId: "block-1-001",
              type: "dialogue",
              textZh: "边境的风已经变了。",
              provenance: {
                mode: "verbatim",
                evidenceIds: ["C1:dialogue:0001"],
              },
            },
          ],
          provenance: {
            questEvidenceIds: ["Q1:summary:0001"],
            cutsceneEvidenceIds: ["C1:dialogue:0001"],
          },
        },
      ],
    },
  ],
  dispositions: [],
  metrics: {
    questCount: 1,
    cutsceneCount: 1,
    sceneCount: 1,
    shotCount: 1,
    narrativeEvidenceCount: 2,
    disposedEvidenceCount: 2,
  },
};

function cinematicDocumentFor(
  entry: MainManifest["storylines"][number],
): MainStoryDocument {
  if (entry.storylineId === "1") {
    return cinematicMainDocument;
  }
  const sceneSlug = entry.slug;
  return {
    ...cinematicMainDocument,
    storyline: {
      storylineId: entry.storylineId,
      chapterType: entry.chapterType,
      groupIds: entry.groupIds,
      slug: entry.slug,
      displayTitle: entry.displayTitle,
    },
    titleZh: entry.displayTitle,
    synopsisZh:
      entry.chapterType === "prologue"
        ? "贝拉在遗忘之地为冒险家的命运揭开序幕。"
        : `${entry.displayTitle}的电影剧情。`,
    questIds: entry.questIds,
    scenes: cinematicMainDocument.scenes.map((scene) => ({
      ...scene,
      sceneId: `scene-${sceneSlug}-001`,
      questIds: entry.questIds,
      shots: scene.shots.map((shot) => ({
        ...shot,
        shotId: `shot-${sceneSlug}-001`,
        blocks: shot.blocks.map((block) => ({
          ...block,
          blockId: `block-${sceneSlug}-001`,
          textZh:
            entry.chapterType === "prologue"
              ? "贝拉在光晕中现身，嘱托冒险家追随命运前行。"
              : block.textZh,
        })),
      })),
    })),
  };
}

const cinematicSideDocument: SideStoryDocument = {
  schemaVersion: 2,
  sideStory: {
    sideStoryId: "S100",
    rootQuestIds: [100],
    orderedQuestIds: [100],
    branches: [],
    classVariants: [],
    orderingBasis: "standalone",
    warnings: [],
  },
  availability: {
    classKeys: [],
    repeatable: false,
    historicalEvent: false,
    warnings: [],
  },
  titleZh: "守望者的请求",
  shortSummaryZh: "守望者回忆灾祸前夜。",
  fullSummaryZh: "边境守望者讲述红光升起时发生的事。",
  fullSummaryProvenance: [],
  questIds: [100],
  cutsceneIds: [],
  scenes: [
    {
      sceneId: "scene-S100-001",
      sequence: 1,
      headingZh: "外景 · 边境岗哨 · 夜",
      questIds: [100],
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
              evidenceIds: ["Q100:summary:0001"],
              rationaleZh: "来源没有明确角色身份。",
            },
          ],
          blocks: [
            {
              blockId: "block-S100-001",
              type: "fact",
              textZh: "守望者看见红光从边境升起。",
              provenance: {
                mode: "normalized",
                evidenceIds: ["Q100:summary:0001"],
              },
            },
          ],
          provenance: {
            questEvidenceIds: ["Q100:summary:0001"],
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

const cinematicQuest1: SourceQuest = {
  questId: 1,
  title: "边境的灾祸",
  inferredMainStory: true,
  fullArcCombination: [1],
  referencedQuestIds: [],
  evidence: [
    {
      evidenceId: "Q1:summary:0001",
      questId: 1,
      localizationKey: "que.1.summary",
      kind: "summary",
      rawChinese: "边境村庄遭到灾祸侵袭。",
      normalizedChinese: "边境村庄遭到灾祸侵袭。",
      explicitlyReferenced: true,
      sourceOrder: 0,
    },
  ],
};

const cinematicQuest100: SourceQuest = {
  questId: 100,
  title: "守望者的请求",
  inferredMainStory: true,
  fullArcCombination: [],
  referencedQuestIds: [],
  evidence: [
    {
      evidenceId: "Q100:summary:0001",
      questId: 100,
      localizationKey: "que.100.summary",
      kind: "summary",
      rawChinese: "守望者看见红光从边境升起。",
      normalizedChinese: "守望者看见红光从边境升起。",
      explicitlyReferenced: true,
      sourceOrder: 0,
    },
  ],
};

const cinematicCutscene: CutsceneSource = {
  cutsceneId: "C1",
  status: "confirmed",
  questIds: [1],
  characterIds: ["CHR1"],
  entries: [
    {
      evidenceId: "C1:dialogue:0001",
      sequence: 1,
      textZh: "边境的风已经变了。",
      characterId: "CHR1",
    },
  ],
};

const cinematicMatchShard: MatchShard = {
  schemaVersion: 2,
  storylineId: "1",
  matches: [
    {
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
    },
  ],
};

const cinematicSearchIndex: CinematicSearchIndex = {
  schemaVersion: 2,
  results: [
    {
      id: "side-S100",
      kind: "side-screenplay",
      titleZh: "守望者的请求",
      textZh: "守望者回忆灾祸前夜。",
      storyKind: "side",
      storyId: "S100",
    },
    {
      id: "quest-Q100",
      kind: "quest-evidence",
      titleZh: "守望者任务",
      textZh: "守望者看见红光从边境升起。",
      storyKind: "side",
      storyId: "S100",
      shotId: "shot-S100-001",
      reference: {
        type: "quest",
        refId: "Q100",
        itemId: "Q100:summary:0001",
      },
    },
    {
      id: "supplement-S100",
      kind: "supplement",
      titleZh: "守望者补充",
      textZh: "共享区域与角色，并得到文本支持。",
      storyKind: "main",
      storyId: "1",
      shotId: "shot-1-001",
      reference: {
        type: "supplement",
        refId: "S100",
        itemId: "match-S100-shot-1-001",
      },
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
};

const cinematicAudit: FullAuditReport = {
  schemaVersion: 2,
  sourceDigest: cinematicManifest.sourceDigest,
  coverage: {
    quests: "4006 / 4006",
    prologueChapters: "1 / 1",
    mainQuests: "631 / 631",
    mainStorylines: "22 / 22",
    classifiedNonMainQuests: "3375 / 3375",
    narrativeSideSummaries: "3325 / 3325",
    sideScreenplays: "1905 / 1905",
  },
  categoryCounts: {
    "narrative-world": 3172,
    alternate: 136,
  },
  matchLevelCounts: {
    confirmed: 1,
    high: 1,
    thematic: 1,
  },
  issues: [],
  candidateContentPassed: true,
  publishable: false,
};

const cinematicPayloads = new Map<string, unknown>([
  ["story-data/manifest.json", cinematicManifest],
  ["story-data/main/manifest.json", cinematicMainManifest],
  ["story-data/side/manifest.json", cinematicSideManifest],
  ["story-data/side/stories/S100.json", cinematicSideDocument],
  ["story-data/quests/Q1.json", cinematicQuest1],
  ["story-data/quests/Q100.json", cinematicQuest100],
  ["story-data/cutscenes/C1.json", cinematicCutscene],
  ["story-data/search-index.json", cinematicSearchIndex],
  ["story-data/audit-report.json", cinematicAudit],
  ["story-data/video/manifest.json", cinematicVideoManifest],
  ["story-data/video/video-catalog.json", cinematicVideoCatalog],
  [
    "story-data/video/alignments/by-shot/shot-1-001.json",
    cinematicShotVideoReferences,
  ],
  ["story-data/matches/by-main/1.json", cinematicMatchShard],
  [
    "story-data/matches/by-side/S100.json",
    { ...cinematicMatchShard, storylineId: undefined, sideStoryId: "S100" },
  ],
]);

for (const entry of cinematicMainManifest.storylines) {
  cinematicPayloads.set(
    `story-data/${entry.storyPath}`,
    cinematicDocumentFor(entry),
  );
}

interface CinematicFixtureFetchOptions {
  video?: boolean;
}

export function installCinematicFixtureFetch(
  options?: CinematicFixtureFetchOptions,
) {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    const rawUrl =
      typeof input === "string"
        ? input
        : input instanceof URL
          ? input.href
          : input.url;
    const url = new URL(rawUrl, "http://localhost/");
    const key = url.pathname.replace(/^\/+/, "");
    const payload =
      key === "story-data/manifest.json" && options?.video === false
        ? { ...cinematicManifest, video: undefined }
        : cinematicPayloads.get(key);
    if (payload === undefined) {
      return new Response("Not found", { status: 404 });
    }
    return new Response(JSON.stringify(payload), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  });
}
