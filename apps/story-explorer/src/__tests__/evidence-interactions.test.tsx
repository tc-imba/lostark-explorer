import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { CitationChip } from "../components/CitationChip";
import { ReferenceWorkspace } from "../components/ReferenceWorkspace";
import {
  installCinematicFixtureFetch,
  installFixtureFetch,
} from "../test-data/fixtureFetch";
import type {
  CutsceneSource,
  SideMainMatch,
  SourceQuest,
} from "../types";

const validVideoManifest = {
  schemaVersion: 1,
  catalogPath: "video-catalog.json",
  byShotPathTemplate: "alignments/by-shot/{shotId}.json",
};

const validVideoCatalog = {
  schemaVersion: 1,
  videos: [
    {
      videoId: "video-a",
      displayName: "边境灾祸录像",
      relativePath: "主线录像/边境灾祸.mp4",
      durationMs: 10_000,
    },
  ],
};

const validShotVideoReferences = {
  schemaVersion: 1,
  shotId: "shot-1-001",
  videoStatus: "available",
  reviewStatus: "reviewed",
  videoReferences: [
    {
      videoId: "video-a",
      segmentId: "seg-video-a-0001",
      startMs: 1_000,
      endMs: 5_000,
      confidence: 0.95,
      status: "high-confidence",
      usage: "usable",
      reviewStatus: "reviewed",
      referenceFramePaths: [
        "frames/video-a/seg-video-a-0001/first.jpg",
      ],
    },
  ],
};

