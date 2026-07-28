import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { CitationChip } from "../components/CitationChip";
import { installFixtureFetch } from "../test-data/fixtureFetch";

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
});
