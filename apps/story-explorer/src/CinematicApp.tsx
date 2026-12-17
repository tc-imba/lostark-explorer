import {
  BookOpenCheck,
  Menu,
  Search,
  ShieldCheck,
} from "lucide-react";
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { CitationChip } from "./components/CitationChip";
import { AuditView } from "./components/AuditView";
import { DownloadMenu } from "./components/DownloadMenu";
import { ReferenceWorkspace } from "./components/ReferenceWorkspace";
import { SearchDialog } from "./components/SearchDialog";
import { ScreenplayView } from "./components/ScreenplayView";
import { StoryNavigation } from "./components/StoryNavigation";
import { Button } from "./components/ui/Button";
import { Sheet } from "./components/ui/Sheet";
import {
  buildMainHash,
  buildSideHash,
  parseHashRoute,
  type AppRoute,
} from "./lib/routes";
import {
  validateMainStoryDocument,
  validateMatchShard,
  validateSideStoryDocument,
} from "./lib/artifactValidation";
import {
  loadStaticJson,
  loadOptionalStaticJson,
} from "./lib/staticData";
import type {
  CutsceneSource,
  CinematicSearchIndex,
  CinematicSearchIndexEntry,
  EvidenceItem,
  FullAuditReport,
  MainManifest,
  MainStoryDocument,
  ManifestV2,
  MatchShard,
  SideMainMatch,
  SideManifest,
  SideStoryDocument,
  SourceQuest,
  SourceReference,
} from "./types";

function useViewportWidth() {
  const [width, setWidth] = useState(() => window.innerWidth);
  useEffect(() => {
    const update = () => setWidth(window.innerWidth);
    window.addEventListener("resize", update);
    return () => window.removeEventListener("resize", update);
  }, []);
  return width;
}

function normalizeRoute(route: AppRoute): AppRoute {
  if (route.kind === "story") {
    return {
      kind: "main",
      storylineId: route.storylineId,
      shotId: route.blockId,
      reference:
        route.questId && route.evidenceIds[0]
          ? {
              type: "quest",
              refId: `Q${route.questId}`,
              itemId: route.evidenceIds[0],
            }
          : undefined,
    };
  }
  return route;
}

const questKindMap: Record<string, EvidenceItem["kind"]> = {
  title: "title",
  summary: "summary",
  stageObjective: "storyNode",
  storyNode: "storyNode",
  talk: "dialogue",
  dialogue: "dialogue",
  balloon: "dialogue",
  choice: "choice",
  popup: "visual",
  visual: "visual",
  success: "result",
  result: "result",
  failure: "failure",
  other: "other",
};

function normalizeQuestShard(value: unknown): SourceQuest {
  const shard = value as {
    questId?: number;
    title?: string;
    source?: {
      questId?: number;
      title?: string;
      relationships?: unknown[];
      evidence?: Array<Record<string, unknown>>;
    };
    evidence?: Array<Record<string, unknown>>;
    fullArcCombination?: number[];
    referencedQuestIds?: number[];
  };
  const source = shard.source ?? shard;
  const questId = Number(source.questId ?? shard.questId);
  const rows = source.evidence ?? shard.evidence ?? [];
  return {
    questId,
    title: String(source.title ?? shard.title ?? `任务 ${questId}`),
    inferredMainStory: true,
    fullArcCombination: shard.fullArcCombination ?? [],
    referencedQuestIds: shard.referencedQuestIds ?? [],
    evidence: rows.map((row, index) => {
      const rawChinese = String(
        row.rawChinese ?? row.normalizedChinese ?? "",
      );
      return {
        evidenceId: String(row.evidenceId ?? `Q${questId}:other:${index}`),
        questId,
        localizationKey: String(row.localizationKey ?? ""),
        kind: questKindMap[String(row.kind ?? "other")] ?? "other",
        rawChinese,
        normalizedChinese: String(
          row.normalizedChinese ?? rawChinese,
        ),
        soundEvent:
          typeof row.soundEvent === "string"
            ? row.soundEvent
            : typeof row.sound === "string"
              ? row.sound
              : undefined,
        explicitlyReferenced: Boolean(
          row.explicitlyReferenced ?? true,
        ),
        sourceOrder: Number(row.sourceOrder ?? index),
        duplicateOf:
          typeof row.duplicateOf === "string"
            ? row.duplicateOf
            : undefined,
      };
    }),
  };
}

