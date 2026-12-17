# Story Explorer Main and Side UI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Migrate Story Explorer to main and side movie-screenplay documents with three reference tabs, natural ordering, searchable side stories, and browser-native deep links.

**Architecture:** Load a combined schema-v2 manifest, route main and side pages separately, and keep all selected source state in the URL. Reuse one screenplay renderer and one reference workspace for both content kinds while preserving mobile sheets and desktop columns.

**Tech Stack:** React 19, TypeScript 5.9, Vite 7, Radix UI, Vitest, Testing Library, Playwright.

---

## Signed commit protocol

Before every commit, inspect the effective Git identity and signing key with
the commands required by `AGENTS.md`. Use the Windows profile as `HOME`,
commit with `git commit -S`, and verify with `git verify-commit HEAD`.

## File map

- Modify `apps/story-explorer/src/types.ts`: schema-v2 main, side, cutscene, match, and route types.
- Modify `apps/story-explorer/src/lib/artifactValidation.ts`: exact v2 manifest/document validation.
- Modify `apps/story-explorer/src/lib/routes.ts`: main/side/source/supplement routes.
- Create `apps/story-explorer/src/lib/storyOrder.ts`: shared natural storyline comparator.
- Modify `apps/story-explorer/src/App.tsx`: load main, side, cutscene, and match shards.
- Replace `StoryNavigation.tsx` responsibilities with focused main/side navigation components.
- Modify `ScreenplayView.tsx`: scene/shot renderer.
- Replace `EvidencePanel.tsx` with a tabbed reference workspace.
- Modify `CitationChip.tsx`: real anchors.
- Extend search, download, audit, styles, fixtures, component tests, and E2E.

### Task 1: Add schema-v2 TypeScript contracts and validation

**Files:**
- Modify: `apps/story-explorer/src/types.ts`
- Modify: `apps/story-explorer/src/lib/artifactValidation.ts`
- Modify: `apps/story-explorer/src/__tests__/artifact-contract.test.ts`

- [ ] **Step 1: Write failing manifest and document tests**

Require:

```ts
const manifest: ManifestV2 = {
  schemaVersion: 2,
  main: { manifestPath: "main/manifest.json", storylineCount: 22 },
  side: { manifestPath: "side/manifest.json", storyCount: 3 },
  artifacts: {
    searchIndexPath: "search-index.json",
    auditReportPath: "audit-report.json",
  },
};
expect(validateManifestV2(manifest)).toEqual(manifest);
```

Add failures for a shot without provenance, an inferred character below 0.75,
`none-visible` with characters, a side story without summaries, and a match
without signals.

- [ ] **Step 2: Run contract tests**

```powershell
npm --prefix apps/story-explorer test -- --run src/__tests__/artifact-contract.test.ts
```

Expected: FAIL because schema-v2 contracts are absent.

- [ ] **Step 3: Implement types and exact validators**

Add:

```ts
export type StoryKind = "main" | "side";
export type ReferenceType = "quest" | "cutscene" | "supplement";
export type CharacterAssessment = "identified" | "unknown" | "none-visible";

export interface ScreenplayShot {
  shotId: string;
  sequence: number;
  characterAssessment: CharacterAssessment;
  characters: CharacterAttribution[];
  blocks: ScreenplayBlock[];
  provenance: {
    questEvidenceIds: string[];
    cutsceneEvidenceIds: string[];
  };
}
```

Define `MainStoryDocument`, `SideStoryDocument`, `CutsceneSource`,
`SideMainMatch`, `ManifestV2`, `MainManifest`, and `SideManifest`.

Implement `validateManifestV2`, `validateMainStoryDocument`,
`validateSideStoryDocument`, and `validateMatchShard`.

- [ ] **Step 4: Run type and contract tests**

```powershell
npm --prefix apps/story-explorer run typecheck
npm --prefix apps/story-explorer test -- --run src/__tests__/artifact-contract.test.ts
```

Expected: PASS.

- [ ] **Step 5: Commit contracts**

```powershell
git add apps/story-explorer/src/types.ts apps/story-explorer/src/lib/artifactValidation.ts apps/story-explorer/src/__tests__/artifact-contract.test.ts
git commit -S -m "feat: add main and side story UI contracts"
git verify-commit HEAD
```

### Task 2: Implement natural ordering and complete deep-link routes

