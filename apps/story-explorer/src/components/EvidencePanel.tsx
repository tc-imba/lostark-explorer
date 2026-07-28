import { ArrowLeft, ChevronLeft, ChevronRight } from "lucide-react";
import { useEffect, useMemo } from "react";
import type {
  EvidenceDisposition,
  EvidenceItem,
  SourceQuest,
} from "../types";
import { Button } from "./ui/Button";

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

interface EvidencePanelProps {
  quest: SourceQuest | null;
  selectedEvidenceIds: string[];
  dispositions: EvidenceDisposition[];
  onSelectEvidence: (item: EvidenceItem) => void;
  onReturn: () => void;
  className?: string;
  labelledAsAside?: boolean;
}

export function EvidencePanel({
  quest,
  selectedEvidenceIds,
  dispositions,
  onSelectEvidence,
  onReturn,
  className = "",
  labelledAsAside = true,
}: EvidencePanelProps) {
  const selectedIndex = useMemo(
    () =>
      quest?.evidence.findIndex(
        (item) => selectedEvidenceIds.includes(item.evidenceId),
      ) ?? -1,
    [quest, selectedEvidenceIds],
  );

  useEffect(() => {
    const firstEvidenceId = selectedEvidenceIds[0];
    if (!firstEvidenceId) {
      return;
    }
    document
      .querySelector(`[data-evidence-id="${CSS.escape(firstEvidenceId)}"]`)
      ?.scrollIntoView({ block: "center" });
  }, [selectedEvidenceIds]);

  const content = (
    <div className={`evidence-panel-inner ${className}`.trim()}>
      {!quest ? (
        <div className="evidence-empty">
          <h2>任务证据</h2>
          <p>选择剧本中的任务引用以查看精确来源。</p>
        </div>
      ) : (
        <>
          <header className="evidence-card-header">
            <span>QUEST {quest.questId}</span>
            <h2>{quest.title}</h2>
            <p>
              故事线 {quest.fullArcCombination.join("+")} ·{" "}
              {quest.evidence.length} 条来源
            </p>
          </header>
          <div className="evidence-toolbar">
            <Button
              variant="ghost"
              aria-label="上一条证据"
              disabled={selectedIndex <= 0}
              onClick={() => {
                if (quest.evidence[selectedIndex - 1]) {
                  onSelectEvidence(quest.evidence[selectedIndex - 1]);
                }
              }}
            >
              <ChevronLeft aria-hidden="true" size={16} />
            </Button>
            <span>
              {selectedIndex >= 0 ? selectedIndex + 1 : 1} /{" "}
              {quest.evidence.length}
            </span>
            <Button
              variant="ghost"
              aria-label="下一条证据"
              disabled={
                selectedIndex < 0 ||
                selectedIndex >= quest.evidence.length - 1
              }
              onClick={() => {
                if (quest.evidence[selectedIndex + 1]) {
                  onSelectEvidence(quest.evidence[selectedIndex + 1]);
                }
              }}
            >
              <ChevronRight aria-hidden="true" size={16} />
            </Button>
          </div>
          <div className="evidence-list">
            {quest.evidence.map((item) => {
              const selected = selectedEvidenceIds.includes(item.evidenceId);
              const disposition = dispositions.find(
                (candidate) => candidate.evidenceId === item.evidenceId,
              );
              return (
                <button
                  type="button"
                  key={item.evidenceId}
                  className={`evidence-row ${selected ? "selected" : ""}`}
                  data-testid={`evidence-${item.evidenceId}`}
                  data-evidence-id={item.evidenceId}
                  data-selected={selected ? "true" : "false"}
                  onClick={() => onSelectEvidence(item)}
                >
                  <span className="evidence-row-top">
                    <strong>{evidenceKindLabels[item.kind] ?? item.kind}</strong>
                    <code>{item.evidenceId}</code>
                  </span>
                  <span className="source-text">{item.normalizedChinese}</span>
                  {item.rawChinese !== item.normalizedChinese ? (
                    <span className="raw-text">原文：{item.rawChinese}</span>
                  ) : null}
                  <span className="destination">
                    {disposition?.destination === "appendix"
                      ? `附录 · ${disposition.appendixReason ?? "其他"}`
                      : "剧本"}
                  </span>
                </button>
              );
            })}
          </div>
          <Button className="return-button" onClick={onReturn}>
            <ArrowLeft aria-hidden="true" size={16} />
            返回剧本位置
          </Button>
        </>
      )}
    </div>
  );

  if (!labelledAsAside) {
    return content;
  }

  return (
    <aside className="evidence-panel" aria-label="任务证据">
      {content}
    </aside>
  );
}
