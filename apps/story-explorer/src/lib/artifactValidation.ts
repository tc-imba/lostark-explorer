import type {
  MainStoryDocument,
  Manifest,
  ManifestV2,
  MatchShard,
  SideStoryDocument,
  StorylineDocument,
  StorylineManifestEntry,
} from "../types";

function fail(message: string): never {
  throw new Error(`静态剧情资料不一致：${message}`);
}

function requireObject(value: unknown, name: string): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    fail(`${name} 必须是对象`);
  }
  return value as Record<string, unknown>;
}

function equalNumbers(left: number[], right: number[]) {
  return (
    left.length === right.length &&
    left.every((value, index) => value === right[index])
  );
}

export function validateManifest(value: unknown): Manifest {
  const candidate = requireObject(value, "manifest") as unknown as Manifest;
  if (!Array.isArray(candidate.storylines) || candidate.storylines.length === 0) {
    fail("manifest.storylines 不能为空");
  }
  if (!candidate.totals || !candidate.artifacts) {
    fail("manifest 缺少 totals 或 artifacts");
  }
  if (candidate.storylines.length !== candidate.totals.totalStorylines) {
    fail("totalStorylines 与故事线条目数不一致");
  }

  const storylineIds = new Set<string>();
  const slugs = new Set<string>();
  const questIds = new Set<number>();
  let coveredMainQuests = 0;

  for (const entry of candidate.storylines) {
    if (
      !entry.storylineId ||
      !entry.slug ||
      !entry.displayTitle ||
      !entry.storyPath ||
      !entry.markdownPath ||
      !entry.jsonPath
    ) {
      fail("故事线清单条目缺少标识或静态路径");
    }
    if (storylineIds.has(entry.storylineId) || slugs.has(entry.slug)) {
      fail(`故事线标识重复：${entry.storylineId}`);
    }
    storylineIds.add(entry.storylineId);
    slugs.add(entry.slug);
    if (!Array.isArray(entry.questIds) || entry.questCount !== entry.questIds.length) {
      fail(`storyline ${entry.storylineId} questCount 与 questIds 不一致`);
    }
    coveredMainQuests += entry.questCount;
    for (const questId of entry.questIds) {
      if (questIds.has(questId)) {
        fail(`任务 Q${questId} 被多个故事线重复声明`);
      }
      questIds.add(questId);
    }
  }

  if (coveredMainQuests !== candidate.totals.coveredMainQuests) {
    fail("coveredMainQuests 与故事线任务总数不一致");
  }
  if (candidate.totals.coveredMainQuests > candidate.totals.totalMainQuests) {
    fail("coveredMainQuests 不能超过 totalMainQuests");
  }
  if (candidate.totals.validStorylines > candidate.totals.totalStorylines) {
    fail("validStorylines 不能超过 totalStorylines");
  }
  return candidate;
}

export function validateStorylineDocument(
  entry: StorylineManifestEntry,
  value: unknown,
): StorylineDocument {
  const document = requireObject(
    value,
    `storyline ${entry.storylineId}`,
  ) as unknown as StorylineDocument;
  const definition = document.storyline;
  if (!definition) {
    fail(`storyline ${entry.storylineId} 缺少 storyline 定义`);
  }
  if (definition.storylineId !== entry.storylineId) {
    fail(
      `storylineId 不匹配：manifest=${entry.storylineId}, document=${definition.storylineId}`,
    );
  }
  if (definition.slug !== entry.slug) {
    fail(`storyline ${entry.storylineId} slug 不匹配`);
  }
  if (definition.displayTitle !== entry.displayTitle) {
    fail(`storyline ${entry.storylineId} displayTitle 不匹配`);
  }
  if (!equalNumbers(definition.groupIds, entry.groupIds)) {
    fail(`storyline ${entry.storylineId} groupIds 不匹配`);
  }
  if (
    !equalNumbers(definition.questIds, entry.questIds) ||
    !equalNumbers(document.questIds, entry.questIds)
  ) {
    fail(`storyline ${entry.storylineId} questIds 不匹配`);
  }
  if (
    document.metrics?.questCount !== entry.questCount ||
    document.metrics?.sceneCoveredQuestCount > entry.questCount
  ) {
    fail(`storyline ${entry.storylineId} questCount 不匹配`);
  }
  if (!Array.isArray(document.scenes) || !Array.isArray(document.dispositions)) {
    fail(`storyline ${entry.storylineId} 缺少 scenes 或 dispositions`);
  }
  if (
    document.scenes.some(
      (scene) => scene.storylineId !== entry.storylineId,
    )
  ) {
    fail(`storyline ${entry.storylineId} 包含错误的 scene.storylineId`);
  }
  return document;
}

