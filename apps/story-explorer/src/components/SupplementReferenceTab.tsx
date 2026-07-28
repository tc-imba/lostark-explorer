import { buildSideHash } from "../lib/routes";
import type { SideMainMatch, SourceReference } from "../types";

interface SupplementReferenceTabProps {
  supplements: SideMainMatch[];
  activeReference?: SourceReference;
}

const placementLabels = {
  before: "镜头之前",
  during: "镜头期间",
  after: "镜头之后",
};

export function SupplementReferenceTab({
  supplements,
  activeReference,
}: SupplementReferenceTabProps) {
  if (supplements.length === 0) {
    return <p className="reference-empty">当前没有支线补充建议。</p>;
  }

  return (
    <div className="reference-list">
      {supplements.map((match, index) => {
        const itemId = `match-${match.sideStoryId}-${match.target.shotId ?? index}`;
        const active =
          activeReference?.type === "supplement" &&
          (activeReference.itemId === itemId ||
            activeReference.refId === match.sideStoryId);
        return (
          <article
            className={`reference-card supplement-card ${
              active ? "selected" : ""
            }`}
            data-reference-id={itemId}
            data-testid={`reference-${itemId}`}
            key={`${match.sideStoryId}-${match.target.shotId}-${index}`}
            tabIndex={-1}
          >
            <header>
              <span>
                {match.level.toUpperCase()} ·{" "}
                {placementLabels[match.placement]}
              </span>
              <h3>{match.sideStoryId}</h3>
            </header>
            <p>{match.explanationZh}</p>
            <dl className="supplement-details">
              <div>
                <dt>补充类型</dt>
                <dd>{match.supplementType}</dd>
              </div>
              <div>
                <dt>结构信号</dt>
                <dd>
                  {match.evidenceSignals
                    .map((signal) => signal.kind)
                    .join("、")}
                </dd>
              </div>
            </dl>
            {match.availabilityWarnings.map((warning) => (
              <p className="reference-warning" key={warning}>
                {warning}
              </p>
            ))}
            <a
              className="reference-story-link"
              href={buildSideHash(match.sideStoryId)}
            >
              打开支线电影剧本 {match.sideStoryId}
            </a>
          </article>
        );
      })}
    </div>
  );
}
