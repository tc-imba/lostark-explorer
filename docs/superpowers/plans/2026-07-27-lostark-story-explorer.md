# Lost Ark Story Explorer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver a one-command, locally generated static Story Explorer containing all 631 inferred-main quests grouped into 22 audited storyline pages.

**Architecture:** A Python 3.11 standard-library generator reads the verified quest export, builds deterministic evidence and screenplay scaffolding, calls the configured `gpt-5.6-sol` Responses endpoint once per storyline for editorial metadata, validates every citation/disposition, and atomically promotes public artifacts. A Vite + React + TypeScript application reads those static artifacts and provides storyline navigation, screenplay reading, evidence inspection, search, downloads, and audit views.

**Tech Stack:** Python 3.11 (`tomllib`, `urllib`, `unittest`), Node 26, npm 11, Vite, React, TypeScript, shadcn-style Radix components, Vitest, React Testing Library, Playwright.

---

## File map

- Create `package.json`: root one-run commands.
- Modify `.gitignore`: private cache/work/auth exclusions.
- Create `tools/story_generation/`: Python generator, schemas, validators, API client, CLI, and tests.
- Create `apps/story-explorer/`: Vite React application, public generated data, component tests, and E2E tests.
- Create `.github/workflows/story-explorer-pages.yml`: validate/build/deploy static artifacts without credentials or model calls.
- Modify `README.md`: local generation, validation, preview, and credential-boundary documentation.

### Task 1: Lock grouping, ordering, and evidence normalization

**Files:**
- Create `tools/story_generation/tests/test_corpus.py`
- Create `tools/story_generation/corpus.py`
- Create `tools/story_generation/__init__.py`

- [ ] Write failing tests asserting 631 selected quests, 22 sorted complete arc combinations, 16 pilot quests, the exact `4+19` chain, stable evidence IDs, and preservation of premise/plot/script/choice/visual/outcome units.
- [ ] Run `py -3 -m unittest tools.story_generation.tests.test_corpus -v` and confirm RED because the module is absent.
- [ ] Implement JSON loading, inferred-main selection, complete-combination grouping, unique-chain ordering with numeric fallback, and deterministic evidence normalization.
- [ ] Re-run the focused test and confirm GREEN.

### Task 2: Lock screenplay and audit contracts

**Files:**
- Create `tools/story_generation/tests/test_validation.py`
- Create `tools/story_generation/contracts.py`
- Create `tools/story_generation/validation.py`

- [ ] Write failing fixtures for invalid quest/evidence references, uncited substantive blocks, unmarked adaptations, missing dispositions, quest-without-scene, and invalid known/inferred/unknown character attribution.
- [ ] Run `py -3 -m unittest tools.story_generation.tests.test_validation -v` and confirm RED.
- [ ] Implement typed dictionary contracts and deterministic validators that compute candidate coverage and fail unless every evidence unit has exactly one screenplay/appendix disposition.
- [ ] Add a passing fixture with adapted connective blocks and unknown speakers.
- [ ] Re-run the focused suite and confirm GREEN.

### Task 3: Build the deterministic screenplay scaffold

**Files:**
- Create `tools/story_generation/tests/test_screenplay.py`
- Create `tools/story_generation/screenplay.py`

- [ ] Write failing tests proving every quest receives at least one scene and every evidence unit becomes a cited action/dialogue/choice/visual/result block or appendix entry.
- [ ] Run `py -3 -m unittest tools.story_generation.tests.test_screenplay -v` and confirm RED.
- [ ] Implement one scene per quest, source-faithful block conversion, visible `[Q<id>]` quest references in exported text, unknown-speaker fallback, and deterministic dispositions.
- [ ] Re-run and confirm GREEN.

### Task 4: Implement secure Responses API metadata generation

**Files:**
- Create `tools/story_generation/tests/test_client.py`
- Create `tools/story_generation/client.py`
- Create `tools/story_generation/prompts.py`

- [ ] Write failing tests for credential precedence: explicit `API_URL` plus auth `KEY`, otherwise active Codex provider `base_url` plus `OPENAI_API_KEY`; partial/conflicting configuration fails closed.
- [ ] Add failing tests for HTTPS/loopback rules, `--allow-remote-proxy`, Responses-only `wire_api`, base-path preservation, redirect rejection, response text extraction, redaction, timeout, and two repair retries.
- [ ] Run `py -3 -m unittest tools.story_generation.tests.test_client -v` and confirm RED.
- [ ] Implement the client with `tomllib`, `urllib.request`, in-memory secrets, `store:false`, bounded retries, JSON extraction, and no secret-bearing exceptions/logs.
- [ ] Re-run and confirm GREEN, then run a tiny configured endpoint probe returning `OK`.

### Task 5: Implement incremental cache, exports, and final attestation

**Files:**
- Create `tools/story_generation/tests/test_pipeline.py`
- Create `tools/story_generation/cache.py`
- Create `tools/story_generation/export.py`
- Create `tools/story_generation/pipeline.py`
- Create `tools/story_generation/cli.py`

- [ ] Write failing tests for digest-based cache reuse/invalidation, pilot-first sequencing, all-22 generation, repair failure, staging isolation, Markdown/JSON parity, secret scanning, and atomic promotion.
- [ ] Run `py -3 -m unittest tools.story_generation.tests.test_pipeline -v` and confirm RED.
- [ ] Implement `pilot`, `generate`, `validate`, and `auto` modes. The content gate produces a non-publishable candidate audit; final attestation sets `publishable:true` only after tests, E2E, build, and secret scan succeed.
- [ ] Implement model metadata limited to storyline title, cited synopsis facts, scene headings, ordering notes, and character-inference proposals; deterministic source blocks remain authoritative for complete coverage.
- [ ] Re-run and confirm GREEN.

