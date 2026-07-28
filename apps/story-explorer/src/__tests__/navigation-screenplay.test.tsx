import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { ScreenplayView } from "../components/ScreenplayView";
import { installFixtureFetch } from "../test-data/fixtureFetch";
import type { MainStoryDocument, SideStoryDocument } from "../types";

function cinematicDocument(): MainStoryDocument {
  return {
    schemaVersion: 2,
    storyline: {
      storylineId: "1",
      groupIds: [1],
      slug: "1",
      displayTitle: "钥之石板与边境灾祸",
    },
    titleZh: "钥之石板与边境灾祸",
    synopsisZh: "边境村庄遭到灾祸侵袭。",
    synopsisProvenance: [],
    questIds: [1],
    cutsceneIds: [],
    scenes: [
      {
        sceneId: "scene-1-001",
        sequence: 1,
        headingZh: "外景 · 罗格希尔 · 黄昏",
        questIds: [1],
        cutsceneIds: [],
        shots: [
          {
            shotId: "shot-1-001",
            sequence: 1,
            characterAssessment: "identified",
            characters: [
              {
                characterId: "CHR1",
                displayName: "艾伦",
                status: "inferred",
                confidence: 0.82,
                evidenceIds: [
                  "Q1:summary:0001",
                  "Q1:dialogue:0001",
                ],
                rationaleZh: "两条来源共同支持。",
              },
            ],
            blocks: [
              {
                blockId: "block-1-001",
                type: "dialogue",
                textZh: "必须赶在灾祸之前抵达村庄。",
                provenance: {
                  mode: "normalized",
                  evidenceIds: ["Q1:dialogue:0001"],
                },
              },
            ],
            provenance: {
              questEvidenceIds: ["Q1:dialogue:0001"],
              cutsceneEvidenceIds: [],
            },
          },
        ],
      },
    ],
    dispositions: [],
    metrics: {
      questCount: 1,
      cutsceneCount: 0,
      sceneCount: 1,
      shotCount: 1,
      narrativeEvidenceCount: 1,
      disposedEvidenceCount: 1,
    },
  };
}

describe("storyline navigation and screenplay rendering", () => {
  beforeEach(() => {
    window.location.hash = "#/story/4+19";
    vi.restoreAllMocks();
    installFixtureFetch();
  });

  it("selects a storyline from the 22-entry navigation and updates the hash route", async () => {
    const user = userEvent.setup();
    render(<App />);

    await screen.findByRole("heading", {
      level: 1,
      name: "遗留之风，远去之梦",
    });
    const navigation = screen.getByRole("navigation", { name: "故事线导航" });
    expect(within(navigation).getAllByRole("link")).toHaveLength(22);

    await user.click(
      within(navigation).getByRole("link", { name: /10 洛恒戴尔 30 个任务/ }),
    );

    expect(
      await screen.findByRole("heading", { level: 1, name: "洛恒戴尔" }),
    ).toBeInTheDocument();
    expect(window.location.hash).toBe("#/story/10");
  });

  it("renders schema-v2 scenes, shots, and inferred character analysis", () => {
    render(
      <ScreenplayView
        document={cinematicDocument()}
        activeShotId="shot-1-001"
        renderCitation={(reference) => (
          <a href={`#${reference.itemId}`}>{reference.itemId}</a>
        )}
      />,
    );

    expect(
      screen.getByRole("heading", {
        name: "外景 · 罗格希尔 · 黄昏",
      }),
    ).toBeVisible();
    expect(screen.getByTestId("shot-shot-1-001")).toHaveAttribute(
      "data-search-highlight",
      "true",
    );
    expect(screen.getByText("艾伦（推测，82%）")).toBeVisible();
    expect(screen.queryByText(/任务覆盖/)).not.toBeInTheDocument();
  });

  it("renders side summaries and none-visible shots in the same movie format", () => {
    const main = cinematicDocument();
    const side: SideStoryDocument = {
      schemaVersion: 2,
      sideStory: {
        sideStoryId: "S100",
        rootQuestIds: [100],
        orderedQuestIds: [100],
        branches: [],
        classVariants: [],
        orderingBasis: "standalone",
        warnings: [],
      },
      availability: {
        classKeys: [],
        repeatable: false,
        historicalEvent: false,
        warnings: [],
      },
      titleZh: "守望者的请求",
      shortSummaryZh: "守望者回忆灾祸前夜。",
      fullSummaryZh: "边境的守望者讲述红光升起时发生的事。",
      fullSummaryProvenance: [],
      questIds: [100],
      cutsceneIds: [],
      scenes: main.scenes.map((scene) => ({
        ...scene,
        sceneId: "scene-S100-001",
        shots: scene.shots.map((shot) => ({
          ...shot,
          shotId: "shot-S100-001",
          characterAssessment: "none-visible",
          characters: [],
        })),
      })),
      dispositions: [],
      metrics: main.metrics,
    };

    render(
      <ScreenplayView
        document={side}
        renderCitation={() => null}
      />,
    );

    expect(
      screen.getByRole("heading", { level: 1, name: "守望者的请求" }),
    ).toBeVisible();
    expect(screen.getByText("守望者回忆灾祸前夜。")).toBeVisible();
    expect(screen.getByText("无可见角色")).toBeVisible();
  });

  it("renders every screenplay block type with restrained semantic labels", async () => {
    render(<App />);
    const screenplay = await screen.findByRole("main", { name: "完整剧本" });

    for (const label of [
      "动作",
      "对白",
      "事实",
      "选择",
      "画面",
      "结果",
    ]) {
      expect(within(screenplay).getAllByText(label).length).toBeGreaterThan(0);
    }

    expect(
      within(screenplay).getByText("我理解艾伦。 / 我理解希里安。"),
    ).toBeInTheDocument();
    expect(
      within(screenplay).getByText("希里安将亲笔命令书交给主角。"),
    ).toBeInTheDocument();
  });

  it("shows adaptation details and character confidence without inventing unknown names", async () => {
    const user = userEvent.setup();
    render(<App />);

    await screen.findByText("希里安（推断，82%）");
    expect(screen.getByText("未知角色")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "查看改编说明" }));
    expect(
      screen.getByText("压缩任务说明并补充场景衔接，不新增剧情事实。"),
    ).toBeInTheDocument();
    expect(screen.getByText("衔接")).toBeInTheDocument();
    expect(screen.getByText("压缩")).toBeInTheDocument();
  });

  it("expands appendix provenance with source kind and duplicate/conflict relationships", async () => {
    const user = userEvent.setup();
    render(<App />);

    await user.click(
      await screen.findByRole("button", { name: /证据附录1 项/ }),
    );
    expect(await screen.findByText("来源类型：其他")).toBeInTheDocument();
    expect(
      screen.getByText("重复自 Q817001:summary:01"),
    ).toBeInTheDocument();
    expect(screen.getByText("冲突关系：保留冲突来源")).toBeInTheDocument();
  });
});
