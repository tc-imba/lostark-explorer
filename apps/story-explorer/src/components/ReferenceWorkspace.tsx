import * as Tabs from "@radix-ui/react-tabs";
import { useEffect, useState } from "react";
import type {
  CutsceneSource,
  SideMainMatch,
  SourceReference,
} from "../types";
import {
  QuestReferenceTab,
  type QuestReferenceRecord,
} from "./QuestReferenceTab";
import { CutsceneReferenceTab } from "./CutsceneReferenceTab";
import { SupplementReferenceTab } from "./SupplementReferenceTab";

type ReferenceTab = "quest" | "cutscene" | "supplement";

interface ReferenceWorkspaceProps {
  activeReference?: SourceReference;
  questIndex: Record<string, QuestReferenceRecord>;
  cutsceneIndex: Record<string, CutsceneSource>;
  supplements: SideMainMatch[];
  returnHref?: string;
}

export function ReferenceWorkspace({
  activeReference,
  questIndex,
  cutsceneIndex,
  supplements,
  returnHref,
}: ReferenceWorkspaceProps) {
  const [tab, setTab] = useState<ReferenceTab>(
    activeReference?.type ?? "quest",
  );

  useEffect(() => {
    if (activeReference?.type) {
      setTab(activeReference.type);
    }
  }, [activeReference?.type]);

  useEffect(() => {
    if (!activeReference?.itemId) {
      return;
    }
    queueMicrotask(() => {
      const target = document.querySelector<HTMLElement>(
        `[data-reference-id="${CSS.escape(activeReference.itemId)}"]`,
      );
      target?.scrollIntoView({ block: "center" });
      target?.focus();
    });
  }, [activeReference?.itemId, tab]);

  const quests =
    activeReference?.type === "quest" && questIndex[activeReference.refId]
      ? [questIndex[activeReference.refId]]
      : Object.values(questIndex);
  const cutscenes =
    activeReference?.type === "cutscene" &&
    cutsceneIndex[activeReference.refId]
      ? [cutsceneIndex[activeReference.refId]]
      : Object.values(cutsceneIndex);

  return (
    <aside className="reference-workspace" aria-label="剧情参考">
      <Tabs.Root
        className="reference-tabs"
        onValueChange={(value) => setTab(value as ReferenceTab)}
        value={tab}
      >
        <Tabs.List aria-label="参考类型" className="reference-tab-list">
          <Tabs.Trigger value="quest">任务参考</Tabs.Trigger>
          <Tabs.Trigger value="cutscene">过场参考</Tabs.Trigger>
          <Tabs.Trigger value="supplement">补充建议</Tabs.Trigger>
        </Tabs.List>
        {returnHref ? (
          <a className="reference-return-link" href={returnHref}>
            返回当前镜头
          </a>
        ) : null}
        <Tabs.Content value="quest">
          <QuestReferenceTab
            activeReference={activeReference}
            quests={quests}
          />
        </Tabs.Content>
        <Tabs.Content value="cutscene">
          <CutsceneReferenceTab
            activeReference={activeReference}
            cutscenes={cutscenes}
          />
        </Tabs.Content>
        <Tabs.Content value="supplement">
          <SupplementReferenceTab
            activeReference={activeReference}
            supplements={supplements}
          />
        </Tabs.Content>
      </Tabs.Root>
    </aside>
  );
}