**Files:**
- Create: `apps/story-explorer/src/lib/storyOrder.ts`
- Modify: `apps/story-explorer/src/lib/routes.ts`
- Modify: `apps/story-explorer/src/__tests__/routes.test.ts`

- [ ] **Step 1: Write failing route tests**

```ts
expect(
  ["10", "4+19", "1", "2", "4"].sort(compareStorylineIds),
).toEqual(["1", "2", "4", "4+19", "10"]);

const route = parseHashRoute(
  "#/side/S105103?refType=quest&refId=Q105103&item=Q105103%3Adialogue%3A0002&shot=shot-S105103-003",
);
expect(route).toEqual({
  kind: "side",
  sideStoryId: "S105103",
  reference: {
    type: "quest",
    refId: "Q105103",
    itemId: "Q105103:dialogue:0002",
  },
  shotId: "shot-S105103-003",
});
```

Add round-trip tests for main source links, supplement links, audit, and search.

- [ ] **Step 2: Run and verify failure**

```powershell
npm --prefix apps/story-explorer test -- --run src/__tests__/routes.test.ts
```

Expected: FAIL because route union and comparator are absent.

- [ ] **Step 3: Implement URL-only navigation state**

Expose:

```ts
export function compareStorylineIds(left: string, right: string): number;
export function buildMainHash(...): string;
export function buildSideHash(...): string;
export function parseHashRoute(hash: string): AppRoute;
```

Use `URLSearchParams`. Remove `returnAnchor`; stable `shot` is the return
target. Reject partial references lacking `refType`, `refId`, or `item`.

- [ ] **Step 4: Run route tests**

```powershell
npm --prefix apps/story-explorer test -- --run src/__tests__/routes.test.ts
```

Expected: PASS.

- [ ] **Step 5: Commit routes**

```powershell
git add apps/story-explorer/src/lib/storyOrder.ts apps/story-explorer/src/lib/routes.ts apps/story-explorer/src/__tests__/routes.test.ts
git commit -S -m "feat: add stable main and side deep links"
git verify-commit HEAD
```

### Task 3: Render movie scenes, shots, and character appearances

**Files:**
- Modify: `apps/story-explorer/src/components/ScreenplayView.tsx`
- Modify: `apps/story-explorer/src/__tests__/navigation-screenplay.test.tsx`
- Modify: `apps/story-explorer/src/styles.css`

- [ ] **Step 1: Write failing screenplay rendering tests**

```tsx
render(<ScreenplayView document={mainDocumentV2()} activeShotId="shot-1-001" />);
expect(screen.getByRole("heading", { name: "外景 · 罗格希尔 · 黄昏" })).toBeVisible();
expect(screen.getByTestId("shot-shot-1-001")).toHaveAttribute(
  "data-search-highlight",
  "true",
);
expect(screen.getByText("艾伦（推测，82%）")).toBeVisible();
expect(screen.queryByText(/任务覆盖/)).not.toBeInTheDocument();
```

Add a `none-visible` shot test and a side-document header test.

- [ ] **Step 2: Run and verify failure**

```powershell
npm --prefix apps/story-explorer test -- --run src/__tests__/navigation-screenplay.test.tsx
```

Expected: FAIL because the renderer expects old scene blocks.

- [ ] **Step 3: Implement shared shot rendering**

Change props to:

```ts
interface ScreenplayViewProps {
  document: MainStoryDocument | SideStoryDocument;
  activeShotId?: string;
  renderCitation: (reference: SourceReference) => ReactNode;
}
```

Render scene headings, shot numbers, character chips, blocks, and source
anchors. For side stories render short/full summaries and availability badges.

- [ ] **Step 4: Run component and type tests**

```powershell
npm --prefix apps/story-explorer run typecheck
npm --prefix apps/story-explorer test -- --run src/__tests__/navigation-screenplay.test.tsx
```

Expected: PASS.

- [ ] **Step 5: Commit screenplay UI**

```powershell
git add apps/story-explorer/src/components/ScreenplayView.tsx apps/story-explorer/src/__tests__/navigation-screenplay.test.tsx apps/story-explorer/src/styles.css
git commit -S -m "feat: render cinematic scenes and shots"
git verify-commit HEAD
```

### Task 4: Replace citation buttons with browser-native anchors

