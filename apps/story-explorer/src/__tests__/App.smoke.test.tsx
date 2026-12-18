import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import {
  installCinematicFixtureFetch,
  installFixtureFetch,
} from "../test-data/fixtureFetch";

describe("Story Explorer shell", () => {
  beforeEach(() => {
    window.location.hash = "#/story/4+19";
    vi.restoreAllMocks();
    installFixtureFetch();
  });

  it("loads the manifest and renders navigation, screenplay, and evidence regions", async () => {
    render(<App />);

    expect(
      await screen.findByRole("navigation", { name: "故事线导航" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("main", { name: "完整剧本" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("complementary", { name: "任务证据" }),
    ).toBeInTheDocument();
    expect(screen.getByText("22 STORYLINES")).toBeInTheDocument();
    expect(
      screen.getByRole("heading", {
        level: 1,
        name: "遗留之风，远去之梦",
      }),
    ).toBeInTheDocument();
  });

  it("restores a schema-v2 side route, exact shot, and quest reference from the URL", async () => {
    vi.restoreAllMocks();
    window.location.hash =
      "#/side/S100?refType=quest&refId=Q100&item=Q100%3Asummary%3A0001&shot=shot-S100-001";
    installCinematicFixtureFetch();

    render(<App />);

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "守望者的请求",
      }),
    ).toBeVisible();
    expect(screen.getByTestId("shot-shot-S100-001")).toHaveAttribute(
      "data-search-highlight",
      "true",
    );
    expect(screen.getByRole("tab", { name: "任务参考" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(
      screen.getByTestId("reference-Q100:summary:0001"),
    ).toBeVisible();
    expect(window.location.hash).toContain("shot=shot-S100-001");
  });
});
