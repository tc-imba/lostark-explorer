import * as Tabs from "@radix-ui/react-tabs";
import { useEffect, useState } from "react";
import type {
  MainManifest,
  MainStoryDocument,
  Manifest,
  SideManifest,
  StorylineDocument,
  StorylineManifestEntry,
} from "../types";
import type { AppRoute } from "../lib/routes";
import { MainNavigation } from "./MainNavigation";
import { SideNavigation } from "./SideNavigation";

interface LegacyStoryNavigationProps {
  manifest: Manifest;
  activeStorylineId: string;
  story: StorylineDocument | null;
  activeQuestId?: number;
  activeBlockId?: string;
  activeEvidenceIds: string[];
  onSelectStoryline: (entry: StorylineManifestEntry) => void;
  onSelectQuest: (questId: number) => void;
  className?: string;
}

function LegacyStoryNavigation({
  manifest,
  activeStorylineId,
  story,
  activeQuestId,
  activeBlockId,
  activeEvidenceIds,
  onSelectStoryline,
  onSelectQuest,
  className = "",
}: LegacyStoryNavigationProps) {
  const activeEntry = manifest.storylines.find(
    (entry) => entry.storylineId === activeStorylineId,
  );
  const activeScene = story?.scenes.find(
    (scene) =>
      scene.blocks.some((block) => block.blockId === activeBlockId) ||
      (activeQuestId !== undefined && scene.questIds.includes(activeQuestId)),
  );

  return (
    <nav
      className={`story-navigation ${className}`.trim()}
      aria-label="故事线导航"
    >
      <p className="eyebrow">{manifest.totals.totalStorylines} STORYLINES</p>
      <ol className="storyline-list">
        {manifest.storylines.map((entry) => {
          const active = entry.storylineId === activeStorylineId;
          return (
            <li key={entry.storylineId}>
              <a
                href={`#/story/${entry.storylineId}`}
                aria-current={active ? "page" : undefined}
                aria-label={`${entry.storylineId} ${entry.displayTitle} ${entry.questCount} 个任务`}
                className={`storyline-link ${active ? "active" : ""}`}
                onClick={(event) => {
                  event.preventDefault();
                  onSelectStoryline(entry);
                }}
              >
                <strong>{entry.storylineId}</strong>
                <span>
                  {entry.displayTitle}
                  <small>{entry.questCount} 个任务</small>
                </span>
                <span aria-hidden="true">{active ? "●" : "›"}</span>
              </a>
            </li>
          );
        })}
      </ol>

      {activeEntry ? (
        <section className="quest-index" aria-labelledby="quest-index-title">
          <h2 id="quest-index-title">当前故事线任务</h2>
          <ol>
            {activeEntry.questIds.map((questId) => (
              <li key={questId}>
                <button
                  type="button"
                  aria-current={
                    questId === activeQuestId ? "location" : undefined
                  }
                  onClick={() => onSelectQuest(questId)}
                >
                  Q{questId}
                </button>
              </li>
            ))}
          </ol>
          {activeScene ? (
            <div className="navigation-location" aria-label="当前阅读位置">
              <strong>
                场景 {String(activeScene.sequence).padStart(2, "0")}
              </strong>
              {activeEvidenceIds.map((evidenceId) => (
                <code key={evidenceId}>{evidenceId}</code>
              ))}
            </div>
          ) : null}
        </section>
      ) : null}
    </nav>
  );
}

interface CinematicStoryNavigationProps {
  mainManifest: MainManifest;
  sideManifest: SideManifest;
  route: AppRoute;
  mainDocument?: MainStoryDocument | null;
}

type StoryNavigationProps =
  | LegacyStoryNavigationProps
  | CinematicStoryNavigationProps;

export function StoryNavigation(props: StoryNavigationProps) {
  if ("manifest" in props) {
    return <LegacyStoryNavigation {...props} />;
  }
  const { mainManifest, sideManifest, route, mainDocument } = props;
  const [tab, setTab] = useState<"main" | "side">(
    route.kind === "side" ? "side" : "main",
  );
  useEffect(() => {
    if (route.kind === "side") {
      setTab("side");
    } else if (route.kind === "main") {
      setTab("main");
    }
  }, [route.kind]);

  return (
    <nav className="story-navigation cinematic-navigation" aria-label="故事导航">
      <Tabs.Root
        onValueChange={(value) => setTab(value as "main" | "side")}
        value={tab}
      >
        <Tabs.List aria-label="故事类型" className="story-kind-tabs">
          <Tabs.Trigger value="main">主线</Tabs.Trigger>
          <Tabs.Trigger value="side">支线</Tabs.Trigger>
        </Tabs.List>
        <Tabs.Content value="main">
          <MainNavigation
            activeShotId={route.kind === "main" ? route.shotId : undefined}
            activeStorylineId={
              route.kind === "main" ? route.storylineId : undefined
            }
            document={mainDocument}
            manifest={mainManifest}
          />
        </Tabs.Content>
        <Tabs.Content value="side">
          <SideNavigation
            activeSideStoryId={
              route.kind === "side" ? route.sideStoryId : undefined
            }
            manifest={sideManifest}
          />
        </Tabs.Content>
      </Tabs.Root>
    </nav>
  );
}