describe("citation and evidence interaction", () => {
  beforeEach(() => {
    window.location.hash = "#/story/4+19";
    vi.restoreAllMocks();
    installFixtureFetch();
  });

  it("shows the same compact evidence preview on pointer hover and keyboard focus", async () => {
    const user = userEvent.setup();
    render(<App />);

    const citation = (
      await screen.findAllByRole("link", { name: "任务证据 Q817001" })
    )[0];
    await user.hover(citation);

    let preview = await screen.findByRole("tooltip");
    expect(within(preview).getByText("遗留之风，远去之梦")).toBeInTheDocument();
    expect(
      within(preview).getByText("艾伦的遭遇已经传到希里安耳中。"),
    ).toBeInTheDocument();

    await user.unhover(citation);
    citation.focus();
    preview = await screen.findByRole("tooltip");
    expect(within(preview).getByText("摘要")).toBeInTheDocument();
  });

  it("opens every exact evidence row for a block and returns to the exact citation", async () => {
    const user = userEvent.setup();
    render(<App />);

    const citation = (
      await screen.findAllByRole("link", { name: "任务证据 Q817001" })
    )[0];
    await user.click(citation);

    const evidencePanel = screen.getByRole("complementary", {
      name: "任务证据",
    });
    const firstRow = await within(evidencePanel).findByTestId(
      "evidence-Q817001:summary:01",
    );
    const secondRow = within(evidencePanel).getByTestId(
      "evidence-Q817001:summary:02",
    );
    expect(firstRow).toHaveAttribute("data-selected", "true");
    expect(secondRow).toHaveAttribute("data-selected", "true");
    expect(window.location.hash).toContain("quest=Q817001");
    expect(window.location.hash).toContain(
      "evidence=Q817001%3Asummary%3A01",
    );
    expect(window.location.hash).toContain(
      "evidence=Q817001%3Asummary%3A02",
    );
    expect(window.location.hash).toContain("block=block-action");
    expect(window.location.hash).toContain(
      "return=citation-block-action-817001",
    );

    await user.click(
      within(evidencePanel).getByRole("button", { name: "返回剧本位置" }),
    );
    expect(citation).toHaveFocus();
  });

  it("restores a direct evidence URL with all rows and its return anchor", async () => {
    window.location.hash =
      "#/story/4+19?quest=Q817001&evidence=Q817001%3Asummary%3A01&evidence=Q817001%3Asummary%3A02&block=block-action&return=citation-block-action-817001";

    render(<App />);

    expect(
      await screen.findByTestId("evidence-Q817001:summary:01"),
    ).toHaveAttribute("data-selected", "true");
    expect(
      screen.getByTestId("evidence-Q817001:summary:02"),
    ).toHaveAttribute("data-selected", "true");
    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "返回剧本位置" }));
    expect(
      screen.getByTestId("citation-block-action-817001"),
    ).toHaveFocus();
  });

  it("synchronizes the left navigation to the active quest, scene, and evidence", async () => {
    const user = userEvent.setup();
    render(<App />);

    const citation = (
      await screen.findAllByRole("link", { name: "任务证据 Q817001" })
    )[0];
    await user.click(citation);

    const navigation = screen.getByRole("navigation", {
      name: "故事线导航",
    });
    expect(
      within(navigation).getByRole("button", { name: "Q817001" }),
    ).toHaveAttribute("aria-current", "location");
    expect(within(navigation).getByText("场景 01")).toBeInTheDocument();
    expect(
      within(navigation).getByText("Q817001:summary:01"),
    ).toBeInTheDocument();
    expect(
      within(navigation).getByText("Q817001:summary:02"),
    ).toBeInTheDocument();
  });

  it("opens inferred-character rationale and attribution evidence", async () => {
    const user = userEvent.setup();
    render(<App />);

    await user.click(
      await screen.findByRole("button", {
        name: "查看角色归属 希里安（推断，82%）",
      }),
    );
    const dialog = screen.getByRole("dialog", { name: "角色归属说明" });
    expect(
      within(dialog).getByText("相邻文本与对话轮次共同支持该归属。"),
    ).toBeInTheDocument();
    expect(
      within(dialog).getByText("Q817001:dialogue:01"),
    ).toBeInTheDocument();
  });

  it("uses a copyable native anchor without changing the URL during preview", async () => {
    const user = userEvent.setup();
    window.location.hash = "#/main/1";
    render(
      <CitationChip
        href="#/main/1?refType=cutscene&refId=C1000104&item=C1000104%3Adialogue%3A0001&shot=shot-1-007"
        label="[过场 C1000104]"
        ariaLabel="过场证据 C1000104"
        preview={{
          title: "过场 C1000104",
          kind: "过场对白",
          text: "必须继续前进。",
        }}
      />,
    );

    const link = screen.getByRole("link", {
      name: "过场证据 C1000104",
    });
    expect(link).toHaveAttribute(
      "href",
      expect.stringContaining("refType=cutscene"),
    );
    const before = window.location.hash;
    await user.hover(link);
    expect(await screen.findByRole("tooltip")).toHaveTextContent(
      "必须继续前进。",
    );
    expect(window.location.hash).toBe(before);
  });

  it("opens the exact cutscene item in the cutscene reference tab", () => {
    const cutscene: CutsceneSource = {
      cutsceneId: "C1000104",
      status: "confirmed",
      questIds: [1],
      characterIds: ["CHR1"],
      entries: [
        {
          evidenceId: "C1000104:dialogue:0003",
          sequence: 3,
          textZh: "必须继续前进。",
          characterId: "CHR1",
        },
      ],
    };

    render(
      <ReferenceWorkspace
        activeReference={{
          type: "cutscene",
          refId: "C1000104",
          itemId: "C1000104:dialogue:0003",
        }}
        questIndex={{}}
        cutsceneIndex={{ C1000104: cutscene }}
        supplements={[]}
        returnHref="#/main/1?shot=shot-1-007"
      />,
    );

    expect(screen.getByRole("tab", { name: "过场参考" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(
      screen.getByTestId("reference-C1000104:dialogue:0003"),
    ).toBeVisible();
    expect(screen.getByRole("link", { name: "返回当前镜头" })).toHaveAttribute(
      "href",
      "#/main/1?shot=shot-1-007",
    );
  });

  it("shows quest indexes and supplement explanations with side links", async () => {
    const user = userEvent.setup();
    const quest: SourceQuest = {
      questId: 100,
      title: "守望者的请求",
      inferredMainStory: true,
      fullArcCombination: [],
      referencedQuestIds: [],
      evidence: [
        {
          evidenceId: "Q100:summary:0001",
          questId: 100,
          localizationKey: "que.100.summary",
          kind: "summary",
          rawChinese: "守望者讲述红光。",
          normalizedChinese: "守望者讲述边境升起红光。",
          explicitlyReferenced: true,
          sourceOrder: 0,
        },
      ],
    };
    const supplement: SideMainMatch = {
      sideStoryId: "S100",
      level: "high",
      target: {
        storylineId: "1",
        sceneId: "scene-1-001",
        shotId: "shot-1-007",
      },
      placement: "during",
      supplementType: "worldbuilding",
      explanationZh: "共享区域与角色，并得到文本支持。",
      evidenceSignals: [
        { kind: "shared-zone" },
        { kind: "shared-character" },
      ],
      availabilityWarnings: [],
      defaultRecommendation: true,
    };

    render(
      <ReferenceWorkspace
        questIndex={{ Q100: quest }}
        cutsceneIndex={{}}
        supplements={[supplement]}
      />,
    );

    expect(screen.getByText("守望者的请求")).toBeVisible();
    await user.click(screen.getByRole("tab", { name: "补充建议" }));
    expect(
      screen.getByText("共享区域与角色，并得到文本支持。"),
    ).toBeVisible();
    expect(
      screen.getByRole("link", { name: "打开支线电影剧本 S100" }),
    ).toHaveAttribute("href", "#/side/S100");
  });
});

describe("cinematic reference disclosure", () => {
  beforeEach(() => {
    window.location.hash = "#/main/1";
    Object.defineProperty(window, "innerWidth", {
      configurable: true,
      value: 1440,
    });
    vi.restoreAllMocks();
    installCinematicFixtureFetch();
  });

  it("keeps desktop references and shot citations collapsed by default", async () => {
    render(<App />);

    await screen.findByRole("heading", {
      name: "钥之石板与边境灾祸",
    });
    expect(
      screen.getByRole("complementary", {
        name: "剧情参考",
        hidden: true,
      }),
    ).not.toBeVisible();
    const disclosure = screen.getByRole("button", {
      name: "查看本镜头参考",
    });
    expect(disclosure).toHaveAttribute("aria-expanded", "false");
    expect(
      screen.queryByRole("link", { name: "过场证据 C1" }),
    ).not.toBeInTheDocument();
  });

  it("opens the exact cutscene reference and preserves its invoking shot", async () => {
    const user = userEvent.setup();
    render(<App />);

    const disclosure = await screen.findByRole("button", {
      name: "查看本镜头参考",
    });
    await user.click(disclosure);
    const citation = screen.getByRole("link", {
      name: "过场证据 C1",
    });
    await user.click(citation);

    expect(
      await screen.findByRole("complementary", { name: "剧情参考" }),
    ).toBeVisible();
    expect(window.location.hash).toContain("refType=cutscene");
    expect(window.location.hash).toContain(
      "item=C1%3Adialogue%3A0001",
    );
    expect(window.location.hash).toContain("shot=shot-1-001");
    expect(
      await screen.findByTestId("reference-C1:dialogue:0001"),
    ).toBeVisible();
  });

  it("opens a direct reference URL on desktop without expanding inline citations", async () => {
    window.location.hash =
      "#/main/1?refType=cutscene&refId=C1&item=C1%3Adialogue%3A0001&shot=shot-1-001";

    render(<App />);

    expect(
      await screen.findByRole("complementary", { name: "剧情参考" }),
    ).toBeVisible();
    expect(
      await screen.findByTestId("reference-C1:dialogue:0001"),
    ).toBeVisible();
    expect(
      screen.getByRole("button", { name: "查看本镜头参考" }),
    ).toHaveAttribute("aria-expanded", "false");
  });

  it("lazy-loads collapsed video timecodes and reference frames per shot", async () => {
    const user = userEvent.setup();
    const fetchSpy = vi.mocked(globalThis.fetch);
    render(<App />);

    await screen.findByRole("heading", {
      name: "钥之石板与边境灾祸",
    });
    const disclosure = screen.getByRole("button", {
      name: "查看本镜头视频参考",
    });
    expect(disclosure).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("00:01.000–00:05.000")).not.toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalledWith(
      expect.stringContaining("story-data/video/manifest.json"),
      expect.anything(),
    );
    expect(fetchSpy).not.toHaveBeenCalledWith(
      expect.stringContaining("story-data/video/video-catalog.json"),
      expect.anything(),
    );
    expect(fetchSpy).not.toHaveBeenCalledWith(
      expect.stringContaining(
        "story-data/video/alignments/by-shot/shot-1-001.json",
      ),
      expect.anything(),
    );

    await user.click(disclosure);

    expect(disclosure).toHaveAttribute("aria-expanded", "true");
    expect(await screen.findByText("00:01.000–00:05.000")).toBeVisible();
    expect(screen.getByText("高置信度 · 95% · 已复核")).toBeVisible();
    expect(
      screen.getByRole("heading", { name: "边境灾祸录像" }),
    ).toBeVisible();
    expect(screen.getByText("主线录像/边境灾祸.mp4")).toBeVisible();
    expect(
      screen.getByText(
        "在源文件 主线录像/边境灾祸.mp4 中跳转至 00:01.000",
      ),
    ).toBeVisible();
    const frame = screen.getByAltText(
      "录像参考帧 1：边境灾祸录像 00:01.000–00:05.000",
    );
    expect(frame).toHaveAttribute(
      "src",
      expect.stringContaining(
        "story-data/video/frames/video-a/seg-video-a-0001/first.jpg",
      ),
    );
    expect(frame).toHaveAttribute("loading", "lazy");
    expect(frame).toHaveAttribute("decoding", "async");
    expect(frame).toHaveAttribute("width", "320");
    expect(frame).toHaveAttribute("height", "180");
    expect(fetchSpy).toHaveBeenCalledWith(
      expect.stringContaining("story-data/video/manifest.json"),
      expect.anything(),
    );
    expect(fetchSpy).toHaveBeenCalledWith(
      expect.stringContaining("story-data/video/video-catalog.json"),
      expect.anything(),
    );
    expect(fetchSpy).toHaveBeenCalledWith(
      expect.stringContaining(
        "story-data/video/alignments/by-shot/shot-1-001.json",
      ),
      expect.anything(),
    );
    expect(screen.queryByRole("video")).not.toBeInTheDocument();

    await user.click(disclosure);
    await user.click(disclosure);
    expect(
      fetchSpy.mock.calls.filter(([input]) =>
        String(input).includes("story-data/video/video-catalog.json"),
      ),
    ).toHaveLength(1);
    expect(
      fetchSpy.mock.calls.filter(([input]) =>
        String(input).includes(
          "story-data/video/alignments/by-shot/shot-1-001.json",
        ),
      ),
    ).toHaveLength(1);
  });

  it("announces delayed video-reference loading through a live status", async () => {
    const user = userEvent.setup();
    const fetchSpy = vi.mocked(globalThis.fetch);
    const fixtureImplementation = fetchSpy.getMockImplementation();
    expect(fixtureImplementation).toBeDefined();
    let releaseShot: (() => void) | undefined;
    const shotGate = new Promise<void>((resolve) => {
      releaseShot = resolve;
    });
    fetchSpy.mockImplementation(async (input, init) => {
      if (
        String(input).includes(
          "story-data/video/alignments/by-shot/shot-1-001.json",
        )
      ) {
        await shotGate;
      }
      return fixtureImplementation!(input, init);
    });
    render(<App />);

    await user.click(
      await screen.findByRole("button", {
        name: "查看本镜头视频参考",
      }),
    );

    const status = screen.getByRole("status");
    expect(status).toHaveAttribute("aria-live", "polite");
    expect(status).toHaveTextContent("正在读取录像参考…");

    releaseShot?.();
    expect(
      await screen.findByRole("heading", { name: "边境灾祸录像" }),
    ).toBeVisible();
  });

  it.each([
    ["manifest", "story-data/video/manifest.json"],
    ["catalog", "story-data/video/video-catalog.json"],
    [
      "shot shard",
      "story-data/video/alignments/by-shot/shot-1-001.json",
    ],
  ])(
    "evicts a rejected %s request and retries successfully",
    async (_label, failedPath) => {
      const user = userEvent.setup();
      const fetchSpy = vi.mocked(globalThis.fetch);
      const fixtureImplementation = fetchSpy.getMockImplementation();
      expect(fixtureImplementation).toBeDefined();
      let failed = false;
      fetchSpy.mockImplementation(async (input, init) => {
        if (!failed && String(input).includes(failedPath)) {
          failed = true;
          return new Response("Temporary failure", { status: 503 });
        }
        return fixtureImplementation!(input, init);
      });
      render(<App />);

      const disclosure = await screen.findByRole("button", {
        name: "查看本镜头视频参考",
      });
      await user.click(disclosure);

      const error = await screen.findByRole("alert");
      expect(error).toHaveTextContent("录像参考加载失败");
      expect(error).toHaveAttribute("aria-live", "assertive");
      await user.click(
        screen.getByRole("button", { name: "重试读取录像参考" }),
      );

      expect(
        await screen.findByRole("heading", { name: "边境灾祸录像" }),
      ).toBeVisible();
      expect(
        fetchSpy.mock.calls.filter(([input]) =>
          String(input).includes(failedPath),
        ),
      ).toHaveLength(2);
    },
  );

  it("renders a valid empty shot shard without a load error", async () => {
    const user = userEvent.setup();
    const fetchSpy = vi.mocked(globalThis.fetch);
    const fixtureImplementation = fetchSpy.getMockImplementation();
    expect(fixtureImplementation).toBeDefined();
    fetchSpy.mockImplementation(async (input, init) => {
      if (
        String(input).includes(
          "story-data/video/alignments/by-shot/shot-1-001.json",
        )
      ) {
        return new Response(
          JSON.stringify({
            schemaVersion: 1,
            shotId: "shot-1-001",
            videoStatus: "missing",
            reviewStatus: "unreviewed",
            videoReferences: [],
          }),
          {
            status: 200,
            headers: { "Content-Type": "application/json" },
          },
        );
      }
      return fixtureImplementation!(input, init);
    });
    render(<App />);

    await user.click(
      await screen.findByRole("button", {
        name: "查看本镜头视频参考",
      }),
    );

    expect(
      await screen.findByText("本镜头暂无录像参考。"),
    ).toBeVisible();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "重试读取录像参考" }),
    ).not.toBeInTheDocument();
  });

  it("accepts generated Unicode and space-containing video paths", async () => {
    const user = userEvent.setup();
    const fetchSpy = vi.mocked(globalThis.fetch);
    const fixtureImplementation = fetchSpy.getMockImplementation();
    expect(fixtureImplementation).toBeDefined();
    fetchSpy.mockImplementation(async (input, init) => {
      const path = String(input);
      if (path.includes("story-data/video/video-catalog.json")) {
        return new Response(
          JSON.stringify({
            ...validVideoCatalog,
            videos: [
              {
                ...validVideoCatalog.videos[0],
                relativePath: "主线 录像/边境 灾祸.mp4",
              },
            ],
          }),
          {
            status: 200,
            headers: { "Content-Type": "application/json" },
          },
        );
      }
      if (
        path.includes(
          "story-data/video/alignments/by-shot/shot-1-001.json",
        )
      ) {
        return new Response(
          JSON.stringify({
            ...validShotVideoReferences,
            videoReferences: [
              {
                ...validShotVideoReferences.videoReferences[0],
                referenceFramePaths: [
                  "frames/录像 A/关键 帧.jpeg",
                ],
              },
            ],
          }),
          {
            status: 200,
            headers: { "Content-Type": "application/json" },
          },
        );
      }
      return fixtureImplementation!(input, init);
    });
    render(<App />);

    await user.click(
      await screen.findByRole("button", {
        name: "查看本镜头视频参考",
      }),
    );

    expect(screen.getByText("主线 录像/边境 灾祸.mp4")).toBeVisible();
    expect(
      await screen.findByAltText(
        "录像参考帧 1：边境灾祸录像 00:01.000–00:05.000",
      ),
    ).toHaveAttribute(
      "src",
      expect.stringContaining(
        "story-data/video/frames/录像 A/关键 帧.jpeg",
      ),
    );
  });

  it.each([
    [
      "unsafe catalog path",
      "story-data/video/manifest.json",
      { ...validVideoManifest, catalogPath: "../private.json" },
      "../private.json",
    ],
    [
      "multiple shot placeholders",
      "story-data/video/manifest.json",
      {
        ...validVideoManifest,
        byShotPathTemplate:
          "alignments/{shotId}/duplicate-{shotId}.json",
      },
      "{shotId}",
    ],
    [
      "unsafe catalog source path",
      "story-data/video/video-catalog.json",
      {
        ...validVideoCatalog,
        videos: [
          {
            ...validVideoCatalog.videos[0],
            relativePath: "../private.mp4",
          },
        ],
      },
      "../private.mp4",
    ],
    [
      "non-array catalog videos",
      "story-data/video/video-catalog.json",
      { ...validVideoCatalog, videos: {} },
      null,
    ],
    [
      "out-of-range confidence",
      "story-data/video/alignments/by-shot/shot-1-001.json",
      {
        ...validShotVideoReferences,
        videoReferences: [
          {
            ...validShotVideoReferences.videoReferences[0],
            confidence: 1.1,
          },
        ],
      },
      null,
    ],
    [
      "unsafe frame path",
      "story-data/video/alignments/by-shot/shot-1-001.json",
      {
        ...validShotVideoReferences,
        videoReferences: [
          {
            ...validShotVideoReferences.videoReferences[0],
            referenceFramePaths: ["../secret.jpg"],
          },
        ],
      },
      "../secret.jpg",
    ],
    [
      "Windows-invalid colon in frame path",
      "story-data/video/alignments/by-shot/shot-1-001.json",
      {
        ...validShotVideoReferences,
        videoReferences: [
          {
            ...validShotVideoReferences.videoReferences[0],
            referenceFramePaths: ["frames/video-a/clip:stream.jpg"],
          },
        ],
      },
      "frames/video-a/clip:stream.jpg",
    ],
    [
      "percent-encoded NUL in frame path",
      "story-data/video/alignments/by-shot/shot-1-001.json",
      {
        ...validShotVideoReferences,
        videoReferences: [
          {
            ...validShotVideoReferences.videoReferences[0],
            referenceFramePaths: ["frames/video-a/%00frame.jpg"],
          },
        ],
      },
      "frames/video-a/%00frame.jpg",
    ],
    [
      "double-encoded traversal in frame path",
      "story-data/video/alignments/by-shot/shot-1-001.json",
      {
        ...validShotVideoReferences,
        videoReferences: [
          {
            ...validShotVideoReferences.videoReferences[0],
            referenceFramePaths: [
              "frames/%252e%252e/secret.jpg",
            ],
          },
        ],
      },
      "frames/%252e%252e/secret.jpg",
    ],
    [
      "triple-encoded traversal in frame path",
      "story-data/video/alignments/by-shot/shot-1-001.json",
      {
        ...validShotVideoReferences,
        videoReferences: [
          {
            ...validShotVideoReferences.videoReferences[0],
            referenceFramePaths: [
              "frames/%25252e%25252e/secret.jpg",
            ],
          },
        ],
      },
      "frames/%25252e%25252e/secret.jpg",
    ],
    [
      "quadruple-encoded traversal in frame path",
      "story-data/video/alignments/by-shot/shot-1-001.json",
      {
        ...validShotVideoReferences,
        videoReferences: [
          {
            ...validShotVideoReferences.videoReferences[0],
            referenceFramePaths: [
              "frames/%2525252e%2525252e/secret.jpg",
            ],
          },
        ],
      },
      "frames/%2525252e%2525252e/secret.jpg",
    ],
    [
      "percent-encoded traversal in frame path",
      "story-data/video/alignments/by-shot/shot-1-001.json",
      {
        ...validShotVideoReferences,
        videoReferences: [
          {
            ...validShotVideoReferences.videoReferences[0],
            referenceFramePaths: ["frames/%2e%2e/secret.jpg"],
          },
        ],
      },
      "frames/%2e%2e/secret.jpg",
    ],
    [
      "percent-encoded slash in frame path",
      "story-data/video/alignments/by-shot/shot-1-001.json",
      {
        ...validShotVideoReferences,
        videoReferences: [
          {
            ...validShotVideoReferences.videoReferences[0],
            referenceFramePaths: [
              "frames/video-a%2Fsecret/frame.jpg",
            ],
          },
        ],
      },
      "frames/video-a%2Fsecret/frame.jpg",
    ],
    [
      "percent-encoded backslash in frame path",
      "story-data/video/alignments/by-shot/shot-1-001.json",
      {
        ...validShotVideoReferences,
        videoReferences: [
          {
            ...validShotVideoReferences.videoReferences[0],
            referenceFramePaths: [
              "frames/video-a%5Csecret/frame.jpg",
            ],
          },
        ],
      },
      "frames/video-a%5Csecret/frame.jpg",
    ],
    [
      "malformed percent encoding in frame path",
      "story-data/video/alignments/by-shot/shot-1-001.json",
      {
        ...validShotVideoReferences,
        videoReferences: [
          {
            ...validShotVideoReferences.videoReferences[0],
            referenceFramePaths: ["frames/video-a/%ZZframe.jpg"],
          },
        ],
      },
      "frames/video-a/%ZZframe.jpg",
    ],
    [
      "non-array video references",
      "story-data/video/alignments/by-shot/shot-1-001.json",
      { ...validShotVideoReferences, videoReferences: {} },
      null,
    ],
  ])(
    "rejects malformed video data for %s without escaping the story-data root",
    async (_label, targetPath, malformedPayload, forbiddenPath) => {
      const user = userEvent.setup();
      const fetchSpy = vi.mocked(globalThis.fetch);
      const fixtureImplementation = fetchSpy.getMockImplementation();
      expect(fixtureImplementation).toBeDefined();
      let servedMalformed = false;
      fetchSpy.mockImplementation(async (input, init) => {
        if (!servedMalformed && String(input).includes(targetPath)) {
          servedMalformed = true;
          return new Response(JSON.stringify(malformedPayload), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        return fixtureImplementation!(input, init);
      });
      render(<App />);

      await user.click(
        await screen.findByRole("button", {
          name: "查看本镜头视频参考",
        }),
      );

      expect(await screen.findByRole("alert")).toHaveTextContent(
        "录像参考加载失败",
      );
      expect(screen.queryByRole("img")).not.toBeInTheDocument();
      if (forbiddenPath) {
        expect(
          fetchSpy.mock.calls.some(([input]) =>
            String(input).includes(forbiddenPath),
          ),
        ).toBe(false);
      }

      await user.click(
        screen.getByRole("button", { name: "重试读取录像参考" }),
      );
      expect(
        await screen.findByRole("heading", { name: "边境灾祸录像" }),
      ).toBeVisible();
    },
  );

  it("omits video controls when the root manifest has no video entry", async () => {
    vi.restoreAllMocks();
    installCinematicFixtureFetch({ video: false });
    render(<App />);

    await screen.findByRole("heading", {
      name: "钥之石板与边境灾祸",
    });
    expect(
      screen.queryByRole("button", {
        name: "查看本镜头视频参考",
      }),
    ).not.toBeInTheDocument();
  });
});
