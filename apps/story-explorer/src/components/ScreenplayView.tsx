import * as Collapsible from "@radix-ui/react-collapsible";
import * as Popover from "@radix-ui/react-popover";
import { ChevronDown } from "lucide-react";
import {
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import type {
  AdaptationKind,
  AppendixReason,
  EvidenceItem,
  MainStoryDocument,
  ScreenplayBlock,
  ScreenplayBlockType,
  SideStoryDocument,
  SourceQuest,
  SourceReference,
  StorylineDocument,
} from "../types";
import { buildStoryHash } from "../lib/routes";
import { CitationChip } from "./CitationChip";

const blockLabels: Record<ScreenplayBlockType, string> = {
  action: "动作",
  dialogue: "对白",
  fact: "事实",
  choice: "选择",
  visual: "画面",
  result: "结果",
};

const adaptationLabels: Record<AdaptationKind, string> = {
  bridge: "衔接",
  compression: "压缩",
  reorder: "重排",
  "merged-dialogue": "合并对白",
  "rewritten-dialogue": "改写对白",
  "inferred-action": "推断动作",
  "inferred-setting": "推断场景",
  "inferred-character": "推断角色",
  other: "其他",
};

const appendixLabels: Record<AppendixReason, string> = {
  duplicate: "重复资料",
  "ui-only": "仅用于界面",
  "non-narrative": "非叙事资料",
  conflicting: "来源冲突",
  "chronology-uncertain": "编年不确定",
  "speaker-uncertain": "说话者不确定",
  "retained-verbatim": "保留原文",
  other: "其他",
};

function CharacterLabel({
  block,
  onOpenEvidence,
}: {
  block: ScreenplayBlock;
  onOpenEvidence: (
    questId: number,
    evidenceIds: string[],
    blockId: string,
    returnAnchor: string,
  ) => void;
}) {
  const character = block.character;
  if (!character) {
    return null;
  }

  if (character.status === "inferred") {
    const baseName = character.displayName.replace(/（推断）$/, "");
    const label = `${baseName}（推断，${Math.round(
      character.confidence * 100,
    )}%）`;
    return (
      <Popover.Root>
        <Popover.Trigger asChild>
          <button
            type="button"
            className="character-label inferred"
            aria-label={`查看角色归属 ${label}`}
          >
            {label}
          </button>
        </Popover.Trigger>
        <Popover.Portal>
          <Popover.Content
            className="character-attribution-popover"
            aria-label="角色归属说明"
            sideOffset={7}
          >
            <strong>角色归属说明</strong>
            <p>{character.rationaleZh}</p>
            <div className="character-evidence">
              {character.evidenceIds.map((evidenceId) => {
                const questId = Number(
                  evidenceId.match(/^Q(\d+):/)?.[1],
                );
                return (
                  <button
                    type="button"
                    key={evidenceId}
                    onClick={() =>
                      onOpenEvidence(
                        questId,
                        [evidenceId],
                        block.blockId,
                        `character-${block.blockId}`,
                      )
                    }
                  >
                    {evidenceId}
                  </button>
                );
              })}
            </div>
            <Popover.Arrow className="adaptation-arrow" />
          </Popover.Content>
        </Popover.Portal>
      </Popover.Root>
    );
  }

  return (
    <span className={`character-label ${character.status}`}>
      {character.status === "unknown" ? "未知角色" : character.displayName}
    </span>
  );
}

interface LegacyScreenplayViewProps {
  story: StorylineDocument;
  loadQuest: (questId: number) => Promise<SourceQuest>;
  onOpenEvidence: (
    questId: number,
    evidenceIds: string[],
    blockId: string,
    returnAnchor: string,
  ) => void;
  activeBlockId?: string;
  activeAppendixEntryId?: string;
}

function LegacyScreenplayView({
  story,
  loadQuest,
  onOpenEvidence,
  activeBlockId,
  activeAppendixEntryId,
}: LegacyScreenplayViewProps) {
  const [appendixOpen, setAppendixOpen] = useState(
    Boolean(activeAppendixEntryId),
  );
  const [appendixEvidence, setAppendixEvidence] = useState<
    Map<string, EvidenceItem>
  >(new Map());

  useEffect(() => {
    const targetId = activeAppendixEntryId ?? activeBlockId;
    if (!targetId) {
      return;
    }
    if (activeAppendixEntryId) {
      setAppendixOpen(true);
    }
    queueMicrotask(() => {
      const target = document.getElementById(targetId);
      target?.scrollIntoView({ block: "center" });
      target?.focus();
    });
  }, [activeAppendixEntryId, activeBlockId, story.storyline.storylineId]);

  const appendixQuestIds = useMemo(
    () => [...new Set(story.appendix.flatMap((entry) => entry.questIds))],
    [story.appendix],
  );

  useEffect(() => {
    let cancelled = false;
    void Promise.all(appendixQuestIds.map(loadQuest)).then((quests) => {
      if (cancelled) {
        return;
      }
      setAppendixEvidence(
        new Map(
          quests.flatMap((quest) =>
            quest.evidence.map((evidence) => [
              evidence.evidenceId,
              evidence,
            ] as const),
          ),
        ),
      );
    });
    return () => {
      cancelled = true;
    };
  }, [appendixQuestIds, loadQuest]);

  return (
    <main className="screenplay" aria-label="完整剧本">
      <header className="story-header">
        <p className="eyebrow">
          STORYLINE {story.storyline.storylineId} · 完整剧本
        </p>
        <h1>{story.storyline.displayTitle}</h1>
        <p className="story-synopsis">{story.synopsisZh}</p>
        <dl className="story-stats">
          <div>
            <dt>任务</dt>
            <dd>{story.metrics.questCount}</dd>
          </div>
          <div>
            <dt>场景覆盖</dt>
            <dd>{story.metrics.sceneCoveredQuestCount}</dd>
          </div>
          <div>
            <dt>证据去向</dt>
            <dd>
              {story.metrics.disposedEvidenceItems}/
              {story.metrics.totalEvidenceItems}
            </dd>
          </div>
          <div>
            <dt>未覆盖</dt>
            <dd>
              {story.metrics.totalEvidenceItems -
                story.metrics.disposedEvidenceItems}
            </dd>
          </div>
        </dl>
      </header>

      <div className="screenplay-scenes">
        {story.scenes.map((scene) => (
          <section className="scene" key={scene.sceneId}>
            <div className="act-divider">
              场景 {String(scene.sequence).padStart(2, "0")}
            </div>
            <h2>{scene.headingZh}</h2>
            <div className="scene-quests" aria-label="场景任务覆盖">
              {scene.questIds.map((questId) => (
                <span key={questId}>Q{questId}</span>
              ))}
            </div>
            {scene.blocks.map((block) => (
              <article
                key={block.blockId}
                id={block.blockId}
                data-testid={`block-${block.blockId}`}
                data-search-highlight={
                  activeBlockId === block.blockId ? "true" : undefined
                }
                tabIndex={-1}
                className={`screenplay-block block-${block.type}`}
              >
                <div className="block-meta">
                  <span className="block-type">{blockLabels[block.type]}</span>
                  {block.provenance.mode === "normalized" ? (
                    <span className="muted-badge">文本清洗</span>
                  ) : null}
                  {block.provenance.mode === "adapted" &&
                  block.provenance.adaptation ? (
                    <Popover.Root>
                      <Popover.Trigger asChild>
                        <button
                          type="button"
                          className="adaptation-trigger"
                          aria-label="查看改编说明"
                        >
                          改编
                        </button>
                      </Popover.Trigger>
                      <Popover.Portal>
                        <Popover.Content
                          className="adaptation-popover"
                          sideOffset={7}
                        >
                          <div className="adaptation-kinds">
                            {block.provenance.adaptation.kinds.map((kind) => (
                              <span key={kind}>{adaptationLabels[kind]}</span>
                            ))}
                          </div>
                          <p>{block.provenance.adaptation.noteZh}</p>
                          <Popover.Arrow className="adaptation-arrow" />
                        </Popover.Content>
                      </Popover.Portal>
                    </Popover.Root>
                  ) : null}
                </div>
                <CharacterLabel
                  block={block}
                  onOpenEvidence={onOpenEvidence}
                />
                <p className="block-text">{block.textZh}</p>
                <div className="block-citations">
                  {block.provenance.questIds.map((questId) => {
                    const evidenceIds = block.provenance.evidenceIds.filter(
                      (candidate) => candidate.startsWith(`Q${questId}:`),
                    );
                    const returnAnchor = `citation-${block.blockId}-${questId}`;
                    return (
                      <CitationChip
                        key={`${block.blockId}-${questId}`}
                        href={buildStoryHash(
                          story.storyline.storylineId,
                          {
                            questId,
                            evidenceIds,
                            blockId: block.blockId,
                            returnAnchor,
                          },
                        )}
                        questId={questId}
                        evidenceIds={evidenceIds}
                        returnAnchor={returnAnchor}
                        loadQuest={loadQuest}
                        onOpen={() =>
                          onOpenEvidence(
                            questId,
                            evidenceIds,
                            block.blockId,
                            returnAnchor,
                          )
                        }
                      />
                    );
                  })}
                </div>
              </article>
            ))}
          </section>
        ))}
      </div>

      <Collapsible.Root
        className="appendix"
        open={appendixOpen}
        onOpenChange={setAppendixOpen}
      >
        <Collapsible.Trigger className="appendix-trigger">
          <span>证据附录</span>
          <span>{story.appendix.length} 项</span>
          <ChevronDown aria-hidden="true" size={16} />
        </Collapsible.Trigger>
        <Collapsible.Content>
          {story.appendix.map((entry) => {
            const evidenceItems = entry.evidenceIds
              .map((evidenceId) => appendixEvidence.get(evidenceId))
              .filter((item): item is EvidenceItem => Boolean(item));
            return (
            <article
              key={entry.appendixEntryId}
              id={entry.appendixEntryId}
              data-testid={`appendix-${entry.appendixEntryId}`}
              data-search-highlight={
                activeAppendixEntryId === entry.appendixEntryId
                  ? "true"
                  : undefined
              }
              tabIndex={-1}
              className="appendix-entry"
            >
              <strong>{appendixLabels[entry.reason]}</strong>
              {entry.sourceTextZh.map((text) => (
                <p key={text}>{text}</p>
              ))}
              <small>{entry.noteZh}</small>
              <code>{entry.evidenceIds.join(" · ")}</code>
              {[...new Set(evidenceItems.map((item) => item.kind))].map(
                (kind) => (
                  <span className="appendix-relationship" key={kind}>
                    来源类型：
                    {{
                      title: "标题",
                      summary: "摘要",
                      storyNode: "剧情节点",
                      dialogue: "对白",
                      choice: "选择",
                      visual: "画面",
                      result: "结果",
                      failure: "失败",
                      other: "其他",
                    }[kind]}
                  </span>
                ),
              )}
              {evidenceItems
                .filter((item) => item.duplicateOf)
                .map((item) => (
                  <span
                    className="appendix-relationship"
                    key={`${item.evidenceId}-duplicate`}
                  >
                    重复自 {item.duplicateOf}
                  </span>
                ))}
              {entry.reason === "conflicting" ? (
                <span className="appendix-relationship">
                  冲突关系：保留冲突来源
                </span>
              ) : null}
              <div>
                {entry.questIds.map((questId) => (
                  <CitationChip
                    key={`${entry.appendixEntryId}-${questId}`}
                    href={buildStoryHash(
                      story.storyline.storylineId,
                      {
                        questId,
                        evidenceIds: entry.evidenceIds.filter((candidate) =>
                          candidate.startsWith(`Q${questId}:`),
                        ),
                        blockId: entry.appendixEntryId,
                        returnAnchor: `citation-${entry.appendixEntryId}-${questId}`,
                        appendixEntryId: entry.appendixEntryId,
                      },
                    )}
                    questId={questId}
                    evidenceIds={entry.evidenceIds.filter((candidate) =>
                      candidate.startsWith(`Q${questId}:`),
                    )}
                    returnAnchor={`citation-${entry.appendixEntryId}-${questId}`}
                    loadQuest={loadQuest}
                    onOpen={() =>
                      onOpenEvidence(
                        questId,
                        entry.evidenceIds.filter((candidate) =>
                          candidate.startsWith(`Q${questId}:`),
                        ),
                        entry.appendixEntryId,
                        `citation-${entry.appendixEntryId}-${questId}`,
                      )
                    }
                  />
                ))}
              </div>
            </article>
          )})}
        </Collapsible.Content>
      </Collapsible.Root>
    </main>
  );
}

interface CinematicScreenplayViewProps {
  document: MainStoryDocument | SideStoryDocument;
  activeShotId?: string;
  renderCitation: (
    reference: SourceReference,
    shotId?: string,
  ) => ReactNode;
}

function sourceReference(evidenceId: string): SourceReference | null {
  if (/^Q\d+:/.test(evidenceId)) {
    return {
      type: "quest",
      refId: evidenceId.split(":", 1)[0] ?? evidenceId,
      itemId: evidenceId,
    };
  }
  if (/^C[^:]+:/.test(evidenceId)) {
    return {
      type: "cutscene",
      refId: evidenceId.split(":", 1)[0] ?? evidenceId,
      itemId: evidenceId,
    };
  }
  return null;
}

function CinematicScreenplayView({
  document: screenplay,
  activeShotId,
  renderCitation,
}: CinematicScreenplayViewProps) {
  const isMain = "storyline" in screenplay;
  const storyId = isMain
    ? screenplay.storyline.storylineId
    : screenplay.sideStory.sideStoryId;
  const summary = isMain
    ? screenplay.synopsisZh
    : screenplay.shortSummaryZh;

  useEffect(() => {
    if (!activeShotId) {
      return;
    }
    queueMicrotask(() => {
      const target = document.getElementById(activeShotId);
      target?.scrollIntoView({ block: "center" });
      target?.focus();
    });
  }, [activeShotId, storyId]);

  return (
    <main className="screenplay cinematic-screenplay" aria-label="完整剧本">
      <header className="story-header">
        <p className="eyebrow">
          {isMain ? "MAIN STORY" : "SIDE STORY"} {storyId} · 电影剧本
        </p>
        <h1>{screenplay.titleZh}</h1>
        <p className="story-synopsis">{summary}</p>
        {!isMain ? (
          <>
            <p className="story-full-summary">
              {screenplay.fullSummaryZh}
            </p>
            <div className="availability-badges">
              {screenplay.availability.classKeys.map((classKey) => (
                <span key={classKey}>职业：{classKey}</span>
              ))}
              {screenplay.availability.repeatable ? (
                <span>可重复</span>
              ) : null}
              {screenplay.availability.historicalEvent ? (
                <span>历史活动</span>
              ) : null}
            </div>
          </>
        ) : null}
        <dl className="story-stats">
          <div>
            <dt>任务</dt>
            <dd>{screenplay.metrics.questCount}</dd>
          </div>
          <div>
            <dt>场景</dt>
            <dd>{screenplay.metrics.sceneCount}</dd>
          </div>
          <div>
            <dt>镜头</dt>
            <dd>{screenplay.metrics.shotCount}</dd>
          </div>
          <div>
            <dt>过场</dt>
            <dd>{screenplay.metrics.cutsceneCount}</dd>
          </div>
        </dl>
      </header>

      <div className="screenplay-scenes">
        {screenplay.scenes.map((scene) => (
          <section className="scene cinematic-scene" key={scene.sceneId}>
            <div className="act-divider">
              场景 {String(scene.sequence).padStart(2, "0")}
            </div>
            <h2>{scene.headingZh}</h2>
            {scene.shots.map((shot) => (
              <article
                className="cinematic-shot"
                data-search-highlight={
                  activeShotId === shot.shotId ? "true" : undefined
                }
                data-testid={`shot-${shot.shotId}`}
                id={shot.shotId}
                key={shot.shotId}
                tabIndex={-1}
              >
                <div className="shot-heading">
                  镜头 {String(shot.sequence).padStart(2, "0")}
                </div>
                <div
                  className="shot-characters"
                  aria-label="出场角色分析"
                >
                  {shot.characterAssessment === "none-visible" ? (
                    <span className="character-label none-visible">
                      无可见角色
                    </span>
                  ) : (
                    shot.characters.map((character) => {
                      const label =
                        character.status === "inferred"
                          ? `${character.displayName}（推测，${Math.round(
                              character.confidence * 100,
                            )}%）`
                          : character.status === "unknown"
                            ? "未知角色"
                            : character.displayName;
                      return (
                        <span
                          className={`character-label ${character.status}`}
                          key={`${shot.shotId}-${character.characterId}-${label}`}
                          title={character.rationaleZh}
                        >
                          {label}
                        </span>
                      );
                    })
                  )}
                </div>
                {shot.blocks.map((block) => (
                  <div
                    className={`screenplay-block block-${block.type}`}
                    id={block.blockId}
                    key={block.blockId}
                  >
                    <div className="block-meta">
                      <span className="block-type">
                        {blockLabels[block.type]}
                      </span>
                      {block.provenance.mode === "verbatim" ? (
                        <span className="muted-badge">过场原文</span>
                      ) : null}
                      {block.provenance.mode === "adapted" ? (
                        <span className="muted-badge">证据改编</span>
                      ) : null}
                    </div>
                    <p className="block-text">{block.textZh}</p>
                    <div className="block-citations">
                      {block.provenance.evidenceIds.map((evidenceId) => {
                        const reference = sourceReference(evidenceId);
                        return reference ? (
                          <span key={evidenceId}>
                            {renderCitation(reference, shot.shotId)}
                          </span>
                        ) : null;
                      })}
                    </div>
                  </div>
                ))}
              </article>
            ))}
          </section>
        ))}
      </div>
    </main>
  );
}

type ScreenplayViewProps =
  | LegacyScreenplayViewProps
  | CinematicScreenplayViewProps;

export function ScreenplayView(props: ScreenplayViewProps) {
  if ("document" in props) {
    return <CinematicScreenplayView {...props} />;
  }
  return <LegacyScreenplayView {...props} />;
}