### Task 6: Scaffold the static React application

**Files:**
- Create `apps/story-explorer/package.json`
- Create `apps/story-explorer/package-lock.json`
- Create `apps/story-explorer/index.html`
- Create `apps/story-explorer/tsconfig.json`
- Create `apps/story-explorer/vite.config.ts`
- Create `apps/story-explorer/src/main.tsx`
- Create `apps/story-explorer/src/App.tsx`
- Create `apps/story-explorer/src/styles.css`
- Create `apps/story-explorer/src/types.ts`

- [ ] Add a failing Vitest smoke test that expects manifest loading and the three-region shell.
- [ ] Run `npm --prefix apps/story-explorer test -- --run` and confirm RED.
- [ ] Implement the Vite shell, hash routing, static artifact loader, typography, and responsive desktop/tablet/mobile layout based on the approved prototype.
- [ ] Re-run and confirm GREEN.

### Task 7: Implement navigation, screenplay, evidence, search, and audit UI

**Files:**
- Create `apps/story-explorer/src/components/StoryNavigation.tsx`
- Create `apps/story-explorer/src/components/ScreenplayView.tsx`
- Create `apps/story-explorer/src/components/EvidencePanel.tsx`
- Create `apps/story-explorer/src/components/CitationChip.tsx`
- Create `apps/story-explorer/src/components/SearchDialog.tsx`
- Create `apps/story-explorer/src/components/AuditView.tsx`
- Create `apps/story-explorer/src/components/DownloadMenu.tsx`
- Create `apps/story-explorer/src/components/ui/*`
- Create `apps/story-explorer/src/__tests__/*.test.tsx`

- [ ] Write failing component tests for storyline selection, all block types, adaptation/confidence labels, citation hover/focus/click, exact evidence navigation, return-to-block, search, downloads, audit metrics, mobile drawers, and focus restoration.
- [ ] Run `npm --prefix apps/story-explorer test -- --run` and confirm RED.
- [ ] Implement the components using accessible Radix/shadcn-style primitives and text-only rendering of source/model content.
- [ ] Re-run component tests and confirm GREEN.

### Task 8: Add root auto mode and repository safety

**Files:**
- Create `package.json`
- Modify `.gitignore`
- Create `tools/story_generation/tests/test_secret_scan.py`
- Modify `README.md`

- [ ] Write failing tests ensuring loaded secrets, authorization headers, endpoint values, auth contents, prompts, caches, and private work files cannot appear under `apps/story-explorer/public`, `dist`, or publish logs.
- [ ] Run the focused Python test and confirm RED.
- [ ] Add `auth.json`, `.story-cache/`, `.story-work/`, raw response files, and local run reports to `.gitignore`.
- [ ] Add root scripts `story:pilot`, `story:generate`, `story:validate`, and `story:auto`; document explicit credentials and safe Codex fallback.
- [ ] Re-run the focused test and confirm GREEN.

### Task 9: Add production and browser verification

**Files:**
- Create `apps/story-explorer/playwright.config.ts`
- Create `apps/story-explorer/tests/e2e/story-explorer.spec.ts`
- Create `.github/workflows/story-explorer-pages.yml`

- [ ] Write E2E tests for all 22 routes, 631 quest coverage, citation navigation, direct evidence URLs, search, mobile drawers, downloads, audit success, and absence of non-static/API browser requests.
- [ ] Run `npm --prefix apps/story-explorer run test:e2e` and confirm RED before implementation/configuration is complete.
- [ ] Implement production preview configuration and Pages workflow validation/build/deploy with no model call or secret.
- [ ] Re-run E2E and confirm GREEN.

### Task 10: Generate all storylines in one run and complete the final audit

**Files:**
- Generate `apps/story-explorer/public/story-data/**`
- Generate `apps/story-explorer/dist/**`

- [ ] Run the one-command automatic pipeline against `C:\Users\ADMIN\AppData\Local\Temp\claude-agent-tmp\lostark-quests-verified.json`, using the approved explicit credential contract or the safe Codex fallback with `--allow-remote-proxy`.
- [ ] Confirm the pilot completes first, then all remaining 21 storylines in the same run.
- [ ] Run all Python unit tests, frontend unit/component tests, Playwright E2E, TypeScript checking, production build, JSON schema validation, and secret scans.
- [ ] Audit authoritative outputs: exactly 631 unique quests, exactly 22 storylines, pilot 16 quests in the verified chain, all 17,397 canonical evidence rows individually disposed, every quest in a scene, 100% coverage, and zero invalid references/uncited blocks/unmarked adaptations/omissions/invalid character inferences.
- [ ] Confirm final `audit-report.json` remains `publishable:false`, while only the matching post-check `release-attestation.json` has `publishable:true`, and that no credential/provider/private-cache material exists in generated assets or `dist`.

## Self-review

- Spec coverage: all product, generation, evidence, credential, validation, UI, testing, and Pages requirements have implementation tasks.
- Placeholder scan: no deferred/TBD implementation steps remain.
- Type consistency: the Python generator owns canonical public contracts; the TypeScript application consumes those exact contracts.
- Delivery constraint: the plan creates no commit, push, merge, or deployment action.
