import * as Dialog from "@radix-ui/react-dialog";
import { Search, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import type {
  CinematicSearchIndex,
  CinematicSearchIndexEntry,
  ManifestV2,
  Manifest,
  SearchIndex,
  SearchIndexEntry,
} from "../types";

const resultKindLabels: Record<SearchIndexEntry["kind"], string> = {
  screenplay: "剧本",
  evidence: "证据",
  appendix: "附录",
};

interface LegacySearchDialogProps {
  open: boolean;
  initialQuery?: string;
  manifest: Manifest;
  onOpenChange: (open: boolean) => void;
  loadIndex: () => Promise<SearchIndex>;
  onSelect: (result: SearchIndexEntry) => void;
}

function LegacySearchDialog({
  open,
  initialQuery = "",
  manifest,
  onOpenChange,
  loadIndex,
  onSelect,
}: LegacySearchDialogProps) {
  const [query, setQuery] = useState(initialQuery);
  const [index, setIndex] = useState<SearchIndex | null>(null);

  useEffect(() => {
    if (open && !index) {
      void loadIndex().then(setIndex);
    }
  }, [index, loadIndex, open]);

  useEffect(() => {
    if (open) {
      setQuery(initialQuery);
    }
  }, [initialQuery, open]);

  const results = useMemo(() => {
    const normalizedQuery = query.trim().toLocaleLowerCase("zh-CN");
    if (!normalizedQuery || !index) {
      return [];
    }
    return index.results.filter((result) =>
      `${result.titleZh} ${result.textZh} ${result.storylineId} ${
        result.questId ?? ""
      }`
        .toLocaleLowerCase("zh-CN")
        .includes(normalizedQuery),
    );
  }, [index, query]);

  const storylineGroups = useMemo(
    () =>
      manifest.storylines
        .map((storyline) => ({
          storyline,
          results: results.filter(
            (result) => result.storylineId === storyline.storylineId,
          ),
        }))
        .filter((group) => group.results.length > 0),
    [manifest.storylines, results],
  );

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="dialog-overlay" />
        <Dialog.Content
          className="search-dialog"
          aria-describedby="search-description"
        >
          <div className="dialog-title-row">
            <div>
              <Dialog.Title>搜索剧情档案</Dialog.Title>
              <Dialog.Description id="search-description">
                搜索剧本、任务证据、角色、改编说明与附录。
              </Dialog.Description>
            </div>
            <Dialog.Close asChild>
              <button className="icon-button" aria-label="关闭搜索">
                <X aria-hidden="true" size={18} />
              </button>
            </Dialog.Close>
          </div>
          <label className="search-field">
            <Search aria-hidden="true" size={18} />
            <span className="sr-only">搜索文字</span>
            <input
              type="search"
              aria-label="搜索文字"
              value={query}
              autoFocus
              onChange={(event) => setQuery(event.target.value)}
              placeholder="任务、角色、对白或证据…"
            />
          </label>
          <div className="search-results" aria-live="polite">
            {storylineGroups.map(({ storyline, results: groupResults }) => {
              return (
                <section key={storyline.storylineId}>
                  <h2>
                    Storyline {storyline.storylineId} ·{" "}
                    {storyline.displayTitle}
                  </h2>
                  {groupResults.map((result) => (
                    <button
                      type="button"
                      key={result.id}
                      aria-label={`${result.titleZh} ${result.textZh}`}
                      onClick={() => onSelect(result)}
                    >
                      <strong>{result.titleZh}</strong>
                      <span>{result.textZh}</span>
                      <small>{resultKindLabels[result.kind]}</small>
                    </button>
                  ))}
                </section>
              );
            })}
            {query && index && results.length === 0 ? (
              <p className="empty-search">没有找到匹配资料。</p>
            ) : null}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

const cinematicKindLabels: Record<
  CinematicSearchIndexEntry["kind"],
  string
> = {
  "main-screenplay": "主线电影剧本",
  "side-screenplay": "支线电影剧本",
  "quest-evidence": "任务参考",
  "cutscene-evidence": "过场参考",
  supplement: "补充建议",
};

interface CinematicSearchDialogProps {
  open: boolean;
  initialQuery?: string;
  manifest: ManifestV2;
  onOpenChange: (open: boolean) => void;
  loadIndex: () => Promise<CinematicSearchIndex>;
  onSelect: (result: CinematicSearchIndexEntry) => void;
}

function CinematicSearchDialog({
  open,
  initialQuery = "",
  onOpenChange,
  loadIndex,
  onSelect,
}: CinematicSearchDialogProps) {
  const [query, setQuery] = useState(initialQuery);
  const [index, setIndex] = useState<CinematicSearchIndex | null>(null);

  useEffect(() => {
    if (open && !index) {
      void loadIndex().then(setIndex);
    }
  }, [index, loadIndex, open]);

  useEffect(() => {
    if (open) {
      setQuery(initialQuery);
    }
  }, [initialQuery, open]);

  const results = useMemo(() => {
    const normalized = query.trim().toLocaleLowerCase("zh-CN");
    if (!normalized || !index) {
      return [];
    }
    return index.results.filter((result) =>
      `${result.titleZh} ${result.textZh} ${result.storyId} ${
        cinematicKindLabels[result.kind]
      }`
        .toLocaleLowerCase("zh-CN")
        .includes(normalized),
    );
  }, [index, query]);

  const groups = useMemo(
    () =>
      (["main", "side"] as const)
        .map((storyKind) => ({
          storyKind,
          results: results.filter(
            (result) => result.storyKind === storyKind,
          ),
        }))
        .filter((group) => group.results.length > 0),
    [results],
  );

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="dialog-overlay" />
        <Dialog.Content
          className="search-dialog"
          aria-describedby="cinematic-search-description"
        >
          <div className="dialog-title-row">
            <div>
              <Dialog.Title>搜索剧情档案</Dialog.Title>
              <Dialog.Description id="cinematic-search-description">
                搜索主线、支线、任务、过场和补充建议。
              </Dialog.Description>
            </div>
            <Dialog.Close asChild>
              <button className="icon-button" aria-label="关闭搜索">
                <X aria-hidden="true" size={18} />
              </button>
            </Dialog.Close>
          </div>
          <label className="search-field">
            <Search aria-hidden="true" size={18} />
            <span className="sr-only">搜索文字</span>
            <input
              aria-label="搜索文字"
              autoFocus
              onChange={(event) => setQuery(event.target.value)}
              placeholder="主线、支线、角色、对白或来源…"
              type="search"
              value={query}
            />
          </label>
          <div className="search-results" aria-live="polite">
            {groups.map((group) => (
              <section key={group.storyKind}>
                <h2>{group.storyKind === "main" ? "主线" : "支线"}</h2>
                {group.results.map((result) => (
                  <button
                    aria-label={`${result.titleZh} ${
                      cinematicKindLabels[result.kind]
                    } ${result.textZh}`}
                    key={result.id}
                    onClick={() => onSelect(result)}
                    type="button"
                  >
                    <strong>{result.titleZh}</strong>
                    <span>{result.textZh}</span>
                    <small>{cinematicKindLabels[result.kind]}</small>
                  </button>
                ))}
              </section>
            ))}
            {query && index && results.length === 0 ? (
              <p className="empty-search">没有找到匹配资料。</p>
            ) : null}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

type SearchDialogProps =
  | LegacySearchDialogProps
  | CinematicSearchDialogProps;

export function SearchDialog(props: SearchDialogProps) {
  if ("manifest" in props && "storylines" in props.manifest) {
    return <LegacySearchDialog {...(props as LegacySearchDialogProps)} />;
  }
  return (
    <CinematicSearchDialog {...(props as CinematicSearchDialogProps)} />
  );
}
