import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import {
  installCinematicFixtureFetch,
  installFixtureFetch,
} from "../test-data/fixtureFetch";

describe("responsive drawers and focus restoration", () => {
  beforeEach(() => {
    window.location.hash = "#/story/4+19";
    Object.defineProperty(window, "innerWidth", {
      configurable: true,
      value: 600,
    });
    vi.restoreAllMocks();
    installFixtureFetch();
  });

  it("opens the mobile storyline drawer and restores focus when it closes", async () => {
    const user = userEvent.setup();
    render(<App />);

    const trigger = await screen.findByRole("button", {
      name: "打开故事线导航",
    });
    await user.click(trigger);
    expect(
      screen.getByRole("dialog", { name: "故事线导航" }),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "关闭故事线导航" }));
    expect(trigger).toHaveFocus();
  });

  it("opens the mobile evidence drawer from the top bar and restores trigger focus", async () => {
    const user = userEvent.setup();
    render(<App />);

    const trigger = await screen.findByRole("button", {
      name: "打开任务证据",
    });
    await user.click(trigger);
    expect(
      screen.getByRole("dialog", { name: "任务证据" }),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "关闭任务证据" }));
    expect(trigger).toHaveFocus();
  });

  it("restores the exact invoking citation and screenplay scroll on drawer close", async () => {
    const user = userEvent.setup();
    render(<App />);

    const screenplay = await screen.findByRole("main", { name: "完整剧本" });
    screenplay.scrollTop = 275;
    const citation = (
      await screen.findAllByRole("link", { name: "任务证据 Q817001" })
    )[0];
    await user.click(citation);

    expect(
      screen.getByRole("dialog", { name: "任务证据" }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "关闭任务证据" }));
    expect(citation).toHaveFocus();
    expect(screenplay.scrollTop).toBe(275);
  });

  it("returns from mobile evidence to the exact invoking citation", async () => {
    const user = userEvent.setup();
    render(<App />);

    const citation = (
      await screen.findAllByRole("link", { name: "任务证据 Q817001" })
    )[0];
    await user.click(citation);
    await user.click(screen.getByRole("button", { name: "返回剧本位置" }));
    expect(citation).toHaveFocus();
  });

  it("restores a v2 main supplement route inside the mobile reference sheet", async () => {
    vi.restoreAllMocks();
    window.location.hash =
      "#/main/1?refType=supplement&refId=S100&item=match-S100-shot-1-001&shot=shot-1-001";
    installCinematicFixtureFetch();

    render(<App />);

    const trigger = await screen.findByRole("button", {
      name: "打开剧情参考",
    });
    await userEvent.setup().click(trigger);
    const dialog = screen.getByRole("dialog", { name: "剧情参考" });
    expect(
      within(dialog).getByRole("tab", { name: "补充建议" }),
    ).toHaveAttribute("aria-selected", "true");
    expect(
      within(dialog).getByText("共享区域与角色，并得到文本支持。"),
    ).toBeVisible();
  });
});
