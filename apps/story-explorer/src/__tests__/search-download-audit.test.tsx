import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import {
  installCinematicFixtureFetch,
  installFixtureFetch,
} from "../test-data/fixtureFetch";

describe("static search, downloads, and audit", () => {
  beforeEach(() => {
    window.location.hash = "#/story/4+19";
    vi.restoreAllMocks();
  });

  it("groups search by storyline and scrolls/highlights screenplay results", async () => {
    installFixtureFetch();
    const user = userEvent.setup();
    render(<App />);

    await screen.findByRole("heading", {
      level: 1,
      name: "遗留之风，远去之梦",
    });
    await user.click(screen.getByRole("button", { name: "搜索剧情档案" }));

    const dialog = screen.getByRole("dialog", { name: "搜索剧情档案" });
    await user.type(
      within(dialog).getByRole("searchbox", { name: "搜索文字" }),
      "材料",
    );

    expect(
      within(dialog).getByRole("heading", {
        name: "Storyline 4+19 · 遗留之风，远去之梦",
      }),
    ).toBeInTheDocument();
    expect(
      within(dialog).getByRole("heading", {
        name: "Storyline 10 · 洛恒戴尔",
      }),
    ).toBeInTheDocument();
    await user.click(
      within(dialog).getByRole("button", {
        name: /王室的船 材料不断遗失/,
      }),
    );

    const block = await screen.findByTestId("block-block-port");
    expect(block).toHaveAttribute("data-search-highlight", "true");
    expect(Element.prototype.scrollIntoView).toHaveBeenCalled();
    expect(window.location.hash).toContain("block=block-port");
  });

  it("expands and highlights appendix search results", async () => {
    installFixtureFetch();
    const user = userEvent.setup();
    render(<App />);

    await screen.findByRole("heading", {
      level: 1,
      name: "遗留之风，远去之梦",
    });
    await user.click(screen.getByRole("button", { name: "搜索剧情档案" }));
    const dialog = screen.getByRole("dialog", { name: "搜索剧情档案" });
    await user.type(
      within(dialog).getByRole("searchbox", { name: "搜索文字" }),
      "编年",
    );
    await user.click(
      within(dialog).getByRole("button", {
        name: /证据附录 编年顺序无法由来源唯一确定/,
      }),
    );

    expect(
      await screen.findByTestId("appendix-appendix-817001"),
    ).toHaveAttribute("data-search-highlight", "true");
    expect(
      screen.getByRole("button", { name: /证据附录1 项/ }),
    ).toHaveAttribute("aria-expanded", "true");
    expect(window.location.hash).toContain("appendix=appendix-817001");
  });

  it("exposes audited Markdown and JSON downloads for the active and complete corpus", async () => {
    installFixtureFetch();
    const user = userEvent.setup();
    render(<App />);

    await screen.findByRole("heading", {
      level: 1,
      name: "遗留之风，远去之梦",
    });
    await user.click(screen.getByRole("button", { name: "下载" }));

    expect(
      screen.getByRole("menuitem", { name: "当前故事线 Markdown" }),
    ).toHaveAttribute("href", expect.stringContaining("downloads/4-19.md"));
    expect(
      screen.getByRole("menuitem", { name: "当前故事线 JSON" }),
    ).toHaveAttribute("href", expect.stringContaining("downloads/4-19.json"));
    expect(
      screen.getByRole("menuitem", { name: "全部故事线 Markdown" }),
    ).toHaveAttribute("href", expect.stringContaining("downloads/all.md"));
    expect(
      screen.getByRole("menuitem", { name: "全部故事线 JSON" }),
    ).toHaveAttribute("href", expect.stringContaining("downloads/all.json"));
    expect(
      screen.getByRole("menuitem", { name: "公开审计报告 JSON" }),
    ).toHaveAttribute("href", expect.stringContaining("audit-report.json"));
  });

  it("separates candidate success from release attestation and shows audit drill-down metrics", async () => {
    window.location.hash = "#/audit";
    installFixtureFetch({ attestation: false });
    render(<App />);

    expect(
      await screen.findByRole("heading", { level: 1, name: "覆盖与发布审计" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("内容候选已通过，尚未发布认证"),
    ).toBeInTheDocument();
    expect(screen.getByText("631 / 631")).toBeInTheDocument();
    expect(screen.getByText("22 / 22")).toBeInTheDocument();
    expect(screen.getByText("17,397 / 17,397")).toBeInTheDocument();
    expect(screen.getByText("已知 1")).toBeInTheDocument();
    expect(screen.getByText("推断 1")).toBeInTheDocument();
    expect(screen.getByText("未知 1")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /故事线 4\+19/ }),
    ).toBeInTheDocument();
    expect(screen.getAllByText("0")).toHaveLength(5);
  });

  it("reports publishable only when the matching final attestation is available", async () => {
    window.location.hash = "#/audit";
    installFixtureFetch();
    render(<App />);

    expect(
      await screen.findByText("已通过最终发布认证"),
    ).toBeInTheDocument();
    expect(screen.getByText("候选资料与构建摘要一致")).toBeInTheDocument();
  });

  it("searches v2 main, side, quest, cutscene, and supplement results", async () => {
    window.location.hash = "#/main/1";
    installCinematicFixtureFetch();
    const user = userEvent.setup();
    render(<App />);

    await screen.findByRole("heading", {
      level: 1,
      name: "钥之石板与边境灾祸",
    });
    await user.click(screen.getByRole("button", { name: "搜索剧情档案" }));
    const dialog = screen.getByRole("dialog", { name: "搜索剧情档案" });
    await user.type(
      within(dialog).getByRole("searchbox", { name: "搜索文字" }),
      "守望者",
    );

    expect(within(dialog).getByText("支线电影剧本")).toBeVisible();
    expect(within(dialog).getByText("任务参考")).toBeVisible();
    expect(within(dialog).getByText("补充建议")).toBeVisible();
    await user.click(
      within(dialog).getByRole("button", {
        name: /守望者的请求 支线电影剧本/,
      }),
    );
    expect(window.location.hash).toBe("#/side/S100");
  });

  it("offers v2 active and aggregate main-side downloads", async () => {
    window.location.hash = "#/side/S100";
    installCinematicFixtureFetch();
    const user = userEvent.setup();
    render(<App />);

    await screen.findByRole("heading", {
      level: 1,
      name: "守望者的请求",
    });
    await user.click(screen.getByRole("button", { name: "下载" }));

    expect(
      screen.getByRole("menuitem", { name: "当前支线 Markdown" }),
    ).toHaveAttribute(
      "href",
      expect.stringContaining("side/downloads/S100.md"),
    );
    expect(
      screen.getByRole("menuitem", { name: "全部主线 JSON" }),
    ).toHaveAttribute(
      "href",
      expect.stringContaining("downloads/all-main.json"),
    );
    expect(
      screen.getByRole("menuitem", { name: "全部支线摘要 Markdown" }),
    ).toHaveAttribute(
      "href",
      expect.stringContaining("downloads/all-side-summaries.md"),
    );
    expect(
      screen.getByRole("menuitem", { name: "全部支线剧本 JSON" }),
    ).toHaveAttribute(
      "href",
      expect.stringContaining("downloads/all-side-screenplays.json"),
    );
  });

  it("renders the unified 4006-task v2 audit", async () => {
    window.location.hash = "#/audit";
    installCinematicFixtureFetch();
    render(<App />);

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "完整剧情语料审计",
      }),
    ).toBeVisible();
    expect(screen.getByText("4006 / 4006")).toBeVisible();
    expect(screen.getByText("序幕章节")).toBeVisible();
    expect(screen.getByText("1 / 1")).toBeVisible();
    expect(screen.getByText("主线故事线")).toBeVisible();
    expect(screen.getByText("22 / 22")).toBeVisible();
    expect(screen.getByText("3375 / 3375")).toBeVisible();
    expect(screen.getByText("1905 / 1905")).toBeVisible();
    expect(screen.getByText("confirmed 1")).toBeVisible();
    expect(screen.getByText("high 1")).toBeVisible();
  });
});
