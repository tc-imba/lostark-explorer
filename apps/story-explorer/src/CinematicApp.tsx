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
  ShotVideoReferenceData,
  ShotVideoReferences,
  SourceQuest,
  SourceReference,
  VideoCatalog,
  VideoManifest,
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

const maxVideoDurationMs = 7 * 24 * 60 * 60 * 1_000;

function videoDataError(): Error {
  return new Error("录像参考数据无效。");
}

function requireRecord(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    throw videoDataError();
  }
  return value as Record<string, unknown>;
}

function requireString(
  value: unknown,
  options?: { maxLength?: number },
): string {
  if (
    typeof value !== "string" ||
    value.length === 0 ||
    value.length > (options?.maxLength ?? 1_024)
  ) {
    throw videoDataError();
  }
  return value;
}

export function requireSafeRelativePath(
  value: unknown,
  options?: {
    extension?: RegExp;
    prefix?: string;
  },
): string {
  const path = requireString(value, { maxLength: 2_048 });
  const segments = path.split("/");
  if (
    path.includes("%") ||
    /[\u0000-\u001F\u007F]/.test(path) ||
    path.includes("\\") ||
    path.includes("?") ||
    path.includes("#") ||
    path.startsWith("/") ||
    segments.some(
      (segment) =>
        segment === "" ||
        segment === "." ||
        segment === ".." ||
        segment.includes(":"),
    ) ||
    (options?.prefix && !path.startsWith(options.prefix)) ||
    (options?.extension && !options.extension.test(path))
  ) {
    throw videoDataError();
  }
  return path;
}

function requireBoundedInteger(
  value: unknown,
  minimum: number,
  maximum: number,
): number {
  if (
    typeof value !== "number" ||
    !Number.isSafeInteger(value) ||
    value < minimum ||
    value > maximum
  ) {
    throw videoDataError();
  }
  return value;
}

function validateVideoManifestData(value: unknown): VideoManifest {
  const candidate = requireRecord(value);
  if (candidate.schemaVersion !== 1) {
    throw videoDataError();
  }
  const catalogPath = requireSafeRelativePath(candidate.catalogPath, {
    extension: /\.json$/i,
  });
  const byShotPathTemplate = requireString(
    candidate.byShotPathTemplate,
    { maxLength: 2_048 },
  );
  if (
    (byShotPathTemplate.match(/\{shotId\}/g) ?? []).length !== 1
  ) {
    throw videoDataError();
  }
  requireSafeRelativePath(
    byShotPathTemplate.replace("{shotId}", "shot-safe"),
    { extension: /\.json$/i },
  );
  return {
    schemaVersion: 1,
    catalogPath,
    byShotPathTemplate,
  };
}

function validateVideoCatalogData(value: unknown): VideoCatalog {
  const candidate = requireRecord(value);
  if (
    candidate.schemaVersion !== 1 ||
    !Array.isArray(candidate.videos) ||
    candidate.videos.length > 10_000
  ) {
    throw videoDataError();
  }
  const videoIds = new Set<string>();
  const videos = candidate.videos.map((item) => {
    const video = requireRecord(item);
    const videoId = requireString(video.videoId, { maxLength: 256 });
    if (videoIds.has(videoId)) {
      throw videoDataError();
    }
    videoIds.add(videoId);
    const relativePath = requireSafeRelativePath(video.relativePath, {
      extension: /\.mp4$/i,
    });
    const displayName =
      video.displayName === undefined
        ? undefined
        : requireString(video.displayName, { maxLength: 512 });
    const title =
      video.title === undefined
        ? undefined
        : requireString(video.title, { maxLength: 512 });
    const durationMs =
      video.durationMs === undefined
        ? undefined
        : requireBoundedInteger(
            video.durationMs,
            0,
            maxVideoDurationMs,
          );
    return {
      videoId,
      relativePath,
      displayName,
      title,
      durationMs,
    };
  });
  return { schemaVersion: 1, videos };
}

