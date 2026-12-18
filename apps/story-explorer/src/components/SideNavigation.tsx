import { useMemo, useState } from "react";
import { buildSideHash } from "../lib/routes";
import type { SideManifest } from "../types";

interface SideNavigationProps {
  manifest: SideManifest;
  activeSideStoryId?: string;
}

const PAGE_SIZE = 100;

export function SideNavigation({
  manifest,
  activeSideStoryId,
}: SideNavigationProps) {
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("");
  const [region, setRegion] = useState("");
  const [mainStoryline, setMainStoryline] = useState("");
  const [limit, setLimit] = useState(PAGE_SIZE);

  const categories = useMemo(
    () =>
      [...new Set(manifest.stories.flatMap((entry) => entry.categories ?? []))]
        .sort(),
    [manifest.stories],
  );
  const regions = useMemo(
    () =>
      [...new Set(manifest.stories.flatMap((entry) => entry.regions ?? []))]
        .sort(),
    [manifest.stories],
  );
  const mainStorylines = useMemo(
    () =>
      [
        ...new Set(
          manifest.stories.flatMap(
            (entry) => entry.matchedMainStorylineIds ?? [],
          ),
        ),
      ].sort((left, right) =>
        left.localeCompare(right, "zh-CN", { numeric: true }),
      ),
    [manifest.stories],
  );
  const normalizedQuery = query.trim().toLocaleLowerCase("zh-CN");
  const filtered = manifest.stories.filter((entry) => {
    const text = `${entry.sideStoryId} ${entry.titleZh} ${entry.shortSummaryZh}`
      .toLocaleLowerCase("zh-CN");
    return (
      (!normalizedQuery || text.includes(normalizedQuery)) &&
      (!category || entry.categories?.includes(category)) &&
      (!region || entry.regions?.includes(region)) &&
      (!mainStoryline ||
        entry.matchedMainStorylineIds?.includes(mainStoryline))
    );
  });
  const visible = filtered.slice(0, limit);

  const resetPage = () => setLimit(PAGE_SIZE);

  return (
    <div className="side-navigation">
      <label className="side-search">
        <span>筛选支线</span>
        <input
          aria-label="筛选支线"
          onChange={(event) => {
            setQuery(event.target.value);
            resetPage();
          }}
          placeholder="标题、摘要、支线 ID"
          type="search"
          value={query}
        />
      </label>
      <div className="side-filters">
        <label>
          <span>类别</span>
          <select
            aria-label="支线类别"
            onChange={(event) => {
              setCategory(event.target.value);
              resetPage();
            }}
            value={category}
          >
            <option value="">全部</option>
            {categories.map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span>区域</span>
          <select
            aria-label="支线区域"
            onChange={(event) => {
              setRegion(event.target.value);
              resetPage();
            }}
            value={region}
          >
            <option value="">全部</option>
            {regions.map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span>主线</span>
          <select
            aria-label="关联主线"
            onChange={(event) => {
              setMainStoryline(event.target.value);
              resetPage();
            }}
            value={mainStoryline}
          >
            <option value="">全部</option>
            {mainStorylines.map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </select>
        </label>
      </div>
      <p className="side-result-count">
        {filtered.length} 条支线 · 当前显示 {visible.length}
      </p>
      <ol className="side-story-list">
        {visible.map((entry) => (
          <li key={entry.sideStoryId}>
            <a
              aria-current={
                entry.sideStoryId === activeSideStoryId
                  ? "page"
                  : undefined
              }
              href={buildSideHash(entry.sideStoryId)}
            >
              <strong>{entry.titleZh}</strong>
              <small>
                {entry.sideStoryId} · {entry.questCount} 个任务
              </small>
              <span>{entry.shortSummaryZh}</span>
            </a>
          </li>
        ))}
      </ol>
      {visible.length < filtered.length ? (
        <button
          className="load-more"
          onClick={() => setLimit((value) => value + PAGE_SIZE)}
          type="button"
        >
          加载更多
        </button>
      ) : null}
    </div>
  );
}
