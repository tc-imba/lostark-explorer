# Prologue and Video Generation Dataset Design

**Date:** 2026-07-30

**Status:** Approved in conversation; awaiting written-spec review

## Goal

Build a multimodal Lost Ark narrative dataset designed for movie screenplay
development and future video-generation models.

The dataset must:

- add `0 序幕：遗忘之地` before the 22 canonical main storylines;
- begin the prologue with `Q101901 命运的十字路口`;
- repair chronology errors across all 22 main storylines;
- align screenplay shots with completed gameplay recordings;
- retain exact provenance for game data and video timecodes;
- exclude gameplay instructions, creator commentary, menus, repeated travel,
  and other non-narrative material from the visible screenplay;
- emit model-friendly records containing narrative, visual, character,
  continuity, timing, and generation-prompt fields.

## Scope decomposition

The work has two connected pipelines.

### Narrative chronology pipeline

This pipeline builds chapter 0 and repairs the 22 canonical main storylines.
It remains publishable without video coverage.

### Video evidence pipeline

This pipeline indexes externally stored recordings, identifies narrative
segments, aligns them with screenplay shots, and exports video-generation
samples. Missing video does not block the narrative pipeline.

The pipelines share stable narrative event IDs, shot IDs, character IDs,
quest evidence IDs, and cutscene evidence IDs.

## Canonical chapter model

The web application displays 23 ordered chapter entries:

1. `0 序幕：遗忘之地`
2. the existing 22 canonical main storylines in natural numeric order

Chapter 0 is not a `QuestMainGroup` storyline and does not change the locked
canonical coverage of 631 main quests and 22 main storylines.

Audits report both:

- `prologueChapters: 1 / 1`;
- `mainStorylines: 22 / 22`;
- `mainQuests: 631 / 631`.

Chapter 0 has its own quest and evidence coverage. Its opening source is
`Q101901 命运的十字路口`. It continues through the Beatrice encounter,
the light passage, and the entry into the opening pilgrimage sequence. Its
final transition connects explicitly to the roadside meeting and attack that
opens storyline 1.

## Event-level chronology

A quest is not treated as one indivisible scene. Each narrative evidence unit
becomes an event candidate with one temporal role:

- `preamble`: context that occurs before the current playable objective;
- `present`: an event occurring at the current dramatic moment;
- `retrospective`: a source description of an event that has just occurred;
- `transition`: movement through time or space;
- `conflicting`: source material that contradicts stronger chronology
  evidence.

Each event records:

- stable event ID;
- owning chapter and wrapper quest;
- quest, cutscene, trigger, and video evidence IDs;
- temporal role;
- location and time hints;
- characters and confidence;
- chronology confidence;
- chronology reasons;
- preceding and following event constraints;
- source disposition.

## Chronology evidence priority

When sources disagree, chronology uses the following priority:

1. reviewed video playback order;
2. confirmed cutscene, trigger, and dungeon-stage order;
3. quest stage order;
4. typed prerequisite and successor relationships;
5. explicit temporal language in summaries and dialogue;
6. canonical main-group order;
7. an audited manual chronology override.

Shared wrapper quests and shared zones are corroborating signals only. They
can never independently establish a continuous transition.

## Context-summary handling

Source text can be authentic while being inappropriate for its current
generated position. Summary and objective evidence are therefore evaluated
separately.

- If the correct position is supported, move the evidence to that event.
- If it is clearly background but cannot be positioned precisely, adapt it
  into a cited prologue or chapter transition.
- If it conflicts with stronger evidence, remove it from the visible
  screenplay and preserve it as collapsed reference evidence with a
  `source-chronology-conflict` disposition.

For `Q201001` specifically:

- `que.201001.summary` is preamble material linked to the Beatrice/light
  transition;
- its pilgrimage, attack, and Armen interaction objectives are present-time
  events;
- the preamble must not create an interior cathedral scene after the roadside
  attack;
- the mainland-China character name remains `艾伦`, never `阿曼`.

## Screenplay assembly

Events are merged into movie scenes based on dramatic location, time,
characters, and cause-and-effect. A source quest boundary does not
automatically create a scene boundary.

Every scene contains:

- an interior/exterior heading;
- at least one filmable action block;
- dialogue with a speaker when support is sufficient;
- conservatively inferred visible characters;
- a classified transition from the preceding scene;
- collapsed source and video references.

Transition statuses remain:

- `continuous`;
- `inferred`;
- `discontinuous`.

A transition is `continuous` only when location, time, character state, and
cause-and-effect are compatible. Inferred transitions require cited evidence.
Discontinuous transitions require a visible `剧情断点` block.

## Video source policy

The initial recording root is:

`D:\lostark-videos\传奇冒险家大摩羯\方舟\`

The source videos remain external, read-only assets. The repository stores
metadata, hashes, sampled reference frames, extracted text, and alignment
records, but does not copy complete videos.

Only stable completed `.mp4` files are processed. Growing files and temporary
formats such as `.m4s` are skipped until finalized.

Accepted narrative video evidence:

- game subtitles and spoken dialogue;
- cutscene and quest playback order;
- character entrances and exits;
- actions, expressions, movement, and staging;
- location and time changes;
- plot-relevant combat outcomes;
- camera and environmental-audio observations useful for later production.

Excluded from screenplay evidence:

- uploader narration;
- intros, outros, advertisements, and overlays;
- danmaku and unrelated watermarks;
- menus, HUD instructions, inventory work, and configuration;
- routine travel and repeated combat with no narrative consequence.

Excluded material may remain in the video catalog as a skipped segment.

## Video processing pipeline

### Discovery

Scan the configured root and create a deterministic media inventory. For each
completed file record:

- stable video ID;
- relative path;
- filename-derived chapter hints;
- byte size and content hash;
- duration, dimensions, frame rate, codecs, and audio streams;
- discovery and last-modified timestamps.

### Segmentation

Produce candidate segments using:

- scene-change boundaries;
- subtitle appearance and disappearance;
- detected loading or location transitions;
- long menu/gameplay spans;
- audio and dialogue boundaries where available.

Each segment records exact start and end timecodes and one or more sampled
reference frames.

### Text and visual extraction

Extract:

- visible Chinese subtitles;
- candidate speaker names;
- quest and location labels when narratively relevant;
- visible characters;
- character actions and interactions;
- shot scale and camera motion;
- environment, weather, lighting, and time-of-day;
- HUD, commentary, watermark, and gameplay-contamination indicators.

Automatic observations carry confidence and extraction-method metadata.

### Narrative alignment

Match video segments to event and shot evidence using:

- exact and normalized dialogue;
- quest title and objective text;
- character co-occurrence;
- location compatibility;
- neighboring segment order;
- cutscene and dungeon order;
- chapter hints derived from filenames.

The alignment is monotonic within a recording unless an explicit edit or
replay boundary is detected.

Low-confidence alignments remain candidates and cannot silently change
screenplay chronology.

## Multimodal data contracts

### `video-catalog.json`

Contains source video metadata and processing status.

### `video-segments/<video-id>.json`

Contains ordered segments, timecodes, extracted subtitles, visual
observations, contamination labels, and sampled-frame paths.

### `shot-video-alignments.jsonl`

Contains zero or more alignments per screenplay shot:

- shot ID;
- video ID;
- start and end timecodes;
- alignment confidence and reasons;
- matched evidence IDs;
- review status;
- usage classification.

Usage classifications are:

- `usable`;
- `gameplay-heavy`;
- `duplicate`;
- `commentary`;
- `unresolved`.

### `video-generation-dataset.jsonl`

Each record is a self-contained future generation sample containing:

- chapter, scene, and shot IDs;
- screenplay action and dialogue;
- visible and speaking characters;
- character appearance constraints when available;
- location, lighting, weather, and period;
- emotion and dramatic intent;
- shot scale, camera movement, and composition;
- target duration;
- source video timecodes and sampled frames;
- positive generation prompt;
- negative prompt;
- continuity input and output state;
- game-data and video provenance;
- confidence and review status.

A shot without video is still exported with `videoStatus: missing`.

## Web application behavior

The navigation displays chapter 0 before chapter 1 using natural numeric
ordering.

The main reading surface continues to prioritize the movie screenplay.
References remain collapsed by default.

When video alignment exists, a shot reference can show:

- video title;
- exact time range;
- sampled frames;
- alignment confidence;
- a local playback link or seek instruction;
- extraction and review status.

Video references do not autoplay in the reading view.

## Audit and validation

Narrative publication requires:

- chapter 0 exists and begins with `Q101901`;
- chapter 0 transitions into storyline 1;
- exactly 22 canonical main storylines and 631 canonical main quests remain;
- all adjacent scenes have classified transitions;
- shared wrapper or zone membership is never the sole continuity reason;
- context summaries are not merged into incompatible present-time scenes;
- every chronology override is explicit and evidence-bound;
- no gameplay/UI text or `阿曼` appears in visible main screenplay blocks.

Video-dataset publication requires:

- every processed video is stable and hash-addressed;
- every time range is ordered and within media duration;
- every sampled frame belongs to its declared range;
- alignments reference existing shots and evidence;
- low-confidence alignments are marked unreviewed;
- excluded commentary and gameplay are not exported as usable generation
  samples;
- source videos remain unmodified.

## Failure handling

- Incomplete downloads are skipped and reported, not treated as errors.
- A corrupt media file fails only its own video record.
- Missing media tooling blocks video extraction but not narrative generation.
- OCR or visual extraction failure preserves segment timing and records the
  failed stage.
- Ambiguous alignment produces an unresolved candidate.
- Missing video never fabricates visual facts and never blocks screenplay
  publication.
- Narrative validation failure blocks promotion of affected story artifacts.

## Testing strategy

Tests cover:

- chapter 0 construction and natural ordering;
- locked 22/631 canonical coverage;
- `Q201001` preamble relocation;
- rejection of wrapper-only and zone-only continuity;
- event-role classification and chronology overrides;
- stable-file discovery and `.m4s` exclusion;
- deterministic video IDs and hashes;
- time-range validation;
- subtitle and dialogue alignment fixtures;
- low-confidence review behavior;
- generation-sample serialization;
- UI chapter 0 and collapsed video references;
- full production build and end-to-end artifact loading.

Real-artifact acceptance includes:

- `0 序幕：遗忘之地`;
- corrected storyline 1 opening;
- no interior cathedral scene between the roadside attack and rescue;
- video catalog entries for completed files under the configured source root;
- at least one reviewed or high-confidence prologue/video alignment when
  usable completed footage is available.

## Delivery constraints

- Preserve all unrelated user changes in the working tree.
- Do not modify or move source videos.
- Do not process actively growing temporary downloads.
- Do not commit or push unless the user explicitly requests it.

