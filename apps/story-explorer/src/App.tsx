import { BookOpenCheck, Menu, Search, ShieldCheck } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { AuditView } from "./components/AuditView";
import { DownloadMenu } from "./components/DownloadMenu";
import { EvidencePanel } from "./components/EvidencePanel";
import { ScreenplayView } from "./components/ScreenplayView";
import { SearchDialog } from "./components/SearchDialog";
import { StoryNavigation } from "./components/StoryNavigation";
import { CinematicApp } from "./CinematicApp";
import { Button } from "./components/ui/Button";
import { Sheet } from "./components/ui/Sheet";
import { buildStoryHash, parseHashRoute, type AppRoute } from "./lib/routes";
import {
  validateManifest,
  validateManifestV2,
  validateStorylineDocument,
} from "./lib/artifactValidation";
import {
  loadOptionalStaticJson,
  loadStaticJson,
} from "./lib/staticData";
import type {
  AuditReport,
  EvidenceItem,
  Manifest,
  ManifestV2,
  ReleaseAttestation,
  SearchIndex,
  SearchIndexEntry,
  SourceQuest,
  StorylineDocument,
  StorylineManifestEntry,
} from "./types";

interface EvidenceSelection {
  questId: number;
  evidenceIds: string[];
  blockId?: string;
  returnAnchor?: string;
  appendixEntryId?: string;
}

function useViewportWidth() {
  const [width, setWidth] = useState(() => window.innerWidth);

  useEffect(() => {
    const update = () => setWidth(window.innerWidth);
    window.addEventListener("resize", update);
    return () => window.removeEventListener("resize", update);
  }, []);

  return width;
}

