import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { Download, FileJson, FileText } from "lucide-react";
import { storyDataUrl } from "../lib/staticData";
import type {
  MainManifestEntry,
  Manifest,
  ManifestV2,
  SideManifestEntry,
  StoryKind,
  StorylineManifestEntry,
} from "../types";
import { Button } from "./ui/Button";

interface LegacyDownloadMenuProps {
  manifest: Manifest;
  activeEntry: StorylineManifestEntry;
}

function LegacyDownloadMenu({
  manifest,
  activeEntry,
}: LegacyDownloadMenuProps) {
  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger asChild>
        <Button variant="outline" aria-label="下载">
          <Download aria-hidden="true" size={15} />
          <span>下载</span>
        </Button>
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content
          className="download-menu"
          sideOffset={8}
          align="end"
        >
          <DropdownMenu.Label>当前故事线</DropdownMenu.Label>
          <DropdownMenu.Item asChild>
            <a href={storyDataUrl(activeEntry.markdownPath)} download>
              <FileText aria-hidden="true" size={15} />
              当前故事线 Markdown
            </a>
          </DropdownMenu.Item>
          <DropdownMenu.Item asChild>
            <a href={storyDataUrl(activeEntry.jsonPath)} download>
              <FileJson aria-hidden="true" size={15} />
              当前故事线 JSON
            </a>
          </DropdownMenu.Item>
          <DropdownMenu.Separator />
          <DropdownMenu.Label>完整档案</DropdownMenu.Label>
          <DropdownMenu.Item asChild>
            <a
              href={storyDataUrl(manifest.artifacts.allMarkdownPath)}
              download
            >
              <FileText aria-hidden="true" size={15} />
              全部故事线 Markdown
            </a>
          </DropdownMenu.Item>
          <DropdownMenu.Item asChild>
            <a href={storyDataUrl(manifest.artifacts.allJsonPath)} download>
              <FileJson aria-hidden="true" size={15} />
              全部故事线 JSON
            </a>
          </DropdownMenu.Item>
          <DropdownMenu.Separator />
          <DropdownMenu.Item asChild>
            <a
              href={storyDataUrl(manifest.artifacts.auditReportPath)}
              download
            >
              <FileJson aria-hidden="true" size={15} />
              公开审计报告 JSON
            </a>
          </DropdownMenu.Item>
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}

interface CinematicDownloadMenuProps {
  manifest: ManifestV2;
  activeEntry: MainManifestEntry | SideManifestEntry;
  storyKind: StoryKind;
}

function CinematicDownloadMenu({
  manifest,
  activeEntry,
  storyKind,
}: CinematicDownloadMenuProps) {
  const currentLabel = storyKind === "main" ? "当前主线" : "当前支线";
  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger asChild>
        <Button variant="outline" aria-label="下载">
          <Download aria-hidden="true" size={15} />
          <span>下载</span>
        </Button>
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content
          align="end"
          className="download-menu"
          sideOffset={8}
        >
          <DropdownMenu.Label>{currentLabel}</DropdownMenu.Label>
          <DropdownMenu.Item asChild>
            <a href={storyDataUrl(activeEntry.markdownPath)} download>
              <FileText aria-hidden="true" size={15} />
              {currentLabel} Markdown
            </a>
          </DropdownMenu.Item>
          <DropdownMenu.Item asChild>
            <a href={storyDataUrl(activeEntry.jsonPath)} download>
              <FileJson aria-hidden="true" size={15} />
              {currentLabel} JSON
            </a>
          </DropdownMenu.Item>
          <DropdownMenu.Separator />
          <DropdownMenu.Label>完整档案</DropdownMenu.Label>
          <DropdownMenu.Item asChild>
            <a
              href={storyDataUrl(
                manifest.artifacts.allMainJsonPath ??
                  "downloads/all-main.json",
              )}
              download
            >
              <FileJson aria-hidden="true" size={15} />
              全部主线 JSON
            </a>
          </DropdownMenu.Item>
          <DropdownMenu.Item asChild>
            <a
              href={storyDataUrl(
                manifest.artifacts.allMainMarkdownPath ??
                  "downloads/all-main.md",
              )}
              download
            >
              <FileText aria-hidden="true" size={15} />
              全部主线 Markdown
            </a>
          </DropdownMenu.Item>
          <DropdownMenu.Item asChild>
            <a
              href={storyDataUrl(
                manifest.artifacts.allSideSummariesMarkdownPath ??
                  "downloads/all-side-summaries.md",
              )}
              download
            >
              <FileText aria-hidden="true" size={15} />
              全部支线摘要 Markdown
            </a>
          </DropdownMenu.Item>
          <DropdownMenu.Item asChild>
            <a
              href={storyDataUrl(
                manifest.artifacts.allSideScreenplaysJsonPath ??
                  "downloads/all-side-screenplays.json",
              )}
              download
            >
              <FileJson aria-hidden="true" size={15} />
              全部支线剧本 JSON
            </a>
          </DropdownMenu.Item>
          <DropdownMenu.Separator />
          <DropdownMenu.Item asChild>
            <a
              href={storyDataUrl(manifest.artifacts.auditReportPath)}
              download
            >
              <FileJson aria-hidden="true" size={15} />
              完整审计报告 JSON
            </a>
          </DropdownMenu.Item>
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}

type DownloadMenuProps =
  | LegacyDownloadMenuProps
  | CinematicDownloadMenuProps;

export function DownloadMenu(props: DownloadMenuProps) {
  if ("storyKind" in props) {
    return <CinematicDownloadMenu {...props} />;
  }
  return <LegacyDownloadMenu {...props} />;
}