function validateShotVideoReferencesData(
  value: unknown,
  expectedShotId: string,
): ShotVideoReferences {
  const candidate = requireRecord(value);
  if (
    candidate.schemaVersion !== 1 ||
    candidate.shotId !== expectedShotId ||
    (candidate.videoStatus !== "available" &&
      candidate.videoStatus !== "missing") ||
    (candidate.reviewStatus !== "reviewed" &&
      candidate.reviewStatus !== "unreviewed") ||
    !Array.isArray(candidate.videoReferences) ||
    candidate.videoReferences.length > 100
  ) {
    throw videoDataError();
  }
  const videoReferences = candidate.videoReferences.map((item) => {
    const reference = requireRecord(item);
    const startMs = requireBoundedInteger(
      reference.startMs,
      0,
      maxVideoDurationMs,
    );
    const endMs = requireBoundedInteger(
      reference.endMs,
      1,
      maxVideoDurationMs,
    );
    if (
      endMs <= startMs ||
      typeof reference.confidence !== "number" ||
      !Number.isFinite(reference.confidence) ||
      reference.confidence < 0 ||
      reference.confidence > 1 ||
      !["high-confidence", "candidate", "unresolved"].includes(
        String(reference.status),
      ) ||
      ![
        "usable",
        "commentary",
        "gameplay-heavy",
        "unresolved",
      ].includes(String(reference.usage)) ||
      (reference.reviewStatus !== "reviewed" &&
        reference.reviewStatus !== "unreviewed") ||
      !Array.isArray(reference.referenceFramePaths) ||
      reference.referenceFramePaths.length > 20
    ) {
      throw videoDataError();
    }
    return {
      videoId: requireString(reference.videoId, { maxLength: 256 }),
      segmentId: requireString(reference.segmentId, {
        maxLength: 256,
      }),
      startMs,
      endMs,
      confidence: reference.confidence,
      status: reference.status as
        | "high-confidence"
        | "candidate"
        | "unresolved",
      usage: reference.usage as
        | "usable"
        | "commentary"
        | "gameplay-heavy"
        | "unresolved",
      reviewStatus: reference.reviewStatus as
        | "reviewed"
        | "unreviewed",
      referenceFramePaths: reference.referenceFramePaths.map((path) =>
        requireSafeRelativePath(path, {
          prefix: "frames/",
          extension: /\.jpe?g$/i,
        }),
      ),
    };
  });
  return {
    schemaVersion: 1,
    shotId: expectedShotId,
    videoStatus: candidate.videoStatus,
    reviewStatus: candidate.reviewStatus,
    videoReferences,
  };
}

interface CinematicAppProps {
  manifest: ManifestV2;
}

