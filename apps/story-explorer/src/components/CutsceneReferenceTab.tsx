import type { CutsceneSource, SourceReference } from "../types";

interface CutsceneReferenceTabProps {
  cutscenes: CutsceneSource[];
  activeReference?: SourceReference;
}

export function CutsceneReferenceTab({
  cutscenes,
  activeReference,
}: CutsceneReferenceTabProps) {
  if (cutscenes.length === 0) {
    return <p className="reference-empty">当前没有过场参考。</p>;
  }

  return (
    <div className="reference-list">
      {cutscenes.map((cutscene) => (
        <section className="reference-card" key={cutscene.cutsceneId}>
          <header>
            <span>
              CUTSCENE {cutscene.cutsceneId} · {cutscene.status}
            </span>
            <h3>过场对白与任务关联</h3>
            <p>
              任务：
              {cutscene.questIds.map((questId) => `Q${questId}`).join("、") ||
                "未解析"}
            </p>
          </header>
          {[...cutscene.entries]
            .sort(
              (left, right) =>
                (left.sequence ?? 0) - (right.sequence ?? 0),
            )
            .map((entry) => {
              const active =
                activeReference?.type === "cutscene" &&
                activeReference.itemId === entry.evidenceId;
              return (
                <article
                  className={`reference-item ${active ? "selected" : ""}`}
                  data-reference-id={entry.evidenceId}
                  data-testid={`reference-${entry.evidenceId}`}
                  key={entry.evidenceId}
                  tabIndex={-1}
                >
                  <div className="reference-item-meta">
                    <strong>
                      对白 {String(entry.sequence ?? 0).padStart(2, "0")}
                    </strong>
                    <code>{entry.evidenceId}</code>
                  </div>
                  <p>{entry.textZh || "（无可显示文本）"}</p>
                  <small>
                    角色：
                    {entry.characterId || "未知角色"}
                  </small>
                </article>
              );
            })}
          {cutscene.warnings?.map((warning) => (
            <p className="reference-warning" key={warning}>
              {warning}
            </p>
          ))}
        </section>
      ))}
    </div>
  );
}