**Files:**
- Modify: `apps/story-explorer/src/components/CitationChip.tsx`
- Modify: `apps/story-explorer/src/__tests__/evidence-interactions.test.tsx`

- [ ] **Step 1: Write failing anchor behavior tests**

```tsx
render(
  <CitationChip
    href="#/story/1?refType=cutscene&refId=C1000104&item=C1000104%3Adialogue%3A0001&shot=shot-1-007"
    label="[过场 C1000104]"
    preview={previewFixture()}
  />,
);
const link = screen.getByRole("link", { name: "过场证据 C1000104" });
expect(link).toHaveAttribute("href", expect.stringContaining("refType=cutscene"));
```

Assert no `preventDefault` is required for normal click, Ctrl/Cmd-click remains
browser-native, and preview loading does not change the URL.

- [ ] **Step 2: Run and verify failure**

```powershell
npm --prefix apps/story-explorer test -- --run src/__tests__/evidence-interactions.test.tsx
```

Expected: FAIL because the component renders a button.

- [ ] **Step 3: Implement anchor citations**

Use:

```tsx
<a
  href={href}
  className="citation-chip"
  aria-label={ariaLabel}
  onMouseEnter={ensurePreview}
  onFocus={ensurePreview}
>
  {label}
</a>
```

Keep tooltip preview, but remove imperative `onOpen`.

- [ ] **Step 4: Run interaction tests**

```powershell
npm --prefix apps/story-explorer test -- --run src/__tests__/evidence-interactions.test.tsx
```

Expected: PASS.

- [ ] **Step 5: Commit real links**

```powershell
git add apps/story-explorer/src/components/CitationChip.tsx apps/story-explorer/src/__tests__/evidence-interactions.test.tsx
git commit -S -m "fix: use real source citation links"
git verify-commit HEAD
```

### Task 5: Build the three-tab reference workspace

**Files:**
- Create: `apps/story-explorer/src/components/ReferenceWorkspace.tsx`
- Create: `apps/story-explorer/src/components/QuestReferenceTab.tsx`
- Create: `apps/story-explorer/src/components/CutsceneReferenceTab.tsx`
- Create: `apps/story-explorer/src/components/SupplementReferenceTab.tsx`
- Delete: `apps/story-explorer/src/components/EvidencePanel.tsx`
- Modify: `apps/story-explorer/package.json`
- Modify: `apps/story-explorer/package-lock.json`
- Modify: `apps/story-explorer/src/__tests__/evidence-interactions.test.tsx`
- Modify: `apps/story-explorer/src/styles.css`

- [ ] **Step 1: Write failing tab and exact-item tests**

```tsx
render(
  <ReferenceWorkspace
    activeReference={{
      type: "cutscene",
      refId: "C1000104",
      itemId: "C1000104:dialogue:0003",
    }}
    questIndex={questIndexFixture()}
    cutsceneIndex={cutsceneIndexFixture()}
    supplements={supplementFixture()}
  />,
);
expect(screen.getByRole("tab", { name: "过场参考" })).toHaveAttribute(
  "aria-selected",
  "true",
);
expect(screen.getByTestId("reference-C1000104:dialogue:0003")).toBeVisible();
```

Add tests for no-selection full indexes, supplement match explanations, and
return links to stable shots.

- [ ] **Step 2: Run and verify failure**

```powershell
npm --prefix apps/story-explorer test -- --run src/__tests__/evidence-interactions.test.tsx
```

Expected: FAIL because the workspace is missing.

- [ ] **Step 3: Implement focused tabs**

Install and lock the tabs dependency:

```powershell
npm --prefix apps/story-explorer install @radix-ui/react-tabs
```

Use Radix Tabs with exact values:

```ts
type ReferenceTab = "quest" | "cutscene" | "supplement";
```

`QuestReferenceTab` shows original/normalized text and disposition.
`CutsceneReferenceTab` shows relation signals, dialogue order, actors, and
optional shot data. `SupplementReferenceTab` shows level, type, placement,
explanation, restrictions, and a real link to the side screenplay.

- [ ] **Step 4: Run reference tests**

```powershell
npm --prefix apps/story-explorer test -- --run src/__tests__/evidence-interactions.test.tsx
```

Expected: PASS.

- [ ] **Step 5: Commit the workspace**

