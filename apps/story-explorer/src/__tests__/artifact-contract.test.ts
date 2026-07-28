import { describe, expect, it } from "vitest";
import exporterManifest from "../../tests/fixtures/exporter-story-data/manifest.json";
import exporterStoryline from "../../tests/fixtures/exporter-story-data/storylines/4-19.json";
import exporterDownload from "../../tests/fixtures/exporter-story-data/downloads/4-19.json";
import releaseAudit from "../../tests/fixtures/story-data/audit-report.json";
import {
  validateMainStoryDocument,
  validateManifest,
  validateManifestV2,
  validateMatchShard,
  validateSideStoryDocument,
  validateStorylineDocument,
} from "../lib/artifactValidation";
import type {
  MainStoryDocument,
  Manifest,
  ManifestV2,
  SideMainMatch,
  SideStoryDocument,
  StorylineDocument,
  StorylineManifestEntry,
} from "../types";

function mainDocumentV2(): MainStoryDocument {
  return {
    schemaVersion: 2,
    storyline: {
      storylineId: "1",
      groupIds: [1],
      slug: "1",
      displayTitle: "钥之石板与边境灾祸",
    },
    titleZh: "钥之石板与边境灾祸",
    synopsisZh: "边境村庄遭遇灾祸。",
    synopsisProvenance: [
      {
        textZh: "边境村庄遭遇灾祸。",
        evidenceIds: ["Q1:summary:0001"],
      },
    ],
    questIds: [1],
    cutsceneIds: ["C1"],
    scenes: [
      {
        sceneId: "scene-1-001",
        sequence: 1,
        headingZh: "外景 · 边境村庄 · 黄昏",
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
                rationaleZh: "任务文本与过场角色标识共同支持。",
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
    dispositions: [
      {
        evidenceId: "Q1:summary:0001",
        destination: "screenplay",
        shotIds: ["shot-1-001"],
        reasonZh: "剧情摘要。",
      },
      {
        evidenceId: "C1:dialogue:0001",
        destination: "screenplay",
        shotIds: ["shot-1-001"],
        reasonZh: "已确认过场对白。",
      },
    ],
    metrics: {
      questCount: 1,
      cutsceneCount: 1,
      sceneCount: 1,
      shotCount: 1,
      narrativeEvidenceCount: 2,
      disposedEvidenceCount: 2,
    },
  };
}

function sideDocumentV2(): SideStoryDocument {
  const main = mainDocumentV2();
  return {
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
    fullSummaryZh: "守望者讲述边境出现异象的经过。",
    fullSummaryProvenance: [
      {
        textZh: "守望者讲述边境出现异象的经过。",
        evidenceIds: ["Q100:summary:0001"],
      },
    ],
    questIds: [100],
    cutsceneIds: [],
    scenes: main.scenes.map((scene) => ({
      ...scene,
      sceneId: "scene-S100-001",
      questIds: [100],
      cutsceneIds: [],
      shots: scene.shots.map((shot) => ({
        ...shot,
        shotId: "shot-S100-001",
        blocks: shot.blocks.map((block) => ({
          ...block,
          blockId: "block-S100-001",
          provenance: {
            mode: "normalized",
            evidenceIds: ["Q100:summary:0001"],
          },
        })),
        provenance: {
          questEvidenceIds: ["Q100:summary:0001"],
          cutsceneEvidenceIds: [],
        },
      })),
    })),
    dispositions: [
      {
        evidenceId: "Q100:summary:0001",
        destination: "screenplay",
        shotIds: ["shot-S100-001"],
        reasonZh: "支线剧情摘要。",
      },
    ],
    metrics: {
      questCount: 1,
      cutsceneCount: 0,
      sceneCount: 1,
      shotCount: 1,
      narrativeEvidenceCount: 1,
      disposedEvidenceCount: 1,
    },
  };
}

describe("generator artifact contract", () => {
  it("accepts the schema-v2 root manifest", () => {
    const manifest: ManifestV2 = {
      schemaVersion: 2,
      sourceDigest: "sha256:fixture",
      main: {
        manifestPath: "main/manifest.json",
        storylineCount: 22,
      },
      side: {
        manifestPath: "side/manifest.json",
        storyCount: 1905,
      },
      artifacts: {
        searchIndexPath: "search-index.json",
        auditReportPath: "audit-report.json",
      },
    };

    expect(validateManifestV2(manifest)).toEqual(manifest);
  });

  it("validates main and side shot provenance and character analysis", () => {
    expect(validateMainStoryDocument(mainDocumentV2())).toEqual(
      mainDocumentV2(),
    );
    expect(validateSideStoryDocument(sideDocumentV2())).toEqual(
      sideDocumentV2(),
    );

    const missingSource = structuredClone(mainDocumentV2());
    missingSource.scenes[0]!.shots[0]!.provenance = {
      questEvidenceIds: [],
      cutsceneEvidenceIds: [],
    };
    expect(() => validateMainStoryDocument(missingSource)).toThrow(/来源/);

    const lowConfidence = structuredClone(mainDocumentV2());
    lowConfidence.scenes[0]!.shots[0]!.characters[0]!.confidence = 0.7;
    expect(() => validateMainStoryDocument(lowConfidence)).toThrow(/0.75/);

    const noneVisible = structuredClone(mainDocumentV2());
    noneVisible.scenes[0]!.shots[0]!.characterAssessment = "none-visible";
    expect(() => validateMainStoryDocument(noneVisible)).toThrow(
      /none-visible/,
    );

    const noSummary = structuredClone(sideDocumentV2());
    noSummary.fullSummaryZh = "";
    expect(() => validateSideStoryDocument(noSummary)).toThrow(/摘要/);
  });

  it("requires structural evidence on supplement match shards", () => {
    const match: SideMainMatch = {
      sideStoryId: "S100",
      level: "confirmed",
      target: {
        storylineId: "1",
        sceneId: "scene-1-001",
        shotId: "shot-1-001",
      },
      placement: "during",
      supplementType: "character-background",
      explanationZh: "存在显式任务关系。",
      evidenceSignals: [{ kind: "typed-quest-relation" }],
      availabilityWarnings: [],
      defaultRecommendation: true,
    };
    expect(
      validateMatchShard({
        schemaVersion: 2,
        sideStoryId: "S100",
        matches: [match],
      }),
    ).toEqual({
      schemaVersion: 2,
      sideStoryId: "S100",
      matches: [match],
    });

    expect(() =>
      validateMatchShard({
        schemaVersion: 2,
        sideStoryId: "S100",
        matches: [{ ...match, evidenceSignals: [] }],
      }),
    ).toThrow(/证据/);
  });

  it("tracks the canonical release evidence total in the full-corpus fixture", () => {
    expect(releaseAudit.coverage.totalEvidenceItems).toBe(17_397);
    expect(releaseAudit.coverage.disposedEvidenceItems).toBe(17_397);
    expect(
      releaseAudit.coverage.screenplayEvidenceItems +
        releaseAudit.coverage.appendixEvidenceItems,
    ).toBe(17_397);
  });

  it("accepts bytes produced by the production exporter", () => {
    const manifest = validateManifest(exporterManifest);
    const entry = manifest.storylines[0];

    expect(entry).toBeDefined();
    expect(
      validateStorylineDocument(entry, exporterStoryline),
    ).toEqual(exporterStoryline);
    expect(
      validateStorylineDocument(entry, exporterDownload),
    ).toEqual(exporterDownload);
  });

  it("rejects storyline identity mismatches instead of rewriting them", () => {
    const manifest = exporterManifest as Manifest;
    const entry = manifest.storylines[0] as StorylineManifestEntry;
    const mismatched = structuredClone(
      exporterStoryline,
    ) as StorylineDocument;
    mismatched.storyline.storylineId = "10";

    expect(() => validateStorylineDocument(entry, mismatched)).toThrow(
      /storylineId/,
    );
  });

  it("rejects manifest and storyline quest-count mismatches", () => {
    const invalidManifest = structuredClone(exporterManifest) as Manifest;
    invalidManifest.totals.coveredMainQuests = 15;
    expect(() => validateManifest(invalidManifest)).toThrow(
      /coveredMainQuests/,
    );

    const manifest = exporterManifest as Manifest;
    const entry = manifest.storylines[0] as StorylineManifestEntry;
    const mismatched = structuredClone(
      exporterStoryline,
    ) as StorylineDocument;
    mismatched.metrics.questCount = 15;
    expect(() => validateStorylineDocument(entry, mismatched)).toThrow(
      /questCount/,
    );
  });
});