export function validateManifestV2(value: unknown): ManifestV2 {
  const candidate = requireObject(value, "manifest v2") as unknown as ManifestV2;
  if (candidate.schemaVersion !== 2) {
    fail("manifest v2 的 schemaVersion 必须为 2");
  }
  if (!candidate.sourceDigest) {
    fail("manifest v2 缺少 sourceDigest");
  }
  if (
    !candidate.main?.manifestPath ||
    !Number.isInteger(candidate.main.storylineCount) ||
    candidate.main.storylineCount <= 0
  ) {
    fail("manifest v2 缺少有效主线清单");
  }
  if (
    !candidate.side?.manifestPath ||
    !Number.isInteger(candidate.side.storyCount) ||
    candidate.side.storyCount <= 0
  ) {
    fail("manifest v2 缺少有效支线清单");
  }
  if (
    !candidate.artifacts?.searchIndexPath ||
    !candidate.artifacts.auditReportPath
  ) {
    fail("manifest v2 缺少搜索或审计路径");
  }
  return candidate;
}

function validateCinematicDocument(
  value: unknown,
  kind: "main" | "side",
): MainStoryDocument | SideStoryDocument {
  const candidate = requireObject(
    value,
    `${kind} screenplay`,
  ) as unknown as MainStoryDocument | SideStoryDocument;
  if (candidate.schemaVersion !== 2) {
    fail(`${kind} screenplay schemaVersion 必须为 2`);
  }
  if (!Array.isArray(candidate.scenes) || candidate.scenes.length === 0) {
    fail(`${kind} screenplay 缺少场景`);
  }
  if (
    !Array.isArray(candidate.questIds) ||
    !Array.isArray(candidate.dispositions)
  ) {
    fail(`${kind} screenplay 缺少任务或证据去向`);
  }
  for (const scene of candidate.scenes) {
    if (!scene.sceneId || !scene.headingZh || !Array.isArray(scene.shots)) {
      fail(`${kind} screenplay 场景结构无效`);
    }
    for (const shot of scene.shots) {
      const provenance = shot.provenance;
      if (
        !provenance ||
        !Array.isArray(provenance.questEvidenceIds) ||
        !Array.isArray(provenance.cutsceneEvidenceIds) ||
        provenance.questEvidenceIds.length +
          provenance.cutsceneEvidenceIds.length ===
          0
      ) {
        fail(`${kind} screenplay 镜头缺少来源`);
      }
      if (!Array.isArray(shot.characters)) {
        fail(`${kind} screenplay 镜头缺少角色分析`);
      }
      if (
        shot.characterAssessment === "none-visible" &&
        shot.characters.length > 0
      ) {
        fail("none-visible 镜头不能声明出场角色");
      }
      if (
        shot.characterAssessment !== "none-visible" &&
        shot.characters.length === 0
      ) {
        fail(`${kind} screenplay 镜头缺少角色分析`);
      }
      for (const character of shot.characters) {
        if (character.displayName === "阿曼") {
          fail("角色国服名称必须使用艾伦，不能使用阿曼");
        }
        if (
          character.status === "inferred" &&
          character.confidence < 0.75
        ) {
          fail("推测角色置信度不能低于 0.75");
        }
      }
      if (!Array.isArray(shot.blocks) || shot.blocks.length === 0) {
        fail(`${kind} screenplay 镜头缺少剧本块`);
      }
      for (const block of shot.blocks) {
        if (
          !block.blockId ||
          !block.textZh ||
          !Array.isArray(block.provenance?.evidenceIds) ||
          block.provenance.evidenceIds.length === 0
        ) {
          fail(`${kind} screenplay 剧本块缺少文本或来源`);
        }
      }
    }
  }
  return candidate;
}

export function validateMainStoryDocument(
  value: unknown,
): MainStoryDocument {
  const candidate = validateCinematicDocument(
    value,
    "main",
  ) as MainStoryDocument;
  if (!candidate.storyline?.storylineId || !candidate.synopsisZh) {
    fail("main screenplay 缺少故事线或梗概");
  }
  return candidate;
}

export function validateSideStoryDocument(
  value: unknown,
): SideStoryDocument {
  const candidate = validateCinematicDocument(
    value,
    "side",
  ) as SideStoryDocument;
  if (
    !candidate.sideStory?.sideStoryId ||
    !candidate.shortSummaryZh?.trim() ||
    !candidate.fullSummaryZh?.trim()
  ) {
    fail("side screenplay 缺少支线标识或摘要");
  }
  return candidate;
}

export function validateMatchShard(value: unknown): MatchShard {
  const candidate = requireObject(value, "match shard") as unknown as MatchShard;
  if (candidate.schemaVersion !== 2 || !Array.isArray(candidate.matches)) {
    fail("match shard 结构无效");
  }
  for (const match of candidate.matches) {
    if (
      !match.sideStoryId ||
      !match.target?.storylineId ||
      !match.explanationZh ||
      !Array.isArray(match.evidenceSignals) ||
      match.evidenceSignals.length === 0
    ) {
      fail("补充建议缺少目标、说明或证据");
    }
    if (
      match.defaultRecommendation &&
      !["confirmed", "high"].includes(match.level)
    ) {
      fail("默认补充建议只能是 confirmed 或 high");
    }
  }
  return candidate;
}