```powershell
git add apps/story-explorer/package.json apps/story-explorer/package-lock.json apps/story-explorer/src/components/ReferenceWorkspace.tsx apps/story-explorer/src/components/QuestReferenceTab.tsx apps/story-explorer/src/components/CutsceneReferenceTab.tsx apps/story-explorer/src/components/SupplementReferenceTab.tsx apps/story-explorer/src/components/EvidencePanel.tsx apps/story-explorer/src/__tests__/evidence-interactions.test.tsx apps/story-explorer/src/styles.css
git commit -S -m "feat: add quest cutscene and supplement references"
git verify-commit HEAD
```

### Task 6: Add main/side navigation and scalable side discovery

**Files:**
- Create: `apps/story-explorer/src/components/MainNavigation.tsx`
- Create: `apps/story-explorer/src/components/SideNavigation.tsx`
- Modify: `apps/story-explorer/src/components/StoryNavigation.tsx`
- Modify: `apps/story-explorer/src/__tests__/navigation-screenplay.test.tsx`
- Modify: `apps/story-explorer/src/styles.css`

- [ ] **Step 1: Write failing navigation tests**

```tsx
render(<StoryNavigation manifest={manifestV2()} route={mainRoute("1")} />);
const links = screen.getAllByTestId("main-storyline-link");
expect(links[0]).toHaveTextContent(/^1/);
expect(links.find((link) => link.textContent?.startsWith("10"))).toBeDefined();

await user.click(screen.getByRole("tab", { name: "支线" }));
await user.type(screen.getByRole("searchbox", { name: "筛选支线" }), "艾伦");
expect(screen.getByText("名叫艾伦的圣疗师")).toBeVisible();
```

Add region, category, and matched-main filters.

- [ ] **Step 2: Run and verify failure**

```powershell
npm --prefix apps/story-explorer test -- --run src/__tests__/navigation-screenplay.test.tsx
```

Expected: FAIL because side navigation is missing and main order is manifest order.

- [ ] **Step 3: Implement focused navigation**

`MainNavigation` sorts with `compareStorylineIds` and lists scenes, not quests.
`SideNavigation` loads the side manifest, filters in memory, and renders a
windowed page of 100 results with “加载更多”; do not add a new virtualization
dependency.

- [ ] **Step 4: Run navigation tests**

```powershell
npm --prefix apps/story-explorer test -- --run src/__tests__/navigation-screenplay.test.tsx
```

Expected: PASS.

- [ ] **Step 5: Commit navigation**

```powershell
git add apps/story-explorer/src/components/MainNavigation.tsx apps/story-explorer/src/components/SideNavigation.tsx apps/story-explorer/src/components/StoryNavigation.tsx apps/story-explorer/src/__tests__/navigation-screenplay.test.tsx apps/story-explorer/src/styles.css
git commit -S -m "feat: navigate main and side screenplays"
git verify-commit HEAD
```

### Task 7: Integrate v2 loading and URL restoration in App

**Files:**
- Modify: `apps/story-explorer/src/App.tsx`
- Modify: `apps/story-explorer/src/lib/staticData.ts`
- Modify: `apps/story-explorer/src/__tests__/App.smoke.test.tsx`
- Modify: `apps/story-explorer/src/__tests__/responsive-drawers.test.tsx`

- [ ] **Step 1: Write failing route restoration tests**

Start the app at:

```text
#/side/S105103?refType=quest&refId=Q105103&item=Q105103:dialogue:0002&shot=shot-S105103-003
```

Assert it loads the side document, highlights the shot, opens the reference
workspace to the quest tab, and scrolls the exact item.

Add desktop and mobile tests for main supplement links.

- [ ] **Step 2: Run and verify failure**

```powershell
npm --prefix apps/story-explorer test -- --run src/__tests__/App.smoke.test.tsx src/__tests__/responsive-drawers.test.tsx
```

Expected: FAIL because App only loads v1 storylines and quest evidence.

- [ ] **Step 3: Implement shard caches and route-driven state**

Add caches for:

```ts
Map<string, MainStoryDocument>
Map<string, SideStoryDocument>
Map<number, SourceQuest>
Map<string, CutsceneSource>
Map<string, SideMainMatch[]>
```

Derive active content and selected reference only from `route`. Use effects
only for loading and scrolling; do not duplicate route state in a second
selection object.

- [ ] **Step 4: Run app tests and typecheck**

