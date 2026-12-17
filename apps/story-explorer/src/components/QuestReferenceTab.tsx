import type {
  EvidenceDisposition,
  SourceQuest,
  SourceReference,
} from "../types";

export type QuestReferenceRecord = SourceQuest & {
  dispositions?: EvidenceDisposition[];
};

interface QuestReferenceTabProps {
  quests: QuestReferenceRecord[];
  activeReference?: SourceReference;
}

const kindLabels: Record<string, string> = {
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

export function QuestReferenceTab({
  quests,
  activeReference,
}: QuestReferenceTabProps) {
  if (quests.length === 0) {
    return <p className="reference-empty">当前没有任务参考。</p>;
  }

  return (
    <div className="reference-list">
      {quests.map((quest) => (
        <section className="reference-card" key={quest.questId}>
          <header>
            <span>QUEST Q{quest.questId}</span>
            <h3>{quest.title}</h3>
          </header>
          {quest.evidence.map((item) => {
            const disposition = quest.dispositions?.find(
              (candidate) => candidate.evidenceId === item.evidenceId,
            );
            const active =
              activeReference?.type === "quest" &&
              activeReference.itemId === item.evidenceId;
            return (
              <article
                className={`reference-item ${active ? "selected" : ""}`}
                data-reference-id={item.evidenceId}
                data-testid={`reference-${item.evidenceId}`}
                key={item.evidenceId}
                tabIndex={-1}
              >
                <div className="reference-item-meta">
                  <strong>{kindLabels[item.kind] ?? item.kind}</strong>
                  <code>{item.evidenceId}</code>
                </div>
                <p>{item.normalizedChinese}</p>
                {item.rawChinese !== item.normalizedChinese ? (
                  <details>
                    <summary>查看来源原文</summary>
                    <p>{item.rawChinese}</p>
                  </details>
                ) : null}
                <small>
                  去向：
                  {disposition?.destination === "appendix"
                    ? `参考附录 · ${disposition.appendixReason ?? "其他"}`
                    : "电影剧本或剧情参考"}
                </small>
              </article>
            );
          })}
        </section>
      ))}
    </div>
  );
}
