# Continuous Main Screenplays Design

**Date:** 2026-07-29

**Status:** Approved

## Goal

Turn all 22 main-story documents into continuous Chinese movie screenplays.
Dungeon-internal narrative quests, SceneReplay dialogue, trigger events, and
matinee information must participate in the main screenplay even when those
quests are not members of `QuestMainGroup`.

The screenplay is the primary product. Source links and audit material remain
available, but are collapsed by default.

## Confirmed root cause

The current corpus treats `QuestMainGroup` membership as the boundary of the
main story. That is insufficient for dungeon wrappers.

For storyline 1:

- `QuestMainGroup` starts at `Q201004`.
- `ZoneLevel(10212).InitialDungeonQuest01` is `Q201001`.
- The internal chain is `Q201001 -> Q201002 -> Q201003`.
- trigger units in zone `10212` check `Q201002` and `Q201003`.
- `Q201002` contains the objective to rescue 艾伦 from the cliff.
- `Q201003` confirms that the carriage nearly falls, the protagonist pulls
  艾伦 up, defeats the attackers, and continues toward the cathedral.

The current generator also emits evidence rows almost verbatim and forbids
turning corroborated objectives into action. This produces an evidence ledger,
not a screenplay.

## Source model

### Trusted zone provenance

Every quest-zone association receives one or more provenance labels:

- `quest-zone-table`
- `scene-replay-condition`
- `confirmed-cutscene`
- `binary-scan`

`binary-scan` alone is weak and cannot attach a dungeon story. This prevents
shared utility zones such as `12032` from importing unrelated quests.

### Dungeon narrative links

For a main quest containing a `ClearDungeon` stage:

1. collect trusted zones;
2. read `ZoneLevel.InitialDungeonQuest01` through
   `InitialDungeonQuest07`;
3. follow non-main quest references without crossing into another main quest;
4. retain narrative quests;
5. use trigger quest-state conditions as corroboration and ordering evidence;
6. record the wrapper quest, zone, internal quest chain, confidence, and
   reasons.

The 631 main quests remain the canonical main-membership set. Dungeon-internal
quests are represented separately as `supportingQuests` and
`supportingQuestIds`.

### Narrative event ledger

Generation consumes ordered narrative events instead of isolated quests.

Each event contains:

- stable event ID;
- storyline and wrapper quest;
- location/zone;
- ordered source quest and cutscene IDs;
- factual summary evidence;
- dialogue evidence;
- inferred characters and confidence;
- chronology confidence;
- transition status;
- provenance reasons.

The ledger may use the following source relationships:

- main quest order;
- dungeon initial quest order;
- quest reference order;
- quest stage order;
- trigger pack/unit order;
- SceneReplay group/index/sub-index order;
- matinee event order.

## Screenplay assembly

Scenes are divided by dramatic location, time, and action rather than by a
fixed number of quests.

Every scene contains:

- a screenplay heading such as `外景 · 罗纳道 · 黄昏`;
- one or more action blocks;
- dialogue blocks with a speaker when identifiable;
- inferred visible characters with confidence and evidence;
- a transition from the previous scene.

Block modes:

- `confirmed`: direct or conservatively normalized source fact;
- `adapted`: compressed or reorganized source material;
- `inferred`: restrained connective action supported by multiple signals;
- `discontinuity`: an explicit unresolved narrative gap.

Objectives may support action only when corroborated by a summary, adjacent
quest, trigger, SceneReplay, or matinee signal. Gameplay instructions and UI
text remain excluded.

## Continuity rules

Every adjacent scene pair must have one transition:

- `continuous`: location, time, characters, and cause/effect connect;
- `inferred`: the connection is plausible and has cited support;
- `discontinuous`: the available sources cannot establish the connection.

An unresolved connection is rendered in the screenplay as:

`【剧情断点：现有资料无法确认……】`

No scene transition may be silently omitted. The full-corpus validator fails
if any of the 22 storylines has an unexplained transition.

## Storyline 1 acceptance fixture

The opening screenplay must include:

1. 艾伦 being welcomed on 罗纳道;
2. the hidden attackers striking;
3. the protagonist protecting 艾伦;
4. the two boarding the carriage;
5. the pursuit on the mountain road;
6. 艾伦 hanging from the cliff;
7. the protagonist pulling him to safety;
8. the remaining attackers being defeated;
9. the journey continuing to 莱恩哈特大殿堂.

Storyline 1 must also recover:

- `Q202007 燃烧的莱恩哈特`;
- `Q203002 圣疗殿堂的不速之客`.

## Reference UI

The main reading surface shows only the screenplay by default.

- The desktop reference workspace starts collapsed.
- Mobile and desktop use the same explicit “参考” control.
- Per-block or per-scene source links live inside a collapsed disclosure.
- A direct reference URL opens the reference workspace and scrolls to the
  exact quest/cutscene item.
- Closing the workspace returns focus to the invoking screenplay location.

## Validation and release gates

Publication requires:

- exactly 22 naturally sorted main storylines;
- exactly 631 canonical main quests;
- every high-confidence dungeon narrative chain expanded or rejected with an
  explicit reason;
- the storyline-1 cliff-rescue fixture present;
- every scene transition classified;
- no unexplained transition;
- no gameplay/UI text in screenplay blocks;
- no old mainland-China name `阿曼`;
- no unresolved quest, cutscene, shot, or reference link;
- all Python, frontend, typecheck, production-build, and end-to-end tests
  passing.

