# All Main and Side Cinematic Story Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver the complete 4,006-quest Story Explorer: 22 main movie screenplays, every narrative side-story screenplay, explainable side-main supplement recommendations, and fully audited static web artifacts.

**Architecture:** Execute five independently testable plans in dependency order. Each phase produces a durable artifact and verification gate consumed by the next phase; no phase may bypass an earlier source, content, or release audit.

**Tech Stack:** .NET 8 quest export, Python 3.11 parsing/generation, OpenAI Responses-compatible existing client, React 19/TypeScript/Vite, Vitest, Playwright, GitHub Actions.

---

All repository commits made while executing these plans must follow the
identity inspection, Windows `HOME`, cryptographic signing, and signature
verification requirements in `AGENTS.md`.

## Execution order

### Task 1: Build the cinematic source foundation

**Plan:** `docs/superpowers/plans/2026-07-28-cinematic-source-foundation.md`

- [ ] Execute every task and signed commit in the source-foundation plan.
- [ ] Run its completion gate.
- [ ] Record the source digest and verify:

```text
quests=4006
main=631
nonMain=3375
```

- [ ] Confirm `Q201004` shared scene conditions do not mass-confirm unrelated
  profession prologues.
- [ ] Confirm the CN character catalog resolves `艾伦`.

Output required for Task 2:

```text
.story-work/story-sources.json
```

### Task 2: Generate all main movie screenplays

**Plan:** `docs/superpowers/plans/2026-07-28-main-cinematic-generation.md`

- [ ] Execute every task and signed commit in the main-generation plan.
- [ ] Run its completion gate against the exact source digest from Task 1.
- [ ] Verify exactly 22 naturally sorted main documents and 631 unique quests.
- [ ] Verify every scene has shots and every shot has provenance plus character
  analysis.
- [ ] Verify gameplay instructions and unconfirmed cutscenes are absent.

Output required for Task 3:

```text
.story-work/main-candidate/
```

### Task 3: Generate and match all side stories

**Plan:** `docs/superpowers/plans/2026-07-28-side-story-generation-matching.md`

- [ ] Execute every task and signed commit in the side-generation plan.
- [ ] Run its completion gate using Task 1 sources and immutable Task 2 main
  documents.
- [ ] Verify 3,375/3,375 non-main classifications.
- [ ] Verify every narrative quest has a cited summary.
- [ ] Verify every narrative side story has a complete movie screenplay.
- [ ] Verify default recommendations are only `confirmed` or `high`.
- [ ] Verify main document digests are unchanged after matching.

Output required for Task 4:

```text
.story-work/full-candidate/
```

### Task 4: Migrate the Story Explorer UI

**Plan:** `docs/superpowers/plans/2026-07-28-story-explorer-main-side-ui.md`

- [ ] Execute every task and signed commit in the UI plan.
- [ ] Run its completion gate against the Task 3 candidate.
- [ ] Verify storyline 1 renders before 10.
- [ ] Verify main and side screenplay routes.
- [ ] Verify quest, cutscene, and side-supplement reference tabs.
- [ ] Verify links survive copy, reload, new tabs, and browser history.

Output required for Task 5:

```text
apps/story-explorer frontend capable of reading schema-v2 artifacts
```

## Specification coverage matrix

| Approved specification area | Implementing plan |
| --- | --- |
| 4,006-task source baseline and complete dispositions | Plan 1, Plan 5 |
| Typed quest dependencies and side-story chain authority | Plan 1, Plan 3 |
| Cutscene confirmation, Chinese dialogue, and optional shot data | Plan 1 |
| CN character names and per-shot character analysis | Plan 1, Plan 2, Plan 3 |
| All 22 main movie screenplays | Plan 2 |
| All narrative side summaries and movie screenplays | Plan 3 |
| Explainable side-main supplement recommendations only | Plan 3 |
| Natural numeric ordering and main/side web navigation | Plan 4 |
| Quest, cutscene, and supplement reference tabs | Plan 4 |
| Copyable/reloadable/new-tab deep links | Plan 4 |
| Full audit, cache, secret scan, build, E2E, and atomic release | Plan 5 |

### Task 5: Run full audit and publish exact artifacts

**Plan:** `docs/superpowers/plans/2026-07-28-full-corpus-audit-release.md`

- [ ] Execute every task and signed commit in the audit/release plan.
- [ ] Run the real full-data `story:auto-full` command.
- [ ] Verify all parser, generator, frontend, build, E2E, secret, digest, and
  promotion gates.
- [ ] Inspect the unified audit requirement by requirement.
- [ ] Commit only the validated public artifacts and documentation.
- [ ] Verify the final signed commit before any push.

## Program completion audit

Do not report the goal complete until authoritative current-state evidence
proves all of the following:

1. The root manifest uses schema version 2.
2. All 4,006 quests have classification and disposition records.
3. All 631 main quests appear exactly once across 22 main movie screenplays.
4. Every narrative non-main quest has a cited summary.
5. Every narrative side story, variant, or standalone has a movie screenplay.
6. Every confirmed cutscene has a disposition and Chinese dialogue where the
   source contains dialogue keys.
7. No unconfirmed/conflicting cutscene enters screenplay.
8. Every shot has source provenance and character analysis.
9. All displayed character names use the CN catalog.
10. Main and side screenplay blocks contain no gameplay instructions.
11. Every default side supplement has structural evidence, placement, and an
    explanation.
12. Side matching does not alter main screenplay bytes.
13. Every task, cutscene, side story, match, and shot link resolves after
    reload.
14. Unit, component, type, build, production E2E, real-artifact, secret-scan,
    digest, and atomic-promotion gates all pass.
15. The release attestation verifies the exact public and dist trees.
