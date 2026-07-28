import { buildMainHash } from "../lib/routes";
import { compareStorylineIds } from "../lib/storyOrder";
import type {
  MainManifest,
  MainStoryDocument,
} from "../types";

interface MainNavigationProps {
  manifest: MainManifest;
  activeStorylineId?: string;
  document?: MainStoryDocument | null;
  activeShotId?: string;
}

export function MainNavigation({
  manifest,
  activeStorylineId,
  document,
  activeShotId,
}: MainNavigationProps) {
  const storylines = [...manifest.storylines].sort((left, right) =>
    compareStorylineIds(left.storylineId, right.storylineId),
  );

  return (
    <div className="main-navigation">
      <p className="eyebrow">{storylines.length} MAIN STORYLINES</p>
      <ol className="storyline-list">
        {storylines.map((entry) => (
          <li key={entry.storylineId}>
            <a
              aria-current={
                entry.storylineId === activeStorylineId ? "page" : undefined
              }
              className={`storyline-link ${
                entry.storylineId === activeStorylineId ? "active" : ""
              }`}
              data-testid="main-storyline-link"
              href={buildMainHash(entry.storylineId)}
            >
              <strong>{entry.storylineId}</strong>
              <span>
                {entry.displayTitle}
                <small>{entry.questCount} 个任务</small>
              </span>
              <span aria-hidden="true">›</span>
            </a>
          </li>
        ))}
      </ol>
      {document &&
      document.storyline.storylineId === activeStorylineId ? (
        <section className="scene-index" aria-label="当前主线场景">
          <h2>场景</h2>
          <ol>
            {document.scenes.map((scene) => {
              const active = scene.shots.some(
                (shot) => shot.shotId === activeShotId,
              );
              return (
                <li key={scene.sceneId}>
                  <a
                    aria-current={active ? "location" : undefined}
                    href={buildMainHash(activeStorylineId, {
                      shotId: scene.shots[0]?.shotId,
                    })}
                  >
                    <strong>
                      {String(scene.sequence).padStart(2, "0")}
                    </strong>
                    <span>{scene.headingZh}</span>
                  </a>
                </li>
              );
            })}
          </ol>
        </section>
      ) : null}
    </div>
  );
}