export function CinematicApp({ manifest }: CinematicAppProps) {
  const [route, setRoute] = useState<AppRoute>(() =>
    window.location.hash
      ? normalizeRoute(parseHashRoute(window.location.hash))
      : { kind: "main", storylineId: "" },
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
  const [screenplayError, setScreenplayError] = useState<string | null>(
    null,
  );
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
  const [referenceOpen, setReferenceOpen] = useState(
    () =>
      (route.kind === "main" || route.kind === "side") &&
      Boolean(route.reference),
  );
  const [error, setError] = useState<string | null>(null);
  const mainCache = useRef(new Map<string, MainStoryDocument>());
  const sideCache = useRef(new Map<string, SideStoryDocument>());
  const questCache = useRef(new Map<string, SourceQuest>());
  const cutsceneCache = useRef(new Map<string, CutsceneSource>());
  const matchCache = useRef(new Map<string, SideMainMatch[]>());
  const videoManifestCache = useRef<Promise<VideoManifest> | null>(null);
  const videoCatalogCache = useRef<Promise<VideoCatalog> | null>(null);
  const shotVideoCache = useRef(
    new Map<string, Promise<ShotVideoReferenceData | null>>(),
  );
  const hasLoadedScreenplay = useRef(false);
  const referenceTrigger = useRef<HTMLButtonElement | null>(null);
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
    if (
      (route.kind === "main" || route.kind === "side") &&
      route.reference
    ) {
      setReferenceOpen(true);
    }
  }, [route]);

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
    setScreenplayError(null);
    if (effectiveRoute.kind === "main") {
      const entry =
        mainManifest.storylines.find(
          (item) => item.storylineId === effectiveRoute.storylineId,
        ) ?? mainManifest.storylines[0];
      if (!entry) {
        setScreenplay(null);
        setScreenplayError("主线清单为空。");
        return;
      }
      setScreenplay((current) =>
        current &&
        "storyline" in current &&
        current.storyline.storylineId === entry.storylineId
          ? current
          : null,
      );
      const cached = mainCache.current.get(entry.storylineId);
      const request = cached
        ? Promise.resolve(cached)
        : loadStaticJson<unknown>(entry.storyPath).then((value) => {
            const validated = validateMainStoryDocument(value);
            mainCache.current.set(entry.storylineId, validated);
            return validated;
          });
      void request
        .then((value) => {
          if (!cancelled) {
            hasLoadedScreenplay.current = true;
            setScreenplay(value);
          }
        })
        .catch((loadError) => {
          if (!cancelled) {
            setScreenplayError(
              loadError instanceof Error
                ? loadError.message
                : "无法读取主线电影剧本。",
            );
          }
        });
    } else {
      const entry =
        sideManifest.stories.find(
          (item) => item.sideStoryId === effectiveRoute.sideStoryId,
        ) ?? sideManifest.stories[0];
      if (!entry) {
        setScreenplay(null);
        setScreenplayError("支线清单为空。");
        return;
      }
      setScreenplay((current) =>
        current &&
        "sideStory" in current &&
        current.sideStory.sideStoryId === entry.sideStoryId
          ? current
          : null,
      );
      const cached = sideCache.current.get(entry.sideStoryId);
      const request = cached
        ? Promise.resolve(cached)
        : loadStaticJson<unknown>(entry.storyPath).then((value) => {
            const validated = validateSideStoryDocument(value);
            sideCache.current.set(entry.sideStoryId, validated);
            return validated;
          });
      void request
        .then((value) => {
          if (!cancelled) {
            hasLoadedScreenplay.current = true;
            setScreenplay(value);
          }
        })
        .catch((loadError) => {
          if (!cancelled) {
            setScreenplayError(
              loadError instanceof Error
                ? loadError.message
                : "无法读取支线电影剧本。",
            );
          }
        });
    }
    return () => {
      cancelled = true;
    };
  }, [mainManifest, route, sideManifest]);

  useEffect(() => {
    if (!mainManifest || route.kind !== "main") {
      return;
    }
    if (
      mainManifest.storylines.some(
        (entry) => entry.storylineId === route.storylineId,
      )
    ) {
      return;
    }
    const firstEntry = mainManifest.storylines[0];
    if (!firstEntry) {
      return;
    }
    window.history.replaceState(
      null,
      "",
      `#/story/${encodeURIComponent(firstEntry.storylineId)}`,
    );
    setRoute({
      kind: "main",
      storylineId: firstEntry.storylineId,
    });
  }, [mainManifest, route]);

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
          setReferenceOpen(true);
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
          setReferenceOpen(true);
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
    if (route.kind === "main") {
      const entry = mainManifest?.storylines.find(
        (item) => item.storylineId === route.storylineId,
      );
      if (!entry || entry.chapterType !== "main") {
        setSupplements([]);
        return;
      }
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
  }, [mainManifest, route]);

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
  const videoAssetBasePath = useMemo(() => {
    const manifestPath = manifest.video?.manifestPath;
    if (!manifestPath) {
      return "";
    }
    const separator = manifestPath.lastIndexOf("/");
    return separator >= 0 ? manifestPath.slice(0, separator + 1) : "";
  }, [manifest.video?.manifestPath]);
  const loadShotVideoReferences = useCallback(
    async (shotId: string) => {
      const video = manifest.video;
      if (!video?.available) {
        return null;
      }
      const videoManifestPath = requireSafeRelativePath(
        video.manifestPath,
        { extension: /\.json$/i },
      );
      const cached = shotVideoCache.current.get(shotId);
      if (cached) {
        return cached;
      }
      const pending = (async () => {
        let videoManifestRequest = videoManifestCache.current;
        if (!videoManifestRequest) {
          const manifestRequest = loadStaticJson<VideoManifest>(
            videoManifestPath,
          ).then(validateVideoManifestData);
          const retryableManifestRequest = manifestRequest.catch(
            (loadError) => {
              if (
                videoManifestCache.current === retryableManifestRequest
              ) {
                videoManifestCache.current = null;
              }
              throw loadError;
            },
          );
          videoManifestCache.current = retryableManifestRequest;
          videoManifestRequest = retryableManifestRequest;
        }
        const videoManifest = await videoManifestRequest;
        const shotPath = requireSafeRelativePath(
          videoManifest.byShotPathTemplate.replace(
            "{shotId}",
            encodeURIComponent(shotId),
          ),
          { extension: /\.json$/i },
        );
        let catalogRequest = videoCatalogCache.current;
        if (!catalogRequest) {
          const loadCatalogRequest = loadStaticJson<unknown>(
            `${videoAssetBasePath}${videoManifest.catalogPath}`,
          ).then(validateVideoCatalogData);
          const retryableCatalogRequest = loadCatalogRequest.catch(
            (loadError) => {
              if (
                videoCatalogCache.current === retryableCatalogRequest
              ) {
                videoCatalogCache.current = null;
              }
              throw loadError;
            },
          );
          videoCatalogCache.current = retryableCatalogRequest;
          catalogRequest = retryableCatalogRequest;
        }
        const [catalog, references] = await Promise.all([
          catalogRequest,
          loadOptionalStaticJson<unknown>(
            `${videoAssetBasePath}${shotPath}`,
          ).then((value) =>
            value === null
              ? null
              : validateShotVideoReferencesData(value, shotId),
          ),
        ]);
        if (!references) {
          return null;
        }
        const videoIds = new Set(
          catalog.videos.map((entry) => entry.videoId),
        );
        if (
          references.videoReferences.some(
            (reference) => !videoIds.has(reference.videoId),
          )
        ) {
          throw videoDataError();
        }
        return { catalog, references };
      })();
      const request = pending.catch((loadError) => {
        if (shotVideoCache.current.get(shotId) === request) {
          shotVideoCache.current.delete(shotId);
        }
        throw loadError;
      });
      shotVideoCache.current.set(shotId, request);
      return request;
    },
    [
      manifest.video?.available,
      manifest.video?.manifestPath,
      videoAssetBasePath,
    ],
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
  const closeReference = useCallback(() => {
    setReferenceOpen(false);
    if (!compact && activeShotId) {
      queueMicrotask(() => {
        document.getElementById(activeShotId)?.focus();
      });
    }
  }, [activeShotId, compact]);

  if (error) {
    return <div role="alert">{error}</div>;
  }
  if (
    !mainManifest ||
    !sideManifest ||
    (!screenplay &&
      !screenplayError &&
      !hasLoadedScreenplay.current)
  ) {
    return <div className="loading">正在打开电影剧情档案…</div>;
  }

  const navigation = (
    <StoryNavigation
      mainDocument={
        screenplay && "storyline" in screenplay ? screenplay : null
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
          <Button
            ref={referenceTrigger}
            aria-label={
              referenceOpen && !compact
                ? "关闭剧情参考"
                : "打开剧情参考"
            }
            onClick={() => {
              if (referenceOpen && !compact) {
                closeReference();
              } else {
                setReferenceOpen(true);
              }
            }}
            variant="outline"
          >
            <BookOpenCheck aria-hidden="true" size={15} />
            <span className="tool-label">参考</span>
          </Button>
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
      <div
        className={`workspace cinematic-workspace ${
          referenceOpen ? "reference-open" : ""
        }`.trim()}
      >
        <div className="desktop-navigation">{navigation}</div>
        {route.kind === "audit" && audit ? (
          <>
            {audit.coverage.prologueChapters ? (
              <section
                aria-label="序幕覆盖指标"
                className="audit-metrics"
              >
                <article>
                  <span>序幕章节</span>
                  <strong>
                    {audit.coverage.prologueChapters}
                  </strong>
                </article>
              </section>
            ) : null}
            <AuditView audit={audit} />
          </>
        ) : screenplayError ? (
          <div className="loading" role="alert">
            {screenplayError}
          </div>
        ) : screenplay ? (
          <ScreenplayView
            activeShotId={activeShotId}
            document={screenplay}
            loadVideoReferences={
              manifest.video?.available
                ? loadShotVideoReferences
                : undefined
            }
            renderCitation={renderCitation}
            videoAssetBasePath={videoAssetBasePath}
          />
        ) : (
          <div
            aria-label="正在读取电影剧本…"
            aria-live="polite"
            className="loading"
            role="status"
          >
            正在读取电影剧本…
          </div>
        )}
        <div className="desktop-evidence" hidden={!referenceOpen}>
          {references}
        </div>
      </div>
      {compact ? (
        <Sheet
          closeLabel="关闭剧情参考"
          onOpenChange={(open) => {
            if (open) {
              setReferenceOpen(true);
            } else {
              setReferenceOpen(false);
            }
          }}
          onCloseAutoFocus={(event) => {
            if (activeShotId) {
              event.preventDefault();
              document.getElementById(activeShotId)?.focus();
            } else {
              event.preventDefault();
              referenceTrigger.current?.focus();
            }
          }}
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