```powershell
npm --prefix apps/story-explorer run typecheck
npm --prefix apps/story-explorer test -- --run src/__tests__/App.smoke.test.tsx src/__tests__/responsive-drawers.test.tsx
```

Expected: PASS.

- [ ] **Step 5: Commit App migration**

```powershell
git add apps/story-explorer/src/App.tsx apps/story-explorer/src/lib/staticData.ts apps/story-explorer/src/__tests__/App.smoke.test.tsx apps/story-explorer/src/__tests__/responsive-drawers.test.tsx
git commit -S -m "feat: load route-driven main and side stories"
git verify-commit HEAD
```

### Task 8: Extend search, downloads, audit, fixtures, and E2E

**Files:**
- Modify: `apps/story-explorer/src/components/SearchDialog.tsx`
- Modify: `apps/story-explorer/src/components/DownloadMenu.tsx`
- Modify: `apps/story-explorer/src/components/AuditView.tsx`
- Modify: `apps/story-explorer/tests/fixtures/generate-e2e-fixture.mjs`
- Modify: `apps/story-explorer/tests/e2e/story-explorer.spec.ts`
- Modify: `apps/story-explorer/tests/e2e/real-artifacts.spec.ts`
- Modify: `apps/story-explorer/tests/e2e/assert-real-artifacts.mjs`
- Modify: `apps/story-explorer/src/__tests__/search-download-audit.test.tsx`

- [ ] **Step 1: Write failing component and E2E expectations**

Require search result kinds:

```ts
type SearchKind =
  | "main-screenplay"
  | "side-screenplay"
  | "quest-evidence"
  | "cutscene-evidence"
  | "supplement";
```

E2E must:

1. open storyline 1 before storyline 10;
2. open a side supplement from a main shot;
3. read the side movie screenplay;
4. open an exact cutscene citation in a new page;
5. reload and retain tab/item/shot state;
6. follow the return link to the main shot.

- [ ] **Step 2: Run and verify failure**

```powershell
npm --prefix apps/story-explorer test -- --run src/__tests__/search-download-audit.test.tsx
npm --prefix apps/story-explorer run test:e2e:fixtures:root
```

Expected: FAIL on missing side/search/deep-link behavior.

- [ ] **Step 3: Implement search/download/audit support**

Group search by main/side and result kind. Downloads include active main or side
JSON/Markdown plus full main and side bundles. Audit view displays 4,006-task
classification, main coverage, narrative side coverage, cutscenes, characters,
and match levels.

Regenerate fixtures with one main story, one side story, one confirmed
cutscene, and one high supplement match.

- [ ] **Step 4: Run all frontend tests**

```powershell
npm --prefix apps/story-explorer run typecheck
npm --prefix apps/story-explorer test -- --run
npm --prefix apps/story-explorer run build:e2e:fixtures:root
npm --prefix apps/story-explorer run test:e2e:fixtures:root
```

Expected: all PASS.

- [ ] **Step 5: Commit frontend completion**

```powershell
git add apps/story-explorer/src/components/SearchDialog.tsx apps/story-explorer/src/components/DownloadMenu.tsx apps/story-explorer/src/components/AuditView.tsx apps/story-explorer/tests/fixtures/generate-e2e-fixture.mjs apps/story-explorer/tests/e2e/story-explorer.spec.ts apps/story-explorer/tests/e2e/real-artifacts.spec.ts apps/story-explorer/tests/e2e/assert-real-artifacts.mjs apps/story-explorer/src/__tests__/search-download-audit.test.tsx
git commit -S -m "feat: complete main and side story explorer UI"
git verify-commit HEAD
```

## Plan 4 completion gate

Run:

```powershell
npm --prefix apps/story-explorer run typecheck
npm --prefix apps/story-explorer test -- --run
npm --prefix apps/story-explorer run build
npm --prefix apps/story-explorer run test:e2e
```

Required evidence:

- Storyline 1 is displayed before 10.
- Main and side movie screenplays render scenes and shots.
- Quest, cutscene, and supplement references use separate tabs.
- Every citation is a real anchor with a copyable URL.
- Reload/new-tab/browser-history restore exact content, shot, tab, and item.
- Side supplement links do not expand or rewrite main screenplay text.
- Large side navigation remains responsive.
- Component, type, build, and production-artifact E2E tests pass.