async function loadQuest(refId: string): Promise<SourceQuest> {
  const direct = await loadOptionalStaticJson<unknown>(
    `quests/${refId}.json`,
  );
  if (direct) {
    return normalizeQuestShard(direct);
  }
  return normalizeQuestShard(
    await loadStaticJson<unknown>(`side/quests/${refId}.json`),
  );
}

interface CinematicAppProps {
  manifest: ManifestV2;
}

export function CinematicApp({ manifest }: CinematicAppProps) {
  const [route, setRoute] = useState<AppRoute>(() =>
    normalizeRoute(parseHashRoute(window.location.hash)),
  );
  const [mainManifest, setMainManifest] = useState<MainManifest | null>(
    null,
  );
  const [sideManifest, setSideManifest] = useState<SideManifest | null>(
    null,
  );
  const [screenplay, setScreenplay] = useState<
    MainStoryDocument | SideStoryDocument | null
  >(null);
  const [questIndex, setQuestIndex] = useState<
    Record<string, SourceQuest>
  >({});
  const [cutsceneIndex, setCutsceneIndex] = useState<
    Record<string, CutsceneSource>
  >({});
  const [supplements, setSupplements] = useState<SideMainMatch[]>([]);
  const [audit, setAudit] = useState<FullAuditReport | null>(null);
  const [searchOpen, setSearchOpen] = useState(route.kind === "search");
  const [navigationOpen, setNavigationOpen] = useState(false);
  const [referenceOpen, setReferenceOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const mainCache = useRef(new Map<string, MainStoryDocument>());
  const sideCache = useRef(new Map<string, SideStoryDocument>());
  const questCache = useRef(new Map<string, SourceQuest>());
  const cutsceneCache = useRef(new Map<string, CutsceneSource>());
  const matchCache = useRef(new Map<string, SideMainMatch[]>());
  const compact = useViewportWidth() < 1280;

  useEffect(() => {
    const onHashChange = () => {
      const next = normalizeRoute(parseHashRoute(window.location.hash));
      setRoute(next);
      setSearchOpen(next.kind === "search");
    };
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  const navigate = useCallback((hash: string) => {
    window.location.hash = hash;
    setRoute(normalizeRoute(parseHashRoute(hash)));
  }, []);

  useEffect(() => {
    let cancelled = false;
    void Promise.all([
      loadStaticJson<MainManifest>(manifest.main.manifestPath),
      loadStaticJson<SideManifest>(manifest.side.manifestPath),
    ])
      .then(([main, side]) => {
        if (!cancelled) {
          setMainManifest(main);
          setSideManifest(side);
        }
      })
      .catch((loadError) => {
        if (!cancelled) {
          setError(
            loadError instanceof Error
              ? loadError.message
              : "无法读取电影剧情清单。",
          );
        }
      });
    return () => {
      cancelled = true;
    };
  }, [manifest.main.manifestPath, manifest.side.manifestPath]);

  useEffect(() => {
    if (!mainManifest || !sideManifest) {
      return;
    }
    let cancelled = false;
    const effectiveRoute =
      route.kind === "main" || route.kind === "side"
        ? route
        : {
            kind: "main" as const,
            storylineId:
              mainManifest.storylines[0]?.storylineId ?? "1",
          };
    if (effectiveRoute.kind === "main") {
      const entry =
        mainManifest.storylines.find(
          (item) => item.storylineId === effectiveRoute.storylineId,
        ) ?? mainManifest.storylines[0];
      if (!entry) {
        setError("主线清单为空。");
        return;
      }
      const cached = mainCache.current.get(entry.storylineId);
      const request = cached
        ? Promise.resolve(cached)
        : loadStaticJson<unknown>(entry.storyPath).then((value) => {
            const validated = validateMainStoryDocument(value);
            mainCache.current.set(entry.storylineId, validated);
            return validated;
          });
      void request.then((value) => {
        if (!cancelled) {
          setScreenplay(value);
        }
      });
    } else {
      const entry =
        sideManifest.stories.find(
          (item) => item.sideStoryId === effectiveRoute.sideStoryId,
        ) ?? sideManifest.stories[0];
      if (!entry) {
        setError("支线清单为空。");
        return;
      }
      const cached = sideCache.current.get(entry.sideStoryId);
      const request = cached
        ? Promise.resolve(cached)
        : loadStaticJson<unknown>(entry.storyPath).then((value) => {
            const validated = validateSideStoryDocument(value);
            sideCache.current.set(entry.sideStoryId, validated);
            return validated;
          });
      void request.then((value) => {
        if (!cancelled) {
          setScreenplay(value);
        }
      });
    }
    return () => {
      cancelled = true;
    };
  }, [mainManifest, route, sideManifest]);

  useEffect(() => {
    let cancelled = false;
    const reference =
      route.kind === "main" || route.kind === "side"
        ? route.reference
        : undefined;
    if (reference?.type === "quest") {
      const cached = questCache.current.get(reference.refId);
      const request = cached
        ? Promise.resolve(cached)
        : loadQuest(reference.refId).then((quest) => {
            questCache.current.set(reference.refId, quest);
            return quest;
          });
      void request.then((quest) => {
        if (!cancelled) {
          setQuestIndex({ [reference.refId]: quest });
          if (compact) {
            setReferenceOpen(true);
          }
        }
      });
    } else {
      setQuestIndex({});
    }
    if (reference?.type === "cutscene") {
      const cached = cutsceneCache.current.get(reference.refId);
      const request = cached
        ? Promise.resolve(cached)
        : loadStaticJson<CutsceneSource>(
            `cutscenes/${reference.refId}.json`,
          ).then((cutscene) => {
            cutsceneCache.current.set(reference.refId, cutscene);
            return cutscene;
          });
      void request.then((cutscene) => {
        if (!cancelled) {
          setCutsceneIndex({ [reference.refId]: cutscene });
          if (compact) {
            setReferenceOpen(true);
          }
        }
      });
    } else {
      setCutsceneIndex({});
    }
    return () => {
      cancelled = true;
    };
  }, [compact, route]);

  useEffect(() => {
    if (route.kind !== "main" && route.kind !== "side") {
      setSupplements([]);
      return;
    }
    const key =
      route.kind === "main"
        ? `main:${route.storylineId}`
        : `side:${route.sideStoryId}`;
    const cached = matchCache.current.get(key);
    const path =
      route.kind === "main"
        ? `matches/by-main/${route.storylineId}.json`
        : `matches/by-side/${route.sideStoryId}.json`;
    let cancelled = false;
    const request = cached
      ? Promise.resolve(cached)
      : loadOptionalStaticJson<unknown>(path).then((value) => {
          const matches = value
            ? validateMatchShard(value).matches
            : [];
          matchCache.current.set(key, matches);
          return matches;
        });
    void request.then((matches) => {
      if (!cancelled) {
        setSupplements(matches);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [route]);

  useEffect(() => {
    if (route.kind !== "audit") {
      return;
    }
    let cancelled = false;
    void loadStaticJson<FullAuditReport>(
      manifest.artifacts.auditReportPath,
    )
      .then((value) => {
        if (!cancelled) {
          setAudit(value);
        }
      })
      .catch((loadError) => {
        if (!cancelled) {
          setError(
            loadError instanceof Error
              ? loadError.message
              : "无法读取完整审计。",
          );
        }
      });
    return () => {
      cancelled = true;
    };
  }, [manifest.artifacts.auditReportPath, route.kind]);

  const activeReference =
    route.kind === "main" || route.kind === "side"
      ? route.reference
      : undefined;
  const activeShotId =
    route.kind === "main" || route.kind === "side"
      ? route.shotId
      : undefined;

  const renderCitation = useCallback(
    (reference: SourceReference, shotId?: string) => {
      const href =
        route.kind === "side"
          ? buildSideHash(route.sideStoryId, {
              reference,
              shotId,
            })
          : buildMainHash(
              route.kind === "main" ? route.storylineId : "1",
              { reference, shotId },
            );
      const label =
        reference.type === "quest"
          ? `[${reference.refId}]`
          : `[过场 ${reference.refId}]`;
      return (
        <CitationChip
          ariaLabel={`${reference.type === "quest" ? "任务" : "过场"}证据 ${reference.refId}`}
          href={href}
          label={label}
          preview={{
            title: reference.refId,
            kind: reference.type === "quest" ? "任务参考" : "过场参考",
            text: reference.itemId,
          }}
        />
      );
    },
    [route],
  );

  const returnHref = useMemo(() => {
    if (route.kind === "side") {
      return buildSideHash(route.sideStoryId, {
        shotId: route.shotId,
      });
    }
    if (route.kind === "main") {
      return buildMainHash(route.storylineId, {
        shotId: route.shotId,
      });
    }
    return undefined;
  }, [route]);

  const activeStoryKind =
    screenplay && "sideStory" in screenplay ? "side" : "main";
  const activeEntry =
    activeStoryKind === "main"
      ? mainManifest?.storylines.find(
          (entry) =>
            entry.storylineId ===
            (screenplay && "storyline" in screenplay
              ? screenplay.storyline.storylineId
              : ""),
        )
      : sideManifest?.stories.find(
          (entry) =>
            entry.sideStoryId ===
            (screenplay && "sideStory" in screenplay
              ? screenplay.sideStory.sideStoryId
              : ""),
        );
  const loadSearchIndex = useCallback(
    () =>
      loadStaticJson<CinematicSearchIndex>(
        manifest.artifacts.searchIndexPath,
      ),
    [manifest.artifacts.searchIndexPath],
  );
  const selectSearchResult = useCallback(
    (result: CinematicSearchIndexEntry) => {
      setSearchOpen(false);
      navigate(
        result.storyKind === "main"
          ? buildMainHash(result.storyId, {
              reference: result.reference,
              shotId: result.shotId,
            })
          : buildSideHash(result.storyId, {
              reference: result.reference,
              shotId: result.shotId,
            }),
      );
    },
    [navigate],
  );
  const activeContentHash =
    activeStoryKind === "main" &&
    screenplay &&
    "storyline" in screenplay
      ? buildMainHash(screenplay.storyline.storylineId)
      : screenplay && "sideStory" in screenplay
        ? buildSideHash(screenplay.sideStory.sideStoryId)
        : buildMainHash("1");

  if (error) {
    return <div role="alert">{error}</div>;
  }
  if (!mainManifest || !sideManifest || !screenplay) {
    return <div className="loading">正在打开电影剧情档案…</div>;
  }

  const navigation = (
    <StoryNavigation
      mainDocument={
        "storyline" in screenplay ? screenplay : null
      }
      mainManifest={mainManifest}
      route={route}
      sideManifest={sideManifest}
    />
  );
  const references = (
    <ReferenceWorkspace
      activeReference={activeReference}
      cutsceneIndex={cutsceneIndex}
      questIndex={questIndex}
      returnHref={returnHref}
      supplements={supplements}
    />
  );

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="topbar-start">
          {compact ? (
            <Sheet
              closeLabel="关闭故事导航"
              onOpenChange={setNavigationOpen}
              open={navigationOpen}
              side="left"
              title="故事导航"
              trigger={
                <Button variant="outline" aria-label="打开故事导航">
                  <Menu aria-hidden="true" size={16} />
                </Button>
              }
            >
              {navigation}
            </Sheet>
          ) : null}
          <div className="brand">
            阿克拉西亚 · 电影剧情档案
            <small>MAIN &amp; SIDE SCREENPLAYS</small>
          </div>
        </div>
        <div className="topbar-tools">
          <Button
            aria-label="搜索剧情档案"
            onClick={() => {
              setSearchOpen(true);
              navigate("#/search?q=");
            }}
            variant="outline"
          >
            <Search aria-hidden="true" size={15} />
            <span className="tool-label">搜索</span>
          </Button>
          {activeEntry ? (
            <DownloadMenu
              activeEntry={activeEntry}
              manifest={manifest}
              storyKind={activeStoryKind}
            />
          ) : null}
          {compact ? (
            <Button
              aria-label="打开剧情参考"
              onClick={() => setReferenceOpen(true)}
              variant="outline"
            >
              <BookOpenCheck aria-hidden="true" size={15} />
              <span className="tool-label">参考</span>
            </Button>
          ) : null}
          <Button
            aria-label="打开完整审计"
            onClick={() => navigate("#/audit")}
            variant="outline"
          >
            <ShieldCheck aria-hidden="true" size={15} />
            <span className="tool-label">审计</span>
          </Button>
        </div>
      </header>
      <div className="workspace">
        <div className="desktop-navigation">{navigation}</div>
        {route.kind === "audit" && audit ? (
          <AuditView audit={audit} />
        ) : (
          <ScreenplayView
            activeShotId={activeShotId}
            document={screenplay}
            renderCitation={renderCitation}
          />
        )}
        <div className="desktop-evidence">{references}</div>
      </div>
      {compact ? (
        <Sheet
          closeLabel="关闭剧情参考"
          onOpenChange={setReferenceOpen}
          open={referenceOpen}
          title="剧情参考"
        >
          {references}
        </Sheet>
      ) : null}
      <SearchDialog
        initialQuery={route.kind === "search" ? route.query : ""}
        loadIndex={loadSearchIndex}
        manifest={manifest}
        onOpenChange={(open) => {
          setSearchOpen(open);
          if (!open && route.kind === "search") {
            navigate(activeContentHash);
          }
        }}
        onSelect={selectSearchResult}
        open={searchOpen}
      />
    </div>
  );
}