function LegacyApp() {
  const [manifest, setManifest] = useState<Manifest | null>(null);
  const [route, setRoute] = useState<AppRoute>(() =>
    parseHashRoute(window.location.hash),
  );
  const [activeEntry, setActiveEntry] =
    useState<StorylineManifestEntry | null>(null);
  const [story, setStory] = useState<StorylineDocument | null>(null);
  const [selection, setSelection] = useState<EvidenceSelection | null>(null);
  const [selectedQuest, setSelectedQuest] = useState<SourceQuest | null>(null);
  const [audit, setAudit] = useState<AuditReport | null>(null);
  const [auditStorylines, setAuditStorylines] = useState<
    StorylineDocument[] | null
  >(null);
  const [attestation, setAttestation] =
    useState<ReleaseAttestation | null>(null);
  const [searchOpen, setSearchOpen] = useState(route.kind === "search");
  const [navigationOpen, setNavigationOpen] = useState(false);
  const [evidenceOpen, setEvidenceOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const evidenceCache = useRef(new Map<number, SourceQuest>());
  const pendingReturnAnchor = useRef<string | null>(null);
  const screenplayScrollTop = useRef<number | null>(null);
  const evidenceTrigger = useRef<HTMLButtonElement | null>(null);
  const evidenceOpenSource = useRef<"topbar" | "citation" | null>(null);
  const viewportWidth = useViewportWidth();
  const compact = viewportWidth < 1280;

  const navigate = useCallback((hash: string) => {
    window.location.hash = hash;
    setRoute(parseHashRoute(hash));
  }, []);

  useEffect(() => {
    const onHashChange = () => setRoute(parseHashRoute(window.location.hash));
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  useEffect(() => {
    let cancelled = false;
    void loadStaticJson<unknown>("manifest.json")
      .then((loadedManifest) => {
        if (!cancelled) {
          setManifest(validateManifest(loadedManifest));
        }
      })
      .catch((loadError) => {
        if (!cancelled) {
          setError(
            loadError instanceof Error
              ? loadError.message
              : "无法读取剧情资料。",
          );
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const loadQuest = useCallback(async (questId: number) => {
    const cached = evidenceCache.current.get(questId);
    if (cached) {
      return cached;
    }
    const loaded = await loadStaticJson<SourceQuest>(
      `evidence/Q${questId}.json`,
    );
    evidenceCache.current.set(questId, loaded);
    return loaded;
  }, []);

  useEffect(() => {
    if (!manifest) {
      return;
    }

    let cancelled = false;

    if (route.kind === "audit") {
      setSearchOpen(false);
      void Promise.all([
        loadStaticJson<AuditReport>(manifest.artifacts.auditReportPath),
        loadOptionalStaticJson<ReleaseAttestation>(
          manifest.artifacts.releaseAttestationPath,
        ),
        Promise.all(
          manifest.storylines.map(async (entry) =>
            validateStorylineDocument(
              entry,
              await loadStaticJson<unknown>(entry.storyPath),
            ),
          ),
        ),
      ])
        .then(([loadedAudit, loadedAttestation, loadedStorylines]) => {
          if (!cancelled) {
            setAudit(loadedAudit);
            setAttestation(loadedAttestation);
            setAuditStorylines(loadedStorylines);
          }
        })
        .catch((loadError) => {
          if (!cancelled) {
            setError(
              loadError instanceof Error
                ? loadError.message
                : "无法读取审计资料。",
            );
          }
        });
      return () => {
        cancelled = true;
      };
    }

    const requestedStorylineId =
      route.kind === "story"
        ? route.storylineId
        : activeEntry?.storylineId ?? "4+19";
    const entry =
      manifest.storylines.find(
        (candidate) => candidate.storylineId === requestedStorylineId,
      ) ?? manifest.storylines[0];

    if (!entry) {
      setError("剧情清单中没有故事线。");
      return;
    }

    setActiveEntry(entry);
    setSearchOpen(route.kind === "search");

    void loadStaticJson<unknown>(entry.storyPath)
      .then(async (loadedStory) => {
        if (cancelled) {
          return;
        }
        const validatedStory = validateStorylineDocument(entry, loadedStory);
        setStory(validatedStory);

        if (route.kind === "story" && route.questId) {
          const restoredSelection: EvidenceSelection = {
            questId: route.questId,
            evidenceIds: route.evidenceIds,
            blockId: route.blockId,
            returnAnchor: route.returnAnchor,
            appendixEntryId: route.appendixEntryId,
          };
          setSelection(restoredSelection);
          const quest = await loadQuest(route.questId);
          if (!cancelled) {
            setSelectedQuest(quest);
            setEvidenceOpen(compact);
          }
        } else {
          setSelection(null);
          setSelectedQuest(null);
        }
      })
      .catch((loadError) => {
        if (!cancelled) {
          setError(
            loadError instanceof Error
              ? loadError.message
              : "无法读取故事线资料。",
          );
        }
      });

    return () => {
      cancelled = true;
    };
  }, [activeEntry?.storylineId, compact, loadQuest, manifest, route]);

  const openEvidence = useCallback(
    async (
      questId: number,
      evidenceIds: string[],
      blockId?: string,
      returnAnchor?: string,
      appendixEntryId?: string,
    ) => {
      if (!activeEntry) {
        return;
      }
      const nextSelection = {
        questId,
        evidenceIds,
        blockId,
        returnAnchor,
        appendixEntryId,
      };
      screenplayScrollTop.current =
        document.querySelector<HTMLElement>(".screenplay")?.scrollTop ?? null;
      evidenceOpenSource.current = "citation";
      setSelection(nextSelection);
      setSelectedQuest(await loadQuest(questId));
      setEvidenceOpen(compact);
      navigate(buildStoryHash(activeEntry.storylineId, nextSelection));
    },
    [activeEntry, compact, loadQuest, navigate],
  );

  const selectEvidence = useCallback(
    (item: EvidenceItem) => {
      if (!activeEntry || !selection) {
        return;
      }
      const nextSelection = {
        ...selection,
        questId: item.questId,
        evidenceIds: [item.evidenceId],
      };
      setSelection(nextSelection);
      navigate(buildStoryHash(activeEntry.storylineId, nextSelection));
    },
    [activeEntry, navigate, selection],
  );

  const restoreReadingPosition = useCallback((returnAnchor?: string) => {
    if (screenplayScrollTop.current !== null) {
      const screenplay = document.querySelector<HTMLElement>(".screenplay");
      if (screenplay) {
        screenplay.scrollTop = screenplayScrollTop.current;
      }
    }
    if (returnAnchor) {
      document.getElementById(returnAnchor)?.focus();
    }
  }, []);

  const returnToBlock = useCallback(() => {
    const returnAnchor = selection?.returnAnchor;
    if (activeEntry) {
      const hash = buildStoryHash(activeEntry.storylineId);
      window.history.replaceState(null, "", hash);
      setRoute(parseHashRoute(hash));
    }
    if (compact) {
      pendingReturnAnchor.current = returnAnchor ?? null;
      setEvidenceOpen(false);
      return;
    }
    restoreReadingPosition(returnAnchor);
    setSelection(null);
    setSelectedQuest(null);
  }, [activeEntry, compact, restoreReadingPosition, selection?.returnAnchor]);

  const loadSearchIndex = useCallback(() => {
    if (!manifest) {
      return Promise.reject(new Error("清单尚未加载。"));
    }
    return loadStaticJson<SearchIndex>(manifest.artifacts.searchIndexPath);
  }, [manifest]);

  const selectSearchResult = useCallback(
    async (result: SearchIndexEntry) => {
      setSearchOpen(false);
      if (result.kind === "screenplay") {
        navigate(
          buildStoryHash(result.storylineId, {
            blockId: result.blockId,
          }),
        );
        return;
      }

      if (result.kind === "appendix") {
        const entry = manifest?.storylines.find(
          (candidate) => candidate.storylineId === result.storylineId,
        );
        if (!entry) {
          return;
        }
        const targetStory =
          story?.storyline.storylineId === result.storylineId
            ? story
            : validateStorylineDocument(
                entry,
                await loadStaticJson<unknown>(entry.storyPath),
              );
        const appendixEntryId = targetStory.dispositions.find(
          (disposition) =>
            disposition.evidenceId === result.evidenceId &&
            disposition.destination === "appendix",
        )?.appendixEntryId;
        navigate(
          buildStoryHash(result.storylineId, {
            appendixEntryId,
          }),
        );
        return;
      }

      const returnAnchor =
        result.blockId && result.questId
          ? `citation-${result.blockId}-${result.questId}`
          : undefined;
      navigate(
        buildStoryHash(result.storylineId, {
          questId: result.questId,
          evidenceIds: result.evidenceId ? [result.evidenceId] : [],
          blockId: result.blockId,
          returnAnchor,
        }),
      );
    },
    [manifest, navigate, story],
  );

  if (error) {
    return <div role="alert">{error}</div>;
  }

  if (!manifest || (route.kind !== "audit" && (!story || !activeEntry))) {
    return <div className="loading">正在打开剧情档案…</div>;
  }

  if (route.kind === "audit" && (!audit || !auditStorylines)) {
    return <div className="loading">正在读取审计资料…</div>;
  }

  const activeStorylineId = activeEntry?.storylineId ?? "4+19";
  const navigation = (
    <StoryNavigation
      manifest={manifest}
      activeStorylineId={activeStorylineId}
      story={story}
      activeQuestId={selection?.questId}
      activeBlockId={
        route.kind === "story" ? route.blockId : selection?.blockId
      }
      activeEvidenceIds={selection?.evidenceIds ?? []}
      onSelectStoryline={(entry) => {
        setNavigationOpen(false);
        navigate(buildStoryHash(entry.storylineId));
      }}
      onSelectQuest={(questId) => {
        setNavigationOpen(false);
        void openEvidence(questId, []);
      }}
    />
  );
  const evidencePanel = (
    <EvidencePanel
      quest={selectedQuest}
      selectedEvidenceIds={selection?.evidenceIds ?? []}
      dispositions={story?.dispositions ?? []}
      onSelectEvidence={selectEvidence}
      onReturn={returnToBlock}
    />
  );

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="topbar-start">
          {compact ? (
            <Sheet
              title="故事线导航"
              open={navigationOpen}
              onOpenChange={setNavigationOpen}
              closeLabel="关闭故事线导航"
              side="left"
              trigger={
                <Button variant="outline" aria-label="打开故事线导航">
                  <Menu aria-hidden="true" size={16} />
                </Button>
              }
            >
              {navigation}
            </Sheet>
          ) : null}
          <div className="brand">
            阿克拉西亚 · 剧情档案
            <small>LOST ARK STORY EXPLORER</small>
          </div>
        </div>
        <div className="topbar-tools">
          <Button
            variant="outline"
            aria-label="搜索剧情档案"
            onClick={() => {
              setSearchOpen(true);
              navigate("#/search?q=");
            }}
          >
            <Search aria-hidden="true" size={15} />
            <span className="tool-label">搜索</span>
          </Button>
          {activeEntry ? (
            <DownloadMenu manifest={manifest} activeEntry={activeEntry} />
          ) : null}
          {compact ? (
            <Button
              ref={evidenceTrigger}
              variant="outline"
              aria-label="打开任务证据"
              onClick={() => {
                evidenceOpenSource.current = "topbar";
                setEvidenceOpen(true);
              }}
            >
              <BookOpenCheck aria-hidden="true" size={15} />
              <span className="tool-label">证据</span>
            </Button>
          ) : null}
          <Button
            variant="outline"
            aria-label="打开覆盖审计"
            onClick={() => navigate("#/audit")}
          >
            <ShieldCheck aria-hidden="true" size={15} />
            <span className="tool-label">
              覆盖率{" "}
              {manifest.totals.coveredMainQuests ===
              manifest.totals.totalMainQuests
                ? "100%"
                : "待审计"}
            </span>
          </Button>
        </div>
      </header>

      <div className="workspace">
        <div className="desktop-navigation">{navigation}</div>
        {route.kind === "audit" && audit ? (
          <AuditView
            manifest={manifest}
            audit={audit}
            attestation={attestation}
            storylines={auditStorylines ?? []}
          />
        ) : story ? (
          <ScreenplayView
            story={story}
            loadQuest={loadQuest}
            onOpenEvidence={openEvidence}
            activeBlockId={
              route.kind === "story" ? route.blockId : undefined
            }
            activeAppendixEntryId={
              route.kind === "story" ? route.appendixEntryId : undefined
            }
          />
        ) : null}
        <div className="desktop-evidence">{evidencePanel}</div>
      </div>

      {compact ? (
        <Sheet
          title="任务证据"
          open={evidenceOpen}
          onOpenChange={setEvidenceOpen}
          closeLabel="关闭任务证据"
          onCloseAutoFocus={(event) => {
            if (pendingReturnAnchor.current) {
              event.preventDefault();
              restoreReadingPosition(pendingReturnAnchor.current);
              pendingReturnAnchor.current = null;
            } else if (evidenceOpenSource.current === "topbar") {
              event.preventDefault();
              evidenceTrigger.current?.focus();
            } else if (selection?.returnAnchor) {
              event.preventDefault();
              restoreReadingPosition(selection.returnAnchor);
            }
            evidenceOpenSource.current = null;
          }}
        >
          <EvidencePanel
            quest={selectedQuest}
            selectedEvidenceIds={selection?.evidenceIds ?? []}
            dispositions={story?.dispositions ?? []}
            onSelectEvidence={selectEvidence}
            onReturn={returnToBlock}
            labelledAsAside={false}
          />
        </Sheet>
      ) : null}

      <SearchDialog
        open={searchOpen}
        manifest={manifest}
        initialQuery={route.kind === "search" ? route.query : ""}
        onOpenChange={(open) => {
          setSearchOpen(open);
          if (!open && route.kind === "search") {
            navigate(buildStoryHash(activeStorylineId));
          }
        }}
        loadIndex={loadSearchIndex}
        onSelect={selectSearchResult}
      />
    </div>
  );
}

export function App() {
  const [manifest, setManifest] = useState<Manifest | ManifestV2 | null>(
    null,
  );
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    void loadStaticJson<unknown>("manifest.json")
      .then((value) => {
        if (cancelled) {
          return;
        }
        const candidate = value as { schemaVersion?: number; main?: unknown };
        setManifest(
          candidate.schemaVersion === 2 && candidate.main
            ? validateManifestV2(value)
            : validateManifest(value),
        );
      })
      .catch((loadError) => {
        if (!cancelled) {
          setError(
            loadError instanceof Error
              ? loadError.message
              : "无法读取剧情资料。",
          );
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  if (error) {
    return <div role="alert">{error}</div>;
  }
  if (!manifest) {
    return <div className="loading">正在打开剧情档案…</div>;
  }
  if ("main" in manifest) {
    return <CinematicApp manifest={manifest} />;
  }
  return <LegacyApp />;
}
