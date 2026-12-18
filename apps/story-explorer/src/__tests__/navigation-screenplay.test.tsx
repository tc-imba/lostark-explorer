import {
  cleanup,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { ScreenplayView } from "../components/ScreenplayView";
import { StoryNavigation } from "../components/StoryNavigation";
import { installFixtureFetch } from "../test-data/fixtureFetch";
import { installCinematicFixtureFetch } from "../test-data/fixtureFetch";
import type {
  MainManifest,
  SideManifest,
  MainStoryDocument,
  SideStoryDocument,
} from "../types";

function cinematicDocument(): MainStoryDocument {
  return {
    schemaVersion: 2,
    storyline: {
      storylineId: "1",
      chapterType: "main",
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

  it("clears the previous screenplay while a new cinematic route is loading", async () => {
    vi.restoreAllMocks();
    window.location.hash = "#/main/1";
    const fetchSpy = installCinematicFixtureFetch();
    const fixtureImplementation = fetchSpy.getMockImplementation();
    expect(fixtureImplementation).toBeDefined();
    let releaseRoute: (() => void) | undefined;
    const routeGate = new Promise<void>((resolve) => {
      releaseRoute = resolve;
    });
    fetchSpy.mockImplementation(async (input, init) => {
      if (
        String(input).includes(
          "story-data/main/storylines/2.json",
        )
      ) {
        await routeGate;
      }
      return fixtureImplementation!(input, init);
    });
    const user = userEvent.setup();
    render(<App />);

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "钥之石板与边境灾祸",
      }),
    ).toBeVisible();
    const chapterTwo = screen
      .getAllByTestId("main-storyline-link")
      .find((link) => link.querySelector("strong")?.textContent === "2");
    expect(chapterTwo).toBeDefined();
    await user.click(chapterTwo!);

    await waitFor(() => {
      expect(
        screen.queryByRole("heading", {
          level: 1,
          name: "钥之石板与边境灾祸",
        }),
      ).not.toBeInTheDocument();
    });
    expect(
      screen.getByRole("status", { name: "正在读取电影剧本…" }),
    ).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "查看本镜头参考" }),
    ).not.toBeInTheDocument();

    releaseRoute?.();
    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "故事线 2",
      }),
    ).toBeVisible();
  });

  it("shows a route load error without leaving the previous screenplay interactive", async () => {
    vi.restoreAllMocks();
    window.location.hash = "#/main/1";
    const fetchSpy = installCinematicFixtureFetch();
    const fixtureImplementation = fetchSpy.getMockImplementation();
    expect(fixtureImplementation).toBeDefined();
    fetchSpy.mockImplementation(async (input, init) => {
      if (
        String(input).includes(
          "story-data/main/storylines/2.json",
        )
      ) {
        return new Response("Temporary failure", { status: 503 });
      }
      return fixtureImplementation!(input, init);
    });
    const user = userEvent.setup();
    render(<App />);

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "钥之石板与边境灾祸",
      }),
    ).toBeVisible();
    const chapterTwo = screen
      .getAllByTestId("main-storyline-link")
      .find((link) => link.querySelector("strong")?.textContent === "2");
    expect(chapterTwo).toBeDefined();
    await user.click(chapterTwo!);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "无法读取静态剧情资料：main/storylines/2.json",
    );
    expect(
      screen.queryByRole("heading", {
        level: 1,
        name: "钥之石板与边境灾祸",
      }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "查看本镜头参考" }),
    ).not.toBeInTheDocument();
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

  it("sorts main navigation naturally and filters scalable side discovery", async () => {
    const user = userEvent.setup();
    const mainManifest: MainManifest = {
      schemaVersion: 2,
      sourceDigest: "sha256:fixture",
      totals: {
        prologueChapters: "0 / 0",
        mainQuests: "3 / 3",
        mainStorylines: "3 / 3",
      },
      artifacts: {},
      storylines: ["10", "1", "2"].map((storylineId) => ({
        storylineId,
        chapterType: "main",
        groupIds: [Number(storylineId)],
        slug: storylineId,
        displayTitle: `故事线 ${storylineId}`,
        questCount: 1,
        questIds: [Number(storylineId)],
        cutsceneCount: 0,
        storyPath: `main/storylines/${storylineId}.json`,
        jsonPath: `main/downloads/${storylineId}.json`,
        markdownPath: `main/downloads/${storylineId}.md`,
      })),
    };
    const sideManifest: SideManifest = {
      schemaVersion: 2,
      sourceDigest: "sha256:fixture",
      totals: {
        classifiedNonMainQuests: 2,
        narrativeQuestSummaries: 2,
        sideStories: 2,
        matches: 1,
      },
      artifacts: {},
      mainDocumentDigests: {},
      stories: [
        {
          sideStoryId: "S100",
          titleZh: "名叫艾伦的圣疗师",
          shortSummaryZh: "角色背景。",
          questCount: 1,
          questIds: [100],
          cutsceneCount: 0,
          availability: {
            classKeys: [],
            repeatable: false,
            historicalEvent: false,
            warnings: [],
          },
          categories: ["narrative-character"],
          regions: ["阿尔忒弥斯"],
          matchedMainStorylineIds: ["1"],
          storyPath: "side/stories/S100.json",
          jsonPath: "side/downloads/S100.json",
          markdownPath: "side/downloads/S100.md",
        },
        {
          sideStoryId: "S200",
          titleZh: "港口的传闻",
          shortSummaryZh: "世界背景。",
          questCount: 1,
          questIds: [200],
          cutsceneCount: 0,
          availability: {
            classKeys: [],
            repeatable: false,
            historicalEvent: false,
            warnings: [],
          },
          categories: ["narrative-world"],
          regions: ["卢特兰"],
          matchedMainStorylineIds: ["2"],
          storyPath: "side/stories/S200.json",
          jsonPath: "side/downloads/S200.json",
          markdownPath: "side/downloads/S200.md",
        },
      ],
    };

    render(
      <StoryNavigation
        mainManifest={mainManifest}
        sideManifest={sideManifest}
        route={{ kind: "main", storylineId: "1" }}
      />,
    );

    const links = screen.getAllByTestId("main-storyline-link");
    expect(links.map((link) => link.textContent?.trim()[0])).toEqual([
      "1",
      "2",
      "1",
    ]);
    expect(links[0]).toHaveTextContent(/^1/);
    expect(links[2]).toHaveTextContent(/^10/);

    await user.click(screen.getByRole("tab", { name: "支线" }));
    await user.type(
      screen.getByRole("searchbox", { name: "筛选支线" }),
      "艾伦",
    );
    expect(screen.getByText("名叫艾伦的圣疗师")).toBeVisible();
    expect(screen.queryByText("港口的传闻")).not.toBeInTheDocument();
    expect(screen.getByLabelText("支线类别")).toBeInTheDocument();
    expect(screen.getByLabelText("支线区域")).toBeInTheDocument();
    expect(screen.getByLabelText("关联主线")).toBeInTheDocument();
  });

  it("renders 23 naturally ordered main chapter links headed as chapters", () => {
    const storylineIds = [
      "10",
      "4+19",
      "0",
      "2",
      "1",
      "3",
      "4",
      "5",
      "6",
      "7",
      "8",
      "9",
      "11",
      "12",
      "13",
      "14",
      "15",
      "16",
      "17",
      "18",
      "19",
      "19+20",
      "20",
    ];
    const mainManifest: MainManifest = {
      schemaVersion: 2,
      sourceDigest: "sha256:chapters",
      totals: {
        prologueChapters: "1 / 1",
        mainQuests: "631 / 631",
        mainStorylines: "22 / 22",
      },
      artifacts: {},
      storylines: storylineIds.map((storylineId) => ({
        storylineId,
        chapterType: storylineId === "0" ? "prologue" : "main",
        groupIds:
          storylineId === "0"
            ? []
            : storylineId.split("+").map(Number),
        slug: storylineId.replaceAll("+", "-"),
        displayTitle:
          storylineId === "0"
            ? "序幕：遗忘之地"
            : `故事线 ${storylineId}`,
        questCount: storylineId === "0" ? 1 : 0,
        questIds: storylineId === "0" ? [101901] : [],
        cutsceneCount: 0,
        storyPath: `main/storylines/${storylineId}.json`,
        jsonPath: `main/downloads/${storylineId}.json`,
        markdownPath: `main/downloads/${storylineId}.md`,
      })),
    };
    const sideManifest: SideManifest = {
      schemaVersion: 2,
      sourceDigest: "sha256:chapters",
      totals: {
        classifiedNonMainQuests: 0,
        narrativeQuestSummaries: 0,
        sideStories: 0,
        matches: 0,
      },
      artifacts: {},
      mainDocumentDigests: {},
      stories: [],
    };

    render(
      <StoryNavigation
        mainManifest={mainManifest}
        sideManifest={sideManifest}
        route={{ kind: "main", storylineId: "0" }}
      />,
    );

    expect(screen.getByText("23 CHAPTERS")).toBeVisible();
    const links = screen.getAllByTestId("main-storyline-link");
    expect(links).toHaveLength(23);
    const orderedIds = links.map(
      (link) => link.querySelector("strong")?.textContent,
    );
    expect(orderedIds.slice(0, 2)).toEqual(["0", "1"]);
    expect(orderedIds.indexOf("4")).toBeLessThan(
      orderedIds.indexOf("4+19"),
    );
    expect(orderedIds.indexOf("4+19")).toBeLessThan(
      orderedIds.indexOf("5"),
    );
    expect(orderedIds.indexOf("19")).toBeLessThan(
      orderedIds.indexOf("19+20"),
    );
    expect(orderedIds.indexOf("19+20")).toBeLessThan(
      orderedIds.indexOf("20"),
    );
    expect(orderedIds.indexOf("1")).toBeLessThan(
      orderedIds.indexOf("10"),
    );
  });

  it("normalizes empty and invalid main routes to active chapter 0 without match fetches", async () => {
    const assertChapterZero = async (
      fetchSpy: ReturnType<typeof installCinematicFixtureFetch>,
    ) => {
      expect(
        await screen.findByRole("heading", {
          level: 1,
          name: "序幕：遗忘之地",
        }),
      ).toBeVisible();
      expect(window.location.hash).toBe("#/story/0");
      const chapterZeroLink = screen
        .getAllByTestId("main-storyline-link")
        .find((link) => link.querySelector("strong")?.textContent === "0");
      expect(chapterZeroLink).toBeDefined();
      expect(chapterZeroLink).toHaveAttribute("aria-current", "page");
      expect(chapterZeroLink).toHaveClass("active");
      const fetchPaths = fetchSpy.mock.calls.map(([input]) => String(input));
      expect(
        fetchPaths.some(
          (path) =>
            path.includes("matches/by-main/.json") ||
            path.includes("matches/by-main/0.json"),
        ),
      ).toBe(false);
      await userEvent.click(
        screen.getByRole("button", { name: "查看本镜头参考" }),
      );
      expect(
        screen.getByRole("link", { name: "过场证据 C1" }),
      ).toHaveAttribute("href", expect.stringContaining("/0?"));
    };

    vi.restoreAllMocks();
    window.location.hash = "#/story/0";
    const directFetch = installCinematicFixtureFetch();
    render(<App />);
    await assertChapterZero(directFetch);
    expect(screen.getByText(/PROLOGUE 0/)).toBeVisible();

    cleanup();
    vi.restoreAllMocks();
    window.location.hash = "";
    const emptyFetch = installCinematicFixtureFetch();
    render(<App />);
    await assertChapterZero(emptyFetch);

    cleanup();
    vi.restoreAllMocks();
    window.location.hash = "#/main/not-a-chapter";
    const invalidFetch = installCinematicFixtureFetch();
    render(<App />);
    await assertChapterZero(invalidFetch);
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
