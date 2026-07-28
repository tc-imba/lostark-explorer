import * as Tooltip from "@radix-ui/react-tooltip";
import { useState } from "react";
import type { SourceQuest } from "../types";

const evidenceKindLabels: Record<string, string> = {
  title: "标题",
  summary: "摘要",
  storyNode: "剧情节点",
  dialogue: "对白",
  choice: "选择",
  visual: "画面",
  result: "结果",
  failure: "失败",
  other: "其他",
};

interface CitationPreview {
  title: string;
  kind: string;
  text: string;
}

interface CitationChipProps {
  href: string;
  label?: string;
  ariaLabel?: string;
  preview?: CitationPreview;
  questId?: number;
  evidenceIds?: string[];
  returnAnchor?: string;
  onOpen?: () => void;
  loadQuest?: (questId: number) => Promise<SourceQuest>;
}

export function CitationChip({
  href,
  label,
  ariaLabel,
  preview,
  questId,
  evidenceIds = [],
  returnAnchor,
  onOpen,
  loadQuest,
}: CitationChipProps) {
  const [quest, setQuest] = useState<SourceQuest | null>(null);

  const ensurePreview = () => {
    if (!preview && !quest && loadQuest && questId !== undefined) {
      void loadQuest(questId).then(setQuest);
    }
  };

  const evidence =
    quest?.evidence.find((item) => evidenceIds.includes(item.evidenceId)) ??
    quest?.evidence[0];
  const resolvedPreview =
    preview ??
    (quest && evidence
      ? {
          title: quest.title,
          kind: evidenceKindLabels[evidence.kind] ?? evidence.kind,
          text: evidence.normalizedChinese,
        }
      : null);
  const resolvedLabel = label ?? `[Q${questId}]`;
  const resolvedAriaLabel =
    ariaLabel ?? `任务证据 Q${questId}`;

  return (
    <Tooltip.Provider delayDuration={0} skipDelayDuration={0}>
      <Tooltip.Root>
        <Tooltip.Trigger asChild>
          <a
            href={href}
            id={returnAnchor}
            data-testid={returnAnchor || undefined}
            className="citation-chip"
            aria-label={resolvedAriaLabel}
            onMouseEnter={ensurePreview}
            onFocus={ensurePreview}
            onClick={onOpen}
          >
            {resolvedLabel}
          </a>
        </Tooltip.Trigger>
        <Tooltip.Portal>
          <Tooltip.Content className="citation-preview" sideOffset={7}>
            {resolvedPreview ? (
              <>
                <strong>{resolvedPreview.title}</strong>
                <span>{resolvedPreview.kind}</span>
                <p>{resolvedPreview.text}</p>
              </>
            ) : (
              <span>正在读取任务证据…</span>
            )}
            <Tooltip.Arrow className="citation-preview-arrow" />
          </Tooltip.Content>
        </Tooltip.Portal>
      </Tooltip.Root>
    </Tooltip.Provider>
  );
}
