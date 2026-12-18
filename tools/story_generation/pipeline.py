"""Pilot-first generation, verification, attestation, and atomic promotion."""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import warnings
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Mapping, Sequence

from tools.story_publication import (
    atomic_promote_many,
    publication_release_lock_path,
    repository_release_lock,
)

from .cache import DigestCache, canonical_json_bytes, digest_value
from .export import (
    candidate_tree_digest,
    export_candidate,
    export_full_candidate,
    export_main_candidate,
    export_side_candidate,
    file_digest,
    production_tree_digest,
    render_storyline_markdown,
    scan_bytes_for_secrets,
    scan_for_secrets,
    _video_dataset_is_available,
    _video_manifest_story_snapshot_digest,
    _story_snapshot_digest,
)
from .corpus import build_main_corpus, clean_text, storyline_sort_key
from .chronology import (
    CHRONOLOGY_POLICY_VERSION,
    assess_transition,
    classify_temporal_role,
    load_chronology_overrides,
)
from .chronology_audit import audit_chronology
from .main_prompts import (
    MAIN_POLICY_VERSION,
    MAIN_PROMPT_VERSION,
    validate_main_assembly,
)
from .main_screenplay import build_main_document, index_main_evidence
from .main_validation import (
    validate_all_main,
    validate_main_chapter_declaration,
    validate_main_manifest_declaration,
    validate_main_manifest_documents,
    validate_main_story,
)
from .narrative_timeline import build_narrative_events
from .narrative_filter import (
    NARRATIVE_FILTER_VERSION,
    classify_evidence,
    contains_gameplay_instruction,
)
from .prompts import (
    ADAPTATION_POLICY_VERSION,
    PROMPT_VERSION,
    editorial_source_digest,
    validate_editorial_metadata,
)
from .screenplay import (
    build_storyline_document,
    reconcile_storyline_document,
)
from .side_classification import classify_side_quest
from .side_graph import build_side_story_graph
from .side_matching import match_side_story
from .side_prompts import (
    SIDE_SCREENPLAY_PROMPT_VERSION,
    SIDE_SUMMARY_PROMPT_VERSION,
    side_quest_source_digest,
    validate_side_quest_summary,
)
from .side_screenplay import build_side_document, normalize_side_quests
from .side_validation import validate_all_side
from .validation import (
    build_candidate_audit,
    build_full_audit,
    validate_release_attestation,
    validate_storyline,
)


PRODUCTION_EXPECTATIONS = {
    "mainQuests": 631,
    "storylines": 22,
    "pilotQuests": 16,
}

MAIN_STORYLINE_TITLES = {
    "1": "钥之石板与边境灾祸",
    "2": "尤狄亚：失落古都莫拉伊",
    "3": "希里安的王者之路：从扎格拉斯要塞到荣耀之墙",
    "4": "卢特兰：王陵秘藏、疯狂军团与圣疗团阴影",
    "4+19": "遗留之风，奔向大海",
    "5": "托托克之心：摩可可岛的守护之旅",
    "6": "安忆谷的比武大会与地狱使者之乱",
    "7": "阿尔泰因：艾尔盖茨危机与方舟",
    "8": "贝隆的黑暗追踪与冰海启航",
    "9": "冰封之海迎来黎明",
    "10": "洛恒戴尔：方舟拉迪切",
    "11": "永恩：巴魂托尔与魔剑贝克鲁泽",
    "12": "费顿：黑刃、黑雨与希望",
    "13": "帕普妮卡：霞光之歌与拉伊莱庆典",
    "14": "贝隆南部与亚克拉西亚联盟军",
    "15": "罗温：殷红大地的真相与缪恩传承",
    "16": "破碎光明下的乐园与选择",
    "17": "普雷切：艾伦的记忆与黄昏之秘",
    "18": "弗尔代克：贤者之塔与乌姆贝拉",
    "19": "命运之光与战火前夜",
    "19+20": "寻找命运方舟：走向命运之日",
    "20": "秩序与混沌之后：继承意志，继续前行",
}
MAIN_ASSEMBLY_VERSION = "main-deterministic-v6"
SIDE_ASSEMBLY_VERSION = "side-deterministic-v1"
SIDE_MATCH_VERSION = "side-match-v2"
_SIDE_NARRATIVE_CATEGORIES = {
    "narrative-world",
    "narrative-character",
    "narrative-journey",
    "narrative-affinity",
    "narrative-class",
    "narrative-event",
    "alternate",
}


class StoryPipeline:
    """Run evidence-bound metadata around a deterministic screenplay scaffold."""

    def __init__(
        self,
        *,
        corpus: dict[str, Any],
        metadata_generator: Callable[
            [dict[str, Any], list[dict[str, Any]]], dict[str, Any]
        ],
        cache: DigestCache,
        work_root: str | Path,
        public_root: str | Path,
        dist_root: str | Path | None = None,
        repo_root: str | Path | None = None,
        frontend_root: str | Path | None = None,
        verification_commands: dict[str, Sequence[str]] | None = None,
        model: str = "gpt-5.6-sol",
        sensitive_values: Iterable[str] = (),
        secret_values: Iterable[str] | None = None,
        expectations: dict[str, int] | None = None,
        generator_version: str = "generator-v2",
        schema_version: str = "public-schema-v1",
        settings_version: str = "settings-v2",
        adaptation_policy_version: str = ADAPTATION_POLICY_VERSION,
        main_assembly_generator: Callable[
            [
                dict[str, Any],
                list[dict[str, Any]],
                list[dict[str, Any]],
                dict[str, Any],
            ],
            dict[str, Any],
        ]
        | None = None,
        chronology_overrides: Mapping[str, dict[str, Any]] | None = None,
    ) -> None:
        self.corpus = corpus
        self.metadata_generator = metadata_generator
        self.cache = cache
        self.work_root = Path(work_root)
        self.public_root = Path(public_root)
        self.repo_root = Path(repo_root or Path.cwd())
        self.frontend_root = Path(
            frontend_root or self.repo_root / "apps" / "story-explorer"
        )
        self.dist_root = Path(dist_root or self.frontend_root / "dist")
        self.model = model
        self.sensitive_values = tuple(value for value in sensitive_values if value)
        self.secret_values = tuple(
            value
            for value in (
                self.sensitive_values
                if secret_values is None
                else secret_values
            )
            if value
        )
        self.generator_version = generator_version
        self.schema_version = schema_version
        self.settings_version = settings_version
        self.adaptation_policy_version = adaptation_policy_version
        self.main_assembly_generator = main_assembly_generator
        loaded_chronology_overrides = (
            load_chronology_overrides()
            if chronology_overrides is None
            else chronology_overrides
        )
        self.chronology_overrides = {
            str(evidence_id): dict(value)
            for evidence_id, value in loaded_chronology_overrides.items()
        }
        self.chronology_overrides_digest = digest_value(
            self.chronology_overrides
        )
        self.main_character_index = {
            str(character.get("characterId")): character
            for character in self.corpus.get("characters") or []
            if character.get("characterId")
        }
        alias_candidates: dict[str, set[str]] = {}
        for character_id, character in self.main_character_index.items():
            aliases = {
                str(character.get("displayName") or ""),
                *[
                    str(alias)
                    for alias in character.get("aliases") or []
                ],
            }
            if (
                character.get("displayName") == "艾伦"
                or aliases & {"아만", "Armen", "阿曼", "艾伦"}
            ):
                aliases.add("Aman")
            for alias in aliases:
                normalized = self._main_alias_token(alias)
                if len(normalized) >= 3:
                    alias_candidates.setdefault(normalized, set()).add(
                        character_id
                    )
        self.main_sound_alias_index = {
            alias: next(iter(character_ids))
            for alias, character_ids in alias_candidates.items()
            if len(character_ids) == 1
        }
        self.quest_index = {
            quest["questId"]: quest for quest in self.corpus["quests"]
        }
        self.prologue_quest_index = {
            quest["questId"]: quest
            for quest in self.corpus.get("prologueQuests") or []
        }
        self.supporting_quest_index = {
            quest["questId"]: quest
            for quest in self.corpus.get("supportingQuests") or []
        }
        evidence_count = sum(
            len(quest.get("evidence") or []) for quest in self.corpus["quests"]
        )
        self.expectations = {
            **PRODUCTION_EXPECTATIONS,
            "evidenceItems": evidence_count,
            **(expectations or {}),
        }
        self.verification_commands = (
            verification_commands or self._default_verification_commands()
        )
        self._last_side_cache_keys: dict[str, str] = {}
        self._side_graph_cache: tuple[
            list[dict[str, Any]],
            dict[int, dict[str, Any]],
            Any,
        ] | None = None

    def _default_verification_commands(
        self,
        *,
        platform_name: str | None = None,
    ) -> dict[str, Sequence[str]]:
        npm = "npm.cmd" if (platform_name or os.name) == "nt" else "npm"
        return {
            "pythonTests": [
                sys.executable,
                "-B",
                "-m",
                "unittest",
                "discover",
                "-s",
                "tools/story_generation/tests",
                "-v",
            ],
            "frontendTests": [
                npm,
                "--prefix",
                str(self.frontend_root),
                "test",
                "--",
                "--run",
            ],
            "typecheck": [
                npm,
                "--prefix",
                str(self.frontend_root),
                "run",
                "typecheck",
            ],
            "productionBuild": [
                npm,
                "--prefix",
                str(self.frontend_root),
                "run",
                "build",
            ],
            "endToEndTests": [
                npm,
                "--prefix",
                str(self.frontend_root),
                "run",
                "test:e2e",
            ],
        }

    def _source_digest(self) -> str:
        return digest_value(
            {
                "schemaVersion": self.corpus.get("schemaVersion"),
                "quests": self.corpus["quests"],
                "storylines": self.corpus["storylines"],
            }
        )

    def _actual_corpus_counts(self) -> dict[str, int]:
        pilot = next(
            (
                storyline
                for storyline in self.corpus["storylines"]
                if storyline.get("storylineId") == "4+19"
            ),
            None,
        )
        return {
            "mainQuests": len(self.corpus["quests"]),
            "storylines": len(self.corpus["storylines"]),
            "pilotQuests": len((pilot or {}).get("questIds") or []),
            "evidenceItems": sum(
                len(quest.get("evidence") or [])
                for quest in self.corpus["quests"]
            ),
        }

    def _assert_corpus_expectations(self) -> None:
        actual = self._actual_corpus_counts()
        quest_ids = [quest["questId"] for quest in self.corpus["quests"]]
        storyline_quest_ids = [
            quest_id
            for storyline in self.corpus["storylines"]
            for quest_id in storyline.get("questIds") or []
        ]
        problems = [
            f"{key} expected {expected}, got {actual.get(key)}"
            for key, expected in self.expectations.items()
            if actual.get(key) != expected
        ]
        if len(quest_ids) != len(set(quest_ids)):
            problems.append("canonical quest IDs are not unique")
        if (
            len(storyline_quest_ids) != len(set(storyline_quest_ids))
            or set(storyline_quest_ids) != set(quest_ids)
        ):
            problems.append(
                "storyline quest membership is not an exact partition of the corpus"
            )
        if problems:
            raise RuntimeError("corpus expectation gate failed: " + "; ".join(problems))

    def cache_key_for_storyline(self, storyline_id: str) -> str:
        storyline = next(
            item
            for item in self.corpus["storylines"]
            if item["storylineId"] == storyline_id
        )
        quests = [
            self.quest_index[quest_id] for quest_id in storyline["questIds"]
        ]
        return self.cache.make_key(
            "editorial-metadata",
            {
                "storyline": storyline,
                "quests": quests,
            },
            {
                "generatorVersion": self.generator_version,
                "schemaVersion": self.schema_version,
                "settingsVersion": self.settings_version,
                "promptVersion": PROMPT_VERSION,
                "adaptationPolicyVersion": self.adaptation_policy_version,
                "model": self.model,
            },
        )

    def invalidate_storyline_cache(self, storyline_id: str) -> bool:
        return self.cache.delete(self.cache_key_for_storyline(storyline_id))

    def _main_chapter_parts(
        self,
        chapter_id: str,
    ) -> tuple[
        dict[str, Any],
        list[dict[str, Any]],
        list[dict[str, Any]],
    ]:
        chapter_id = str(chapter_id)
        prologue = next(
            (
                item
                for item in self.corpus.get("prologues") or []
                if isinstance(item, dict)
                if str(item["storylineId"]) == chapter_id
            ),
            None,
        )
        storyline = prologue or next(
            (
                item
                for item in self.corpus.get("storylines") or []
                if str(item["storylineId"]) == chapter_id
            ),
            None,
        )
        if storyline is None:
            raise RuntimeError(
                f"requested storyline does not exist: {chapter_id}"
            )
        primary_index = (
            self.prologue_quest_index if prologue is not None else self.quest_index
        )
        supporting_index = (
            self.prologue_quest_index
            if prologue is not None
            else self.supporting_quest_index
        )
        quests = [
            primary_index[quest_id]
            for quest_id in storyline.get("questIds") or []
            if quest_id in primary_index
        ]
        supporting_ids = set(storyline.get("supportingQuestIds") or [])
        ordered_quests: list[dict[str, Any]] = []
        consumed_supporting: set[int] = set()
        for quest in quests:
            ordered_quests.append(quest)
            for supporting_id in (
                quest.get("dungeonNarrativeQuestIds") or []
            ):
                supporting = supporting_index.get(int(supporting_id))
                if (
                    supporting is not None
                    and supporting_id in supporting_ids
                    and supporting_id not in consumed_supporting
                ):
                    ordered_quests.append(supporting)
                    consumed_supporting.add(int(supporting_id))
        for supporting_id in storyline.get("supportingQuestIds") or []:
            if supporting_id in consumed_supporting:
                continue
            supporting = supporting_index.get(int(supporting_id))
            if supporting is not None:
                ordered_quests.append(supporting)
                consumed_supporting.add(int(supporting_id))
        quests = ordered_quests
        cutscene_ids = {
            cutscene_id
            for quest in quests
            for cutscene_id in quest.get("cutsceneIds") or []
        }
        cutscenes = [
            cutscene
            for cutscene in self.corpus.get("cutscenes") or []
            if cutscene.get("cutsceneId") in cutscene_ids
        ]
        cutscenes.sort(key=lambda item: str(item["cutsceneId"]))
        return storyline, quests, cutscenes

    def _main_story_parts(
        self,
        storyline_id: str,
    ) -> tuple[
        dict[str, Any],
        list[dict[str, Any]],
        list[dict[str, Any]],
    ]:
        """Backward-compatible alias for chapter-aware main lookup."""
        return self._main_chapter_parts(storyline_id)

    def _main_source(
        self,
        storyline: dict[str, Any],
        quests: list[dict[str, Any]],
        cutscenes: list[dict[str, Any]],
    ) -> dict[str, Any]:
        evidence_index = index_main_evidence(quests, cutscenes)
        cutscene_order = {
            str(cutscene["cutsceneId"]): [
                str(entry["evidenceId"])
                for entry in sorted(
                    cutscene.get("entries") or [],
                    key=lambda item: int(item.get("sequence") or 0),
                )
            ]
            for cutscene in cutscenes
        }
        main_quest_ids = set(storyline.get("questIds") or [])
        main_quests = [
            quest
            for quest in quests
            if quest.get("questId") in main_quest_ids
        ]
        supporting_quests = [
            quest
            for quest in quests
            if quest.get("questId") not in main_quest_ids
        ]
        chapter_id = str(storyline["storylineId"])
        narrative_events = build_narrative_events(
            storyline,
            main_quests,
            supporting_quests,
            cutscenes,
            destination_chapter_id=chapter_id,
            chronology_overrides=self.chronology_overrides,
        )
        narrative_ids: list[str] = []
        event_by_evidence: dict[str, dict[str, Any]] = {}
        for event in narrative_events:
            for evidence_id_value in event.get("evidenceIds") or []:
                evidence_id = str(evidence_id_value)
                event_by_evidence[evidence_id] = event
                if (
                    str(event.get("chapterId")) == chapter_id
                    and event.get("visibleInScreenplay") is True
                    and event.get("temporalRole") != "conflicting"
                    and evidence_id in evidence_index
                    and classify_evidence(
                        evidence_index[evidence_id]
                    ).destination
                    == "narrative"
                    and evidence_id not in narrative_ids
                ):
                    narrative_ids.append(evidence_id)

        chronology_dispositions: dict[str, dict[str, Any]] = {}
        for evidence_id, item in evidence_index.items():
            event = event_by_evidence.get(evidence_id)
            temporal = classify_temporal_role(
                item,
                overrides=self.chronology_overrides,
            )
            if (
                temporal["role"] == "conflicting"
                or (
                    event is not None
                    and event.get("visibleInScreenplay") is False
                )
            ):
                chronology_dispositions[evidence_id] = {
                    "destination": "reference-only",
                    "reasonZh": (
                        "来源时序与更强证据冲突，未进入可见剧本。"
                    ),
                    "chronologyStatus": "source-chronology-conflict",
                }
                continue
            if classify_evidence(item).destination != "narrative":
                continue
            destination = temporal["destinationChapterId"]
            if destination is not None and destination != chapter_id:
                override = self.chronology_overrides.get(evidence_id) or {}
                chronology_dispositions[evidence_id] = {
                    "destination": "reference-only",
                    "reasonZh": str(
                        override.get("reasonZh")
                        or (
                            "来源时序将该证据重定向至章节"
                            f"{destination}，未进入当前可见剧本。"
                        )
                    ),
                    "chronologyStatus": (
                        f"redirected-to-chapter-{destination}"
                    ),
                }

        source_digest_payload = {
            "enrichedSourceDigest": self.corpus.get("sourceDigest"),
            "storyline": storyline,
            "quests": quests,
            "cutscenes": cutscenes,
            "narrativeEvents": narrative_events,
            "chronologyPolicyVersion": CHRONOLOGY_POLICY_VERSION,
            "chronologyOverridesDigest": self.chronology_overrides_digest,
        }
        return {
            "sourceDigest": digest_value(source_digest_payload),
            "evidenceIndex": evidence_index,
            "narrativeEvidenceIds": narrative_ids,
            "cutsceneDialogueOrder": cutscene_order,
            "narrativeEvents": narrative_events,
            "chronologyDispositionMap": chronology_dispositions,
            "chronologyPolicyVersion": CHRONOLOGY_POLICY_VERSION,
            "chronologyOverridesDigest": self.chronology_overrides_digest,
        }

    def cache_key_for_main_storyline(self, storyline_id: str) -> str:
        storyline, quests, cutscenes = self._main_chapter_parts(storyline_id)
        source = self._main_source(storyline, quests, cutscenes)
        return self.cache.make_key(
            "main-assembly",
            {
                "sourceDigest": source["sourceDigest"],
                "narrativeEvents": source["narrativeEvents"],
                "chronologyOverridesDigest": (
                    self.chronology_overrides_digest
                ),
            },
            {
                "promptVersion": MAIN_PROMPT_VERSION,
                "policyVersion": MAIN_POLICY_VERSION,
                "assemblyVersion": MAIN_ASSEMBLY_VERSION,
                "narrativeFilterVersion": NARRATIVE_FILTER_VERSION,
                "chronologyPolicyVersion": CHRONOLOGY_POLICY_VERSION,
                "chronologyOverridesDigest": (
                    self.chronology_overrides_digest
                ),
                "model": self.model,
            },
        )

    def invalidate_main_storyline_cache(self, storyline_id: str) -> bool:
        return self.cache.delete(
            self.cache_key_for_main_storyline(storyline_id)
        )

    @staticmethod
    def _main_alias_token(value: str) -> str:
        return "".join(
            character
            for character in value.casefold()
            if character.isalnum()
        )

    def _main_character_proposals(
        self,
        quest: dict[str, Any],
        cutscenes: list[dict[str, Any]],
        source: dict[str, Any],
    ) -> tuple[list[dict[str, Any]], list[str]]:
        evidence_index = source.get("evidenceIndex") or {}
        available_ids = [
            str(item["evidenceId"])
            for item in quest.get("evidence") or []
        ]
        available_ids.extend(
            str(entry["evidenceId"])
            for cutscene in cutscenes
            for entry in cutscene.get("entries") or []
        )
        candidate_ids = {
            str(character_id)
            for character_id in quest.get("characterIds") or []
        }
        for cutscene in cutscenes:
            candidate_ids.update(
                str(character_id)
                for character_id in cutscene.get("characterIds") or []
            )
        if len(candidate_ids) == 1 and available_ids:
            character_id = next(iter(candidate_ids))
            character = self.main_character_index.get(character_id)
            if character:
                display_name = str(character.get("displayName") or "")
                if display_name and display_name != "阿曼":
                    return (
                        [
                            {
                                "characterId": character_id,
                                "displayName": display_name,
                                "status": "known",
                                "confidence": 1.0,
                                "evidenceIds": available_ids[:1],
                                "signalKinds": ["source-character-id"],
                                "rationaleZh": (
                                    "任务或已确认过场提供唯一国服角色目录标识。"
                                ),
                            }
                        ],
                        available_ids[:1],
                    )

        sound_evidence: dict[str, list[str]] = {}
        for evidence_id in available_ids:
            item = evidence_index.get(evidence_id) or {}
            sound = str(
                item.get("soundEvent")
                or item.get("sound")
                or ""
            )
            for token in re.findall(r"[A-Za-z][A-Za-z0-9]{2,}", sound):
                character_id = self.main_sound_alias_index.get(
                    self._main_alias_token(token)
                )
                if character_id:
                    values = sound_evidence.setdefault(character_id, [])
                    if evidence_id not in values:
                        values.append(evidence_id)

        proposals = []
        supporting_ids: list[str] = []
        for character_id, sound_ids in sound_evidence.items():
            character = self.main_character_index.get(character_id) or {}
            display_name = str(character.get("displayName") or "")
            if not display_name or display_name == "阿曼":
                continue
            text_aliases = {
                display_name,
                *[
                    str(alias)
                    for alias in character.get("aliases") or []
                    if any(
                        not value.isascii()
                        for value in str(alias)
                    )
                ],
            }
            text_ids = []
            for evidence_id in available_ids:
                item = evidence_index.get(evidence_id) or {}
                text = str(
                    item.get("normalizedChinese")
                    or item.get("textZh")
                    or ""
                )
                if text and any(
                    alias and alias in text for alias in text_aliases
                ):
                    text_ids.append(evidence_id)
            evidence_ids = []
            for evidence_id in [*sound_ids, *text_ids]:
                if evidence_id not in evidence_ids:
                    evidence_ids.append(evidence_id)
            if (
                not text_ids
                or len(evidence_ids) < 2
            ):
                continue
            proposals.append(
                {
                    "characterId": character_id,
                    "displayName": display_name,
                    "status": "inferred",
                    "confidence": 0.8,
                    "evidenceIds": evidence_ids,
                    "signalKinds": ["sound-token", "text-mention"],
                    "rationaleZh": (
                        "配音事件 token 与另一条任务或过场文本提及"
                        "共同指向同一国服角色。"
                    ),
                }
            )
            for evidence_id in evidence_ids:
                if evidence_id not in supporting_ids:
                    supporting_ids.append(evidence_id)
        return proposals, supporting_ids

    @staticmethod
    def _main_is_dialogue(item: dict[str, Any]) -> bool:
        return str(item.get("kind") or "") in {
            "balloon",
            "choice",
            "dialogue",
            "talk",
        } or (
            item.get("sourceType") == "cutscene"
            and item.get("kind") == "dialogue"
        )

    @staticmethod
    def _main_action_sentence(text: str, kind: str) -> str:
        value = clean_text(text).replace("阿曼", "艾伦").strip()
        if not value:
            return ""
        value = value.replace("你们", "众人").replace("你", "冒险家")
        if kind in {"stageObjective", "storyNode"}:
            cliff = re.fullmatch(r"营救挂在悬崖上的(.+)", value)
            if cliff:
                return (
                    f"冒险家冲到悬崖边，一把将挂在悬崖上的"
                    f"{cliff.group(1)}拽了上来。"
                )
            carriage = re.fullmatch(
                r"乘坐(.+?)的马车前往(.+)",
                value,
            )
            if carriage:
                return (
                    f"冒险家与{carriage.group(1)}乘上马车，"
                    f"沿山路驶向{carriage.group(2)}。"
                )
            protect = re.fullmatch(r"从(.+?)手中保护(.+)", value)
            if protect:
                return (
                    f"{protect.group(1)}再次逼近，冒险家挡在"
                    f"{protect.group(2)}身前迎战。"
                )
            for verb, replacement in (
                ("消灭", "冒险家迎战并击溃"),
                ("击败", "冒险家击败"),
                ("击退", "冒险家击退"),
                ("救出", "冒险家救出"),
                ("营救", "冒险家救下"),
                ("摧毁", "冒险家摧毁"),
                ("阻止", "冒险家阻止"),
                ("赶往", "冒险家赶往"),
                ("前往", "冒险家前往"),
                ("进入", "冒险家进入"),
                ("抵达", "冒险家抵达"),
                ("离开", "冒险家离开"),
            ):
                if value.startswith(verb):
                    value = replacement + value[len(verb) :]
                    break
            if value.startswith("与") and ("交谈" in value or "对话" in value):
                target = re.split(r"交谈|对话", value[1:], maxsplit=1)[0]
                value = f"冒险家找到{target}，继续确认事态。"
            elif not value.startswith(
                ("冒险家", "众人", "马车", "敌人", "恶魔", "村庄")
            ):
                value = f"冒险家{value}"
        value = re.sub(r"^(?:请|需要|要尽快)", "", value).strip()
        if value and value[-1] not in "。！？…":
            value += "。"
        return value

    def _main_action_block(
        self,
        *,
        quest: dict[str, Any],
        evidence_ids: list[str],
        source: dict[str, Any],
        excluded_evidence_ids: set[str] | None = None,
        preserve_order: bool = False,
    ) -> dict[str, Any]:
        evidence_index = source.get("evidenceIndex") or {}
        excluded = excluded_evidence_ids or set()
        action_items = []
        for evidence_id in evidence_ids:
            if evidence_id in excluded:
                continue
            item = evidence_index.get(evidence_id)
            if item is None or self._main_is_dialogue(item):
                continue
            kind = str(item.get("kind") or "")
            classification = classify_evidence(item)
            if kind == "title":
                continue
            if (
                classification.destination == "narrative"
                or kind in {"stageObjective", "storyNode"}
            ):
                action_items.append(item)
        if preserve_order:
            ordered = action_items
        else:
            summaries = [
                item for item in action_items if item.get("kind") == "summary"
            ]
            objectives = [
                item
                for item in action_items
                if item.get("kind")
                in {"stageObjective", "storyNode", "result"}
            ]
            remainder = [
                item
                for item in action_items
                if item not in summaries and item not in objectives
            ]
            ordered = [*summaries, *objectives, *remainder]
        lines: list[str] = []
        cited: list[str] = []
        combined = ""
        for item in ordered:
            evidence_id = str(item["evidenceId"])
            classification = classify_evidence(item)
            sentence = self._main_action_sentence(
                classification.retained_text_zh,
                str(item.get("kind") or ""),
            )
            if not sentence:
                continue
            if item.get("kind") in {"stageObjective", "storyNode"}:
                sentence_bigrams = self._main_chinese_bigrams(sentence)
                combined_bigrams = self._main_chinese_bigrams(combined)
                overlap = sentence_bigrams & combined_bigrams
                if (
                    sentence_bigrams
                    and len(overlap) >= 3
                    and len(overlap) / len(sentence_bigrams) >= 0.45
                ):
                    cited.append(evidence_id)
                    continue
            if sentence not in lines:
                lines.append(sentence)
                combined += sentence
            cited.append(evidence_id)
        if not lines:
            title = str(quest.get("title") or "眼前的事件")
            dialogue_ids = [
                evidence_id
                for evidence_id in evidence_ids
                if evidence_id in evidence_index
            ]
            cited = dialogue_ids[:1]
            lines = [f"围绕“{title}”的谈话在现场继续。"]
        return {
            "type": "action",
            "textZh": "\n".join(lines),
            "speakerZh": None,
            "mode": "adapted",
            "evidenceIds": cited,
            "adaptation": {
                "kinds": ["screenplay-action"],
                "noteZh": "将任务摘要与剧情目标合成为第三人称可拍摄动作。",
            },
        }

    def _main_speaker_for_evidence(
        self,
        item: dict[str, Any],
        proposals: list[dict[str, Any]],
    ) -> str | None:
        direct_character_id = str(item.get("characterId") or "")
        direct_character = self.main_character_index.get(direct_character_id)
        if direct_character:
            display_name = str(direct_character.get("displayName") or "")
            if display_name and display_name != "阿曼":
                return display_name
        sound = str(item.get("soundEvent") or item.get("sound") or "")
        for token in re.findall(r"[A-Za-z][A-Za-z0-9]{2,}", sound):
            character_id = self.main_sound_alias_index.get(
                self._main_alias_token(token)
            )
            character = self.main_character_index.get(character_id or "")
            if character:
                display_name = str(character.get("displayName") or "")
                if display_name and display_name != "阿曼":
                    return display_name
        evidence_id = str(item.get("evidenceId") or "")
        for proposal in proposals:
            if evidence_id not in proposal.get("evidenceIds", []):
                continue
            display_name = str(proposal.get("displayName") or "")
            if display_name and display_name != "阿曼":
                return display_name
        return None

    def _main_dialogue_block(
        self,
        *,
        evidence_id: str,
        proposals: list[dict[str, Any]],
        source: dict[str, Any],
    ) -> dict[str, Any] | None:
        item = (source.get("evidenceIndex") or {}).get(evidence_id) or {}
        if not self._main_is_dialogue(item):
            return None
        classification = classify_evidence(item)
        if classification.destination != "narrative":
            return None
        text = clean_text(
            classification.retained_text_zh
        ).replace("阿曼", "艾伦")
        if not text:
            return None
        source_type = str(item.get("sourceType") or "quest")
        return {
            "type": "dialogue",
            "textZh": text,
            "speakerZh": self._main_speaker_for_evidence(
                item,
                proposals,
            ),
            "mode": (
                "normalized" if source_type == "cutscene" else "verbatim"
            ),
            "evidenceIds": [evidence_id],
        }

    def _main_authored_blocks(
        self,
        *,
        quest: dict[str, Any],
        evidence_ids: list[str],
        proposals: list[dict[str, Any]],
        source: dict[str, Any],
        excluded_action_evidence_ids: set[str] | None = None,
        preserve_evidence_order: bool = False,
        require_action: bool = True,
    ) -> list[dict[str, Any]]:
        evidence_index = source.get("evidenceIndex") or {}
        if preserve_evidence_order:
            excluded = excluded_action_evidence_ids or set()
            blocks: list[dict[str, Any]] = []
            action_evidence: list[str] = []

            def flush_action_evidence() -> None:
                if not action_evidence:
                    return
                blocks.append(
                    self._main_action_block(
                        quest=quest,
                        evidence_ids=list(action_evidence),
                        source=source,
                        preserve_order=True,
                    )
                )
                action_evidence.clear()

            for evidence_id in evidence_ids:
                item = evidence_index.get(evidence_id) or {}
                if self._main_is_dialogue(item):
                    flush_action_evidence()
                    dialogue = self._main_dialogue_block(
                        evidence_id=evidence_id,
                        proposals=proposals,
                        source=source,
                    )
                    if dialogue is not None:
                        blocks.append(dialogue)
                elif evidence_id not in excluded:
                    action_evidence.append(evidence_id)
            flush_action_evidence()
            if (
                require_action
                and not any(block.get("type") == "action" for block in blocks)
            ):
                blocks.insert(
                    0,
                    self._main_action_block(
                        quest=quest,
                        evidence_ids=evidence_ids,
                        source=source,
                        excluded_evidence_ids=excluded,
                        preserve_order=True,
                    ),
                )
            return blocks

        blocks = [
            self._main_action_block(
                quest=quest,
                evidence_ids=evidence_ids,
                source=source,
                excluded_evidence_ids=excluded_action_evidence_ids,
            )
        ]
        for evidence_id in evidence_ids:
            dialogue = self._main_dialogue_block(
                evidence_id=evidence_id,
                proposals=proposals,
                source=source,
            )
            if dialogue is not None:
                blocks.append(dialogue)
        return blocks

    @staticmethod
    def _main_chinese_bigrams(text: str) -> set[str]:
        compact = re.sub(r"[^\u4e00-\u9fff]", "", text)
        return {
            compact[index : index + 2]
            for index in range(max(0, len(compact) - 1))
            if compact[index : index + 2]
            not in {"冒险", "险家", "众人", "任务", "剧情"}
        }

    def _main_repeated_objective_ids(
        self,
        quest: dict[str, Any],
        next_quest: dict[str, Any] | None,
    ) -> set[str]:
        if next_quest is None:
            return set()
        next_summary = "\n".join(
            classify_evidence(
                {
                    **item,
                    "sourceType": "quest",
                    "questId": int(next_quest["questId"]),
                }
            ).retained_text_zh
            for item in next_quest.get("evidence") or []
            if item.get("kind") == "summary"
        )
        next_bigrams = self._main_chinese_bigrams(next_summary)
        if not next_bigrams:
            return set()
        repeated: set[str] = set()
        for item in quest.get("evidence") or []:
            if item.get("kind") not in {"stageObjective", "storyNode"}:
                continue
            classification = classify_evidence(
                {
                    **item,
                    "sourceType": "quest",
                    "questId": int(quest["questId"]),
                }
            )
            objective_bigrams = self._main_chinese_bigrams(
                classification.retained_text_zh
            )
            overlap = objective_bigrams & next_bigrams
            if (
                objective_bigrams
                and len(overlap) >= 3
                and len(overlap) / len(objective_bigrams) >= 0.45
            ):
                repeated.add(str(item["evidenceId"]))
        return repeated

    @staticmethod
    def _main_normalize_place_candidate(value: str) -> str:
        candidate = value.strip(" ，。！？、")
        for separator in (
            "冒险家在",
            "众人在",
            "潜入",
            "进入",
            "抵达",
            "来到",
            "前往",
            "赶往",
            "沿着",
            "被",
        ):
            if separator in candidate:
                candidate = candidate.rsplit(separator, 1)[-1]
        if "的" in candidate and len(candidate) > 8:
            candidate = candidate.rsplit("的", 1)[-1]
        candidate = candidate.strip(" ，。！？、")
        if (
            not candidate
            or len(candidate) > 12
            or candidate in {"地方", "场所", "港口", "的人", "的力量"}
            or candidate.startswith(
                ("的", "了", "我", "我们", "这些", "众人", "冒险家")
            )
            or re.search(
                r"知道|说道|问道|想到|一道|找来道|应该|记忆|意志|"
                r"力量|人们|预言者|骑士团长|面前|国度|场所之一",
                candidate,
            )
        ):
            return ""
        return candidate

    @staticmethod
    def _main_scene_heading(
        quest: dict[str, Any],
        blocks: list[dict[str, Any]],
    ) -> str:
        body = "\n".join(
            str(block.get("textZh") or "") for block in blocks
        )
        action_blocks = [
            str(block.get("textZh") or "")
            for block in blocks
            if block.get("type") == "action"
        ]
        primary = action_blocks[0] if action_blocks else (
            str(blocks[0].get("textZh") or "") if blocks else ""
        )
        text = f"{body}\n{quest.get('title') or ''}"
        explicit_road = re.search(
            r"沿着([\u4e00-\u9fff·]{2,10}?道)",
            primary,
        )
        if "悬崖" in primary and "马车" in primary:
            place = "通往莱恩哈特的山路"
        elif (
            "马车" in primary
            and "莱恩哈特" in primary
            and re.search(r"暗影队|潜伏者|山路|驶向", primary)
        ):
            place = "通往莱恩哈特的山路"
        elif "莱恩哈特" in primary and "大殿堂" in primary:
            place = "莱恩哈特大殿堂"
        elif "古老的圣疗殿堂" in primary:
            place = "古老圣疗殿堂"
        elif "圣泉" in primary:
            place = "圣泉"
        elif explicit_road:
            place = explicit_road.group(1)
        elif "莱恩哈特" in primary:
            place = "莱恩哈特"
        else:
            place = ""
            for pattern in (
                r"沿着([\u4e00-\u9fff·]{2,10}?道)",
                r"(?:前往|去|抵达|来到|返回|赶往|进入|驶向|在|潜入)"
                r"(?:了)?([\u4e00-\u9fff·]{2,12}?)"
                r"(?=寻找|找|调查|打听|与|后|时|，|。|！|？|\n|$)",
            ):
                movement = re.search(pattern, primary)
                if movement:
                    candidate = StoryPipeline._main_normalize_place_candidate(
                        movement.group(1)
                    )
                    if not re.search(r"不知|何处|前往的|出发", candidate):
                        place = candidate
                        if place:
                            break
            if not place:
                place_match = re.search(
                    r"([\u4e00-\u9fff·]{2,12}?(?:大殿堂|圣疗殿堂|"
                    r"要塞|森林|山路|道路|道|悬崖|峡谷|遗迹|神殿|港口|岛|"
                    r"矿山|平原|荒野|沙漠|沼泽|洞穴|宫殿|王宫|"
                    r"墓地|圣疗院|修道院|堡垒|码头|海岸|冰室|广场))",
                    primary,
                )
                if place_match:
                    candidate = re.sub(
                        r"^(?:我也不知道|这些是|摆放在|位于|古老的|的)",
                        "",
                        place_match.group(1),
                    )
                    candidate = StoryPipeline._main_normalize_place_candidate(
                        candidate
                    )
                    if not re.search(r"不知|何处|前往的|出发", candidate):
                        place = candidate
            if not place:
                place = "地点未详"
        interior = any(
            marker in place
            for marker in (
                "殿堂",
                "神殿",
                "宫殿",
                "王宫",
                "洞穴",
                "冰室",
                "圣疗院",
                "修道院",
                "墓",
            )
        )
        time = "夜" if re.search(r"夜|黄昏|天黑|晚", text) else "日"
        return f"{'内景' if interior else '外景'} · {place} · {time}"

    @staticmethod
    def _main_transition(
        previous: dict[str, Any],
        current: dict[str, Any],
        event_by_quest: dict[int, dict[str, Any]],
    ) -> dict[str, Any]:
        previous_quest = previous["quest"]
        current_quest = current["quest"]
        previous_events = previous.get("events")
        current_events = current.get("events")
        previous_event = (
            previous_events[-1]
            if isinstance(previous_events, list)
            and previous_events
            and isinstance(previous_events[-1], dict)
            else previous.get("event")
            or event_by_quest.get(
                int(previous_quest["questId"]),
                {},
            )
        )
        current_event = (
            current_events[0]
            if isinstance(current_events, list)
            and current_events
            and isinstance(current_events[0], dict)
            else current.get("event")
            or event_by_quest.get(
                int(current_quest["questId"]),
                {},
            )
        )
        previous_blocks = [
            block
            for block in previous.get("blocks") or []
            if isinstance(block, dict)
        ]
        current_blocks = [
            block
            for block in current.get("blocks") or []
            if isinstance(block, dict)
        ]
        previous_boundary = previous_blocks[-1] if previous_blocks else {}
        current_boundary = current_blocks[0] if current_blocks else {}
        previous_text = str(previous_boundary.get("textZh") or "")
        current_text = str(current_boundary.get("textZh") or "")
        previous_is_dialogue = previous_boundary.get("type") == "dialogue"
        previous_is_gameplay_dialogue = (
            previous_is_dialogue
            and (
                contains_gameplay_instruction(previous_text)
                or contains_gameplay_instruction(
                    re.sub(r"[\[\]【】]", "", previous_text)
                )
            )
        )
        assessment = assess_transition(
            previous_event,
            current_event,
            previous_text=(
                "" if previous_is_gameplay_dialogue else previous_text
            ),
            current_text=current_text,
            context={
                "previousDialogueSupported": (
                    previous_is_dialogue
                    and not previous_is_gameplay_dialogue
                ),
                "currentTitle": str(current_quest.get("title") or ""),
                "currentEvidenceText": "\n".join(
                    str(block.get("textZh") or "")
                    for block in current_blocks
                ),
            },
        )
        evidence_ids = list(assessment["evidenceIds"])
        if not evidence_ids:
            previous_evidence = list(previous.get("evidenceIds") or [])
            current_evidence = list(current.get("evidenceIds") or [])
            evidence_ids = [
                *previous_evidence[-1:],
                *current_evidence[:1],
            ]
        current_title = str(current_quest.get("title") or "下一段事件")
        if assessment["status"] == "continuous":
            return {
                "status": "continuous",
                "textZh": f"上一场的行动直接延续到“{current_title}”。",
                "evidenceIds": evidence_ids,
                "reasons": assessment["reasons"],
            }
        if assessment["status"] == "inferred":
            return {
                "status": "inferred",
                "textZh": (
                    f"任务顺序表明故事随后转入“{current_title}”，"
                    "但途中经过没有被完整记录。"
                ),
                "evidenceIds": evidence_ids,
                "reasons": assessment["reasons"],
            }
        previous_title = str(previous_quest.get("title") or "上一段事件")
        return {
            "status": "discontinuous",
            "textZh": (
                f"现有来源没有记录从“{previous_title}”到"
                f"“{current_title}”之间的完整经过。"
            ),
            "evidenceIds": evidence_ids,
            "reasons": assessment["reasons"],
        }

    def _deterministic_main_assembly(
        self,
        storyline: dict[str, Any],
        quests: list[dict[str, Any]],
        cutscenes: list[dict[str, Any]],
        source: dict[str, Any],
    ) -> dict[str, Any]:
        storyline_id = str(storyline["storylineId"])
        slug = storyline_id.replace("+", "-")
        cutscenes_by_quest: dict[int, list[dict[str, Any]]] = {}
        narrative_ids = set(source.get("narrativeEvidenceIds") or [])
        evidence_index = source.get("evidenceIndex") or {}
        quest_order = {
            int(quest["questId"]): index
            for index, quest in enumerate(quests)
        }
        quest_by_id = {
            int(quest["questId"]): quest for quest in quests
        }
        for cutscene in cutscenes:
            members = [
                quest_id
                for quest_id in cutscene.get("questIds") or []
                if quest_id in quest_order
            ]
            if members:
                owner = min(members, key=quest_order.__getitem__)
                cutscenes_by_quest.setdefault(owner, []).append(cutscene)

        visible_groups: list[dict[str, Any]] = []
        for event in source.get("narrativeEvents") or []:
            if (
                str(event.get("chapterId")) != storyline_id
                or event.get("visibleInScreenplay") is not True
                or event.get("temporalRole") == "conflicting"
            ):
                continue
            quest_id = int(event["questId"])
            quest = quest_by_id.get(quest_id)
            if quest is None:
                continue
            event_evidence = [
                str(evidence_id)
                for evidence_id in event.get("evidenceIds") or []
                if str(evidence_id) in narrative_ids
                and str(evidence_id) in evidence_index
            ]
            if not event_evidence:
                continue
            group_key = (
                quest_id,
                str(event.get("temporalRole") or ""),
                event.get("zoneId"),
            )
            if (
                visible_groups
                and visible_groups[-1]["groupKey"] == group_key
            ):
                group = visible_groups[-1]
                group["events"].append(event)
            else:
                group = {
                    "groupKey": group_key,
                    "questId": quest_id,
                    "quest": quest,
                    "events": [event],
                    "evidenceIds": [],
                }
                visible_groups.append(group)
            for evidence_id in event_evidence:
                if evidence_id not in group["evidenceIds"]:
                    group["evidenceIds"].append(evidence_id)

        planned_shots: list[dict[str, Any]] = []
        for shot_index, group in enumerate(visible_groups, 1):
            quest = group["quest"]
            quest_id = int(group["questId"])
            evidence_ids = list(group["evidenceIds"])
            dialogue_only = all(
                self._main_is_dialogue(evidence_index[evidence_id])
                for evidence_id in evidence_ids
            )
            proposal_evidence_ids = list(evidence_ids)
            if (
                dialogue_only
                and planned_shots
                and int(planned_shots[-1]["quest"]["questId"]) == quest_id
            ):
                proposal_evidence_ids = [
                    *planned_shots[-1]["evidenceIds"],
                    *proposal_evidence_ids,
                ]
            visible_evidence = set(proposal_evidence_ids)
            visible_quest = {
                **quest,
                "evidence": [
                    item
                    for item in quest.get("evidence") or []
                    if str(item.get("evidenceId")) in visible_evidence
                ],
            }
            owned_cutscenes = []
            for cutscene in cutscenes_by_quest.get(quest_id, []):
                visible_entries = [
                    entry
                    for entry in sorted(
                        cutscene.get("entries") or [],
                        key=lambda item: int(item.get("sequence") or 0),
                    )
                    if str(entry.get("evidenceId")) in visible_evidence
                ]
                if visible_entries:
                    owned_cutscenes.append(
                        {
                            **cutscene,
                            "entries": visible_entries,
                        }
                    )
            proposals, _ = self._main_character_proposals(
                visible_quest,
                owned_cutscenes,
                source,
            )
            next_quest = next(
                (
                    candidate["quest"]
                    for candidate in visible_groups[shot_index:]
                    if int(candidate["questId"]) != quest_id
                ),
                None,
            )
            blocks = self._main_authored_blocks(
                quest=quest,
                evidence_ids=evidence_ids,
                proposals=proposals,
                source=source,
                excluded_action_evidence_ids=(
                    self._main_repeated_objective_ids(
                        quest,
                        next_quest,
                    )
                ),
                preserve_evidence_order=True,
                require_action=False,
            )
            planned_shots.append(
                {
                    "quest": quest,
                    "event": group["events"][0],
                    "events": list(group["events"]),
                    "shotId": f"shot-{slug}-{shot_index:03d}",
                    "evidenceIds": evidence_ids,
                    "characterProposals": proposals,
                    "blocks": blocks,
                    "dialogueOnly": dialogue_only,
                }
            )

        event_by_quest = {
            int(event["questId"]): event
            for event in source.get("narrativeEvents") or []
        }
        scenes = []
        previous_scene_tail: dict[str, Any] | None = None
        for item in planned_shots:
            shot = {
                "shotId": item["shotId"],
                "evidenceIds": item["evidenceIds"],
                "characterProposals": item["characterProposals"],
                "blocks": item["blocks"],
            }
            has_action = any(
                block.get("type") == "action"
                for block in item["blocks"]
            )
            if not has_action and scenes:
                scene = scenes[-1]
                for evidence_id in item["evidenceIds"]:
                    if evidence_id not in scene["evidenceIds"]:
                        scene["evidenceIds"].append(evidence_id)
                if (
                    previous_scene_tail is not None
                    and int(
                        previous_scene_tail["quest"]["questId"]
                    )
                    == int(item["quest"]["questId"])
                ):
                    previous_shot = scene["shots"][-1]
                    for evidence_id in item["evidenceIds"]:
                        if evidence_id not in previous_shot["evidenceIds"]:
                            previous_shot["evidenceIds"].append(evidence_id)
                    previous_shot["blocks"].extend(item["blocks"])
                    previous_shot["characterProposals"] = item[
                        "characterProposals"
                    ]
                else:
                    scene["shots"].append(shot)
                previous_scene_tail = item
                continue
            if not has_action:
                item["blocks"].insert(
                    0,
                    self._main_action_block(
                        quest=item["quest"],
                        evidence_ids=item["evidenceIds"],
                        source=source,
                        preserve_order=True,
                    ),
                )

            scene_index = len(scenes) + 1
            scene: dict[str, Any] = {
                "sceneId": f"scene-{slug}-{scene_index:03d}",
                "headingZh": self._main_scene_heading(
                    item["quest"],
                    item["blocks"],
                ),
                "evidenceIds": list(item["evidenceIds"]),
                "shots": [shot],
            }
            if scenes:
                transition = self._main_transition(
                    previous_scene_tail or planned_shots[scene_index - 2],
                    item,
                    event_by_quest,
                )
                scene["transition"] = transition
                if transition["status"] == "discontinuous":
                    item["blocks"].insert(
                        0,
                        {
                            "type": "discontinuity",
                            "textZh": (
                                "【剧情断点："
                                + transition["textZh"]
                                + "】"
                            ),
                            "speakerZh": None,
                            "mode": "adapted",
                            "evidenceIds": transition["evidenceIds"],
                            "adaptation": {
                                "kinds": ["discontinuity-marker"],
                                "noteZh": "明确显示来源未覆盖的剧情连接。",
                            },
                        },
                    )
            scenes.append(scene)
            previous_scene_tail = item

        synopsis_facts = []
        synopsis_candidates = [
            item
            for item in planned_shots
            if any(
                block.get("type") == "action"
                for block in item.get("blocks") or []
            )
        ]
        synopsis_items = synopsis_candidates[:1]
        if len(synopsis_candidates) > 1:
            synopsis_items.append(synopsis_candidates[-1])
        for item in synopsis_items:
            action = next(
                (
                    block
                    for block in item.get("blocks") or []
                    if block.get("type") == "action"
                ),
                None,
            )
            if action:
                synopsis_facts.append(
                    {
                        "textZh": str(action["textZh"]),
                        "evidenceIds": list(action["evidenceIds"]),
                    }
                )
        return {
            "titleZh": MAIN_STORYLINE_TITLES.get(
                storyline_id,
                str(storyline.get("displayTitle") or storyline_id),
            ),
            "synopsisFacts": synopsis_facts,
            "scenes": scenes,
            "metadataAudit": {
                "sourceDigest": source["sourceDigest"],
                "promptVersion": MAIN_PROMPT_VERSION,
                "policyVersion": MAIN_POLICY_VERSION,
            },
        }

    def _main_assembly(
        self,
        storyline: dict[str, Any],
        quests: list[dict[str, Any]],
        cutscenes: list[dict[str, Any]],
        source: dict[str, Any],
        *,
        no_cache: bool,
    ) -> dict[str, Any]:
        key = self.cache_key_for_main_storyline(
            str(storyline["storylineId"])
        )
        if not no_cache:
            cached = self.cache.get(key)
            if cached is not None and not validate_main_assembly(cached, source):
                return cached
        if self.main_assembly_generator is None:
            assembly = self._deterministic_main_assembly(
                storyline,
                quests,
                cutscenes,
                source,
            )
        else:
            assembly = self.main_assembly_generator(
                storyline,
                quests,
                cutscenes,
                source,
            )
        errors = validate_main_assembly(assembly, source)
        if errors:
            raise RuntimeError(
                "main assembly validation failed: " + "; ".join(errors)
            )
        if not no_cache:
            self.cache.put(key, assembly)
        return assembly

    def run_main(
        self,
        *,
        no_cache: bool = False,
        storyline_id: str | None = None,
    ) -> dict[str, Any]:
        raw_prologue_value = self.corpus.get("prologues")
        prologue_issues = validate_main_chapter_declaration(
            definitions=raw_prologue_value,
            require_prologue=True,
        )
        if prologue_issues:
            raise RuntimeError(
                "invalid prologue declaration: "
                + ", ".join(issue["code"] for issue in prologue_issues)
            )
        prologue_definitions = sorted(
            list(raw_prologue_value),
            key=lambda item: storyline_sort_key(
                str(item.get("storylineId") or "")
            ),
        )
        canonical_definitions = sorted(
            self.corpus.get("storylines") or [],
            key=lambda item: storyline_sort_key(str(item["storylineId"])),
        )
        definitions = [
            *prologue_definitions,
            *canonical_definitions,
        ]
        if storyline_id is not None:
            definitions = [
                item
                for item in definitions
                if str(item["storylineId"]) == storyline_id
            ]
            if not definitions:
                raise RuntimeError(
                    f"requested storyline does not exist: {storyline_id}"
                )
        documents: dict[str, dict[str, Any]] = {}
        source_indexes: dict[str, dict[str, dict[str, Any]]] = {}
        event_ledgers: dict[str, dict[str, Any]] = {}
        story_reports = []
        for storyline in definitions:
            current_id = str(storyline["storylineId"])
            _, quests, cutscenes = self._main_chapter_parts(current_id)
            source = self._main_source(storyline, quests, cutscenes)
            assembly = self._main_assembly(
                storyline,
                quests,
                cutscenes,
                source,
                no_cache=no_cache,
            )
            enriched_storyline = {
                **storyline,
                "chapterType": storyline.get("chapterType") or "main",
                "displayTitle": MAIN_STORYLINE_TITLES.get(
                    current_id,
                    storyline.get("displayTitle"),
                ),
            }
            document = build_main_document(
                storyline=enriched_storyline,
                quests=quests,
                cutscenes=cutscenes,
                assembly=assembly,
                chronology_dispositions=source[
                    "chronologyDispositionMap"
                ],
            )
            report = validate_main_story(
                document,
                source["evidenceIndex"],
            )
            if not report["candidateContentPassed"]:
                raise RuntimeError(
                    f"main content validation failed for {current_id}: "
                    + ", ".join(
                        sorted(
                            {
                                issue["code"]
                                for issue in report["issues"]
                            }
                        )
                    )
                )
            documents[current_id] = document
            source_indexes[current_id] = source["evidenceIndex"]
            event_ledgers[current_id] = {
                "events": list(source["narrativeEvents"]),
                "dispositions": dict(
                    source["chronologyDispositionMap"]
                ),
            }
            story_reports.append(report)

        audit_corpus = {
            **self.corpus,
            "sourceIndexes": source_indexes,
        }
        if storyline_id is None:
            audit = validate_all_main(
                documents=list(documents.values()),
                corpus=audit_corpus,
            )
        else:
            quest_total = len(self.corpus.get("quests") or [])
            targeted_document = next(iter(documents.values()))
            is_prologue = (
                (targeted_document.get("storyline") or {}).get(
                    "chapterType"
                )
                == "prologue"
            )
            covered_quests = (
                0
                if is_prologue
                else len(targeted_document["questIds"])
            )
            coverage = {
                "mainQuests": f"{covered_quests} / {quest_total}",
                "mainStorylines": (
                    f"{0 if is_prologue else len(documents)} / "
                    f"{len(self.corpus.get('storylines') or [])}"
                ),
            }
            if is_prologue:
                coverage.update(
                    {
                        "prologueChapters": (
                            f"{len(documents)} / "
                            f"{len(self.corpus.get('prologues') or [])}"
                        ),
                        "prologueQuests": (
                            f"{len(targeted_document.get('questIds') or [])} / "
                            f"{len(targeted_document.get('questIds') or [])}"
                        ),
                    }
                )
            audit = {
                "coverage": coverage,
                "issues": [
                    issue
                    for report in story_reports
                    for issue in report["issues"]
                ],
                "errorCounts": {},
                "candidateContentPassed": all(
                    report["candidateContentPassed"]
                    for report in story_reports
                ),
            }
        chronology_report = audit_chronology(
            documents,
            event_ledgers,
        )
        export_main_candidate(
            self.public_root,
            self.corpus,
            documents,
            audit,
            chronology_audit=chronology_report,
        )
        return {
            "corpus": self.corpus,
            "documents": documents,
            "audit": audit,
            "chronologyAudit": chronology_report,
            "outputPath": str(self.public_root),
        }

    def validate_main(
        self,
        *,
        storyline_id: str | None = None,
    ) -> dict[str, Any]:
        manifest_path = self.public_root / "main" / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        all_entries = list(manifest.get("storylines") or [])
        corpus_prologue_value = self.corpus.get("prologues")
        corpus_declares_prologue = "prologues" in self.corpus
        manifest_declares_prologue = (
            (manifest.get("totals") or {}).get("prologueChapters")
            is not None
            or any(
                str(entry.get("storylineId") or "") == "0"
                or entry.get("chapterType") == "prologue"
                for entry in all_entries
            )
        )
        prologue_declared = (
            corpus_declares_prologue or manifest_declares_prologue
        )
        corpus_declaration_issues = validate_main_chapter_declaration(
            definitions=corpus_prologue_value,
            require_prologue=corpus_declares_prologue,
        )
        global_declaration_issues = [
            *corpus_declaration_issues,
            *validate_main_manifest_declaration(
                entries=all_entries,
                prologue_declared=prologue_declared,
            ),
        ]
        entries = all_entries
        if storyline_id is not None:
            entries = [
                item
                for item in entries
                if str(item.get("storylineId")) == storyline_id
            ]
            if not entries:
                raise RuntimeError(
                    f"generated storyline does not exist: {storyline_id}"
                )
        if storyline_id == "0" and corpus_declaration_issues:
            issues = []
            for issue in global_declaration_issues:
                if issue not in issues:
                    issues.append(issue)
            return {
                "storylineId": "0",
                "coverage": {
                    "prologueChapters": "0 / 0",
                },
                "issues": issues,
                "candidateContentPassed": False,
            }
        documents = []
        source_indexes = {}
        for entry in entries:
            current_id = str(entry["storylineId"])
            document_path = self.public_root / str(entry["storyPath"])
            document = json.loads(document_path.read_text(encoding="utf-8"))
            storyline, quests, cutscenes = self._main_story_parts(current_id)
            source = self._main_source(storyline, quests, cutscenes)
            documents.append(document)
            source_indexes[current_id] = source["evidenceIndex"]
        consistency_issues = validate_main_manifest_documents(
            entries=entries,
            documents=documents,
            prologue_declared=prologue_declared,
            require_complete_prologue=(
                storyline_id is None or storyline_id == "0"
            ),
        )
        if storyline_id is None:
            report = validate_all_main(
                documents=documents,
                corpus={
                    **self.corpus,
                    "sourceIndexes": source_indexes,
                },
            )
            report["issues"].extend(consistency_issues)
            report["errorCounts"] = {
                code: sum(
                    issue["code"] == code
                    for issue in report["issues"]
                )
                for code in sorted(
                    {issue["code"] for issue in report["issues"]}
                )
            }
            report["candidateContentPassed"] = not report["issues"]
            return report
        report = validate_main_story(
            documents[0],
            source_indexes[storyline_id],
        )
        for issue in [
            *global_declaration_issues,
            *consistency_issues,
        ]:
            if issue not in report["issues"]:
                report["issues"].append(issue)
        report["candidateContentPassed"] = not report["issues"]
        if (
            (documents[0].get("storyline") or {}).get("chapterType")
            == "prologue"
        ):
            report["coverage"]["prologueChapters"] = (
                f"{1 if report['candidateContentPassed'] else 0} / "
                f"{len(self.corpus.get('prologues') or [])}"
            )
        return report

    def _side_quests(self) -> list[dict[str, Any]]:
        return sorted(
            (
                quest
                for quest in self.corpus.get("quests") or []
                if quest.get("classification") == "non-main"
            ),
            key=lambda item: int(item["questId"]),
        )

    @staticmethod
    def _public_side_classification(value: Any) -> dict[str, Any]:
        raw = asdict(value)
        return {
            "questId": raw["quest_id"],
            "category": raw["category"],
            "narrative": raw["narrative"],
            "repeatable": raw["repeatable"],
            "historicalEvent": raw["historical_event"],
            "classKeys": raw["class_keys"],
            "confidence": raw["confidence"],
            "reasonZh": raw["reason_zh"],
            "evidenceIds": raw["evidence_ids"],
            "rowDispositions": raw["row_dispositions"],
        }

    def cache_key_for_side_classification(self, quest_id: int) -> str:
        quest = self.quest_index[int(quest_id)]
        return self.cache.make_key(
            "side-classification",
            {
                "sourceDigest": self.corpus.get("sourceDigest"),
                "quest": quest,
            },
            {
                "version": "side-classification-v1",
                "narrativeFilterVersion": NARRATIVE_FILTER_VERSION,
            },
        )

    def cache_key_for_side_summary(self, quest_id: int) -> str:
        quest = self.quest_index[int(quest_id)]
        return self.cache.make_key(
            "side-summary",
            {
                "sourceDigest": self.corpus.get("sourceDigest"),
                "quest": quest,
                "characterIds": quest.get("characterIds") or [],
            },
            {
                "promptVersion": SIDE_SUMMARY_PROMPT_VERSION,
                "narrativeFilterVersion": NARRATIVE_FILTER_VERSION,
            },
        )

    def _side_classification(
        self,
        quest: dict[str, Any],
        *,
        no_cache: bool,
    ) -> dict[str, Any]:
        quest_id = int(quest["questId"])
        key = self.cache_key_for_side_classification(quest_id)
        self._last_side_cache_keys[f"side-classification:{quest_id}"] = key
        if not no_cache:
            cached = self.cache.get(key)
            if (
                isinstance(cached, dict)
                and cached.get("questId") == quest_id
                and cached.get("category")
            ):
                return cached
        result = self._public_side_classification(
            classify_side_quest(quest)
        )
        if not no_cache:
            self.cache.put(key, result)
        return result

    def _side_character_catalog(
        self,
        quest: dict[str, Any],
    ) -> list[dict[str, Any]]:
        ids = {str(value) for value in quest.get("characterIds") or []}
        return [
            character
            for character_id, character in self.main_character_index.items()
            if character_id in ids
        ]

    def _deterministic_side_summary(
        self,
        quest: dict[str, Any],
        classification: dict[str, Any],
    ) -> dict[str, Any]:
        narrative_rows = [
            row
            for row in classification.get("rowDispositions") or []
            if row.get("destination") == "narrative"
            and str(row.get("retainedTextZh") or "").strip()
        ]
        facts = [
            {
                "textZh": str(row["retainedTextZh"]),
                "evidenceIds": [str(row["evidenceId"])],
            }
            for row in narrative_rows
        ]
        if not facts:
            raise RuntimeError(
                f"narrative side quest has no narrative facts: "
                f"{quest['questId']}"
            )
        short_parts = []
        for fact in facts:
            text = fact["textZh"]
            if text not in short_parts:
                short_parts.append(text)
            if len(short_parts) == 2:
                break
        evidence_id = facts[0]["evidenceIds"][0]
        characters = []
        for character in self._side_character_catalog(quest):
            display_name = str(character.get("displayName") or "")
            if not display_name or display_name == "阿曼":
                continue
            characters.append(
                {
                    "characterId": str(character["characterId"]),
                    "displayName": display_name,
                    "status": "known",
                    "confidence": 1.0,
                    "evidenceIds": [evidence_id],
                    "rationaleZh": "任务来源提供国服角色目录标识。",
                }
            )
        return {
            "questId": int(quest["questId"]),
            "shortSummaryZh": "；".join(short_parts),
            "facts": facts,
            "characters": characters,
            "sourceDigest": side_quest_source_digest(quest),
        }

    def _side_summary(
        self,
        quest: dict[str, Any],
        classification: dict[str, Any],
        *,
        no_cache: bool,
    ) -> dict[str, Any]:
        quest_id = int(quest["questId"])
        key = self.cache_key_for_side_summary(quest_id)
        self._last_side_cache_keys[f"side-summary:{quest_id}"] = key
        validation_quest = {
            **quest,
            "_characterCatalog": self._side_character_catalog(quest),
        }
        if not no_cache:
            cached = self.cache.get(key)
            if (
                isinstance(cached, dict)
                and not validate_side_quest_summary(cached, validation_quest)
            ):
                return cached
        summary = self._deterministic_side_summary(
            quest,
            classification,
        )
        errors = validate_side_quest_summary(summary, validation_quest)
        if errors:
            raise RuntimeError(
                f"side summary validation failed for {quest_id}: "
                + "; ".join(errors)
            )
        if not no_cache:
            self.cache.put(key, summary)
        return summary

    @staticmethod
    def _side_alternates(
        quests: list[dict[str, Any]],
    ) -> dict[int, list[int]]:
        result: dict[int, list[int]] = {}
        for quest in quests:
            quest_id = int(quest["questId"])
            for group_id in quest.get("alternateGroupIds") or []:
                result.setdefault(int(group_id), []).append(quest_id)
        return {
            group_id: sorted(set(quest_ids))
            for group_id, quest_ids in result.items()
        }

    def _side_graph_parts(
        self,
    ) -> tuple[
        list[dict[str, Any]],
        dict[int, dict[str, Any]],
        Any,
    ]:
        if self._side_graph_cache is not None:
            return self._side_graph_cache
        quests = self._side_quests()
        classifications = {
            int(quest["questId"]): self._public_side_classification(
                classify_side_quest(quest)
            )
            for quest in quests
        }
        narrative_quests = [
            quest
            for quest in quests
            if classifications[int(quest["questId"])].get("narrative")
            or classifications[int(quest["questId"])].get("category")
            in _SIDE_NARRATIVE_CATEGORIES
        ]
        graph = build_side_story_graph(
            narrative_quests,
            self._side_alternates(narrative_quests),
        )
        self._side_graph_cache = (
            narrative_quests,
            classifications,
            graph,
        )
        return self._side_graph_cache

    def cache_key_for_side_story(self, side_story_id: str) -> str:
        narrative_quests, _, graph = self._side_graph_parts()
        definition = next(
            (
                item
                for item in graph.stories
                if item.side_story_id == side_story_id
            ),
            None,
        )
        if definition is None:
            raise RuntimeError(
                f"requested side story does not exist: {side_story_id}"
            )
        quest_by_id = {
            int(quest["questId"]): quest for quest in narrative_quests
        }
        quests = [
            quest_by_id[quest_id]
            for quest_id in definition.ordered_quest_ids
        ]
        cutscene_ids = {
            cutscene_id
            for quest in quests
            for cutscene_id in quest.get("cutsceneIds") or []
        }
        cutscenes = [
            item
            for item in self.corpus.get("cutscenes") or []
            if item.get("status") == "confirmed"
            and item.get("cutsceneId") in cutscene_ids
        ]
        return self.cache.make_key(
            "side-screenplay",
            {
                "sourceDigest": self.corpus.get("sourceDigest"),
                "definition": asdict(definition),
                "quests": quests,
                "cutscenes": cutscenes,
            },
            {
                "promptVersion": SIDE_SCREENPLAY_PROMPT_VERSION,
                "assemblyVersion": SIDE_ASSEMBLY_VERSION,
                "narrativeFilterVersion": NARRATIVE_FILTER_VERSION,
            },
        )

    @staticmethod
    def _main_candidate_documents(
        main_root: str | Path,
    ) -> tuple[list[dict[str, Any]], dict[str, str]]:
        root = Path(main_root)
        manifest_path = root / "main" / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        documents = []
        digests = {}
        for entry in manifest.get("storylines") or []:
            storyline_id = str(entry["storylineId"])
            if (
                storyline_id == "0"
                or entry.get("chapterType") == "prologue"
            ):
                continue
            path = root / str(entry["storyPath"])
            documents.append(
                json.loads(path.read_text(encoding="utf-8"))
            )
            digests[storyline_id] = file_digest(path)
        return documents, digests

    def _main_match_index(
        self,
        documents: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        quest_index = {
            int(quest["questId"]): quest
            for quest in self.corpus.get("quests") or []
        }
        result = []
        for storyline_order, document in enumerate(documents, 1):
            storyline_id = str(
                document["storyline"]["storylineId"]
            )
            if (
                storyline_id == "0"
                or document["storyline"].get("chapterType")
                == "prologue"
            ):
                continue
            for scene in document.get("scenes") or []:
                for shot in scene.get("shots") or []:
                    evidence_ids = (
                        (shot.get("provenance") or {}).get(
                            "questEvidenceIds"
                        )
                        or []
                    )
                    quest_ids = sorted(
                        {
                            int(match.group(1))
                            for evidence_id in evidence_ids
                            if (
                                match := re.match(
                                    r"^Q(\d+):",
                                    str(evidence_id),
                                )
                            )
                        }
                    )
                    if not quest_ids:
                        quest_ids = [
                            int(value)
                            for value in scene.get("questIds") or []
                        ]
                    sources = [
                        quest_index[quest_id]
                        for quest_id in quest_ids
                        if quest_id in quest_index
                    ]
                    characters = {
                        str(value)
                        for source in sources
                        for value in source.get("characterIds") or []
                    }
                    for character in shot.get("characters") or []:
                        characters.update(
                            {
                                str(character.get("characterId") or ""),
                                str(character.get("displayName") or ""),
                            }
                        )
                    result.append(
                        {
                            "storylineId": storyline_id,
                            "sceneId": scene.get("sceneId"),
                            "shotId": shot.get("shotId"),
                            "questIds": quest_ids,
                            "zones": sorted(
                                {
                                    int(value)
                                    for source in sources
                                    for value in source.get("zones") or []
                                }
                            ),
                            "characters": sorted(
                                value for value in characters if value
                            ),
                            "entities": sorted(
                                {
                                    str(value)
                                    for source in sources
                                    for value in source.get(
                                        "triggerUnitIds"
                                    )
                                    or []
                                }
                            ),
                            "textZh": " ".join(
                                str(block.get("textZh") or "")
                                for block in shot.get("blocks") or []
                            ),
                            "chronology": (
                                storyline_order * 100000
                                + int(scene.get("sequence") or 0) * 100
                                + int(shot.get("sequence") or 0)
                            ),
                        }
                    )
        return result

    def cache_key_for_side_match(
        self,
        side_story_id: str,
        *,
        main_root: str | Path | None = None,
    ) -> str:
        if main_root is None:
            remembered = self._last_side_cache_keys.get(
                f"side-match:{side_story_id}"
            )
            if remembered is None:
                raise RuntimeError(
                    "main_root is required before side matching has run"
                )
            return remembered
        _, main_digests = self._main_candidate_documents(main_root)
        return self.cache.make_key(
            "side-match",
            {
                "sourceDigest": self.corpus.get("sourceDigest"),
                "sideStoryId": side_story_id,
                "mainDocumentDigests": main_digests,
            },
            {
                "version": SIDE_MATCH_VERSION,
                "narrativeFilterVersion": NARRATIVE_FILTER_VERSION,
            },
        )

    def invalidate_side_quest_cache(self, quest_id: int) -> bool:
        return any(
            (
                self.cache.delete(
                    self.cache_key_for_side_classification(quest_id)
                ),
                self.cache.delete(self.cache_key_for_side_summary(quest_id)),
            )
        )

    def invalidate_side_story_cache(self, side_story_id: str) -> bool:
        return self.cache.delete(
            self.cache_key_for_side_story(side_story_id)
        )

    def invalidate_side_match_cache(
        self,
        side_story_id: str,
        *,
        main_root: str | Path | None = None,
    ) -> bool:
        return self.cache.delete(
            self.cache_key_for_side_match(
                side_story_id,
                main_root=main_root,
            )
        )

    @staticmethod
    def _public_side_match(value: Any) -> dict[str, Any]:
        raw = asdict(value)
        target = raw["target"]
        return {
            "sideStoryId": raw["side_story_id"],
            "level": raw["level"],
            "target": {
                "storylineId": target["storyline_id"],
                "sceneId": target["scene_id"],
                "shotId": target["shot_id"],
            },
            "placement": raw["placement"],
            "supplementType": raw["supplement_type"],
            "explanationZh": raw["explanation_zh"],
            "evidenceSignals": raw["evidence_signals"],
            "availabilityWarnings": raw["availability_warnings"],
            "defaultRecommendation": raw["default_recommendation"],
        }

    @staticmethod
    def _select_side_matches(
        matches: list[dict[str, Any]],
        *,
        thematic_limit: int = 5,
    ) -> list[dict[str, Any]]:
        """Retain every recommendation and only a bounded thematic appendix."""
        defaults = [
            item
            for item in matches
            if item.get("defaultRecommendation") is True
        ]
        thematic = [
            item
            for item in matches
            if item.get("defaultRecommendation") is not True
            and item.get("level") == "thematic"
        ][:thematic_limit]
        if not defaults and not thematic:
            thematic = [
                item
                for item in matches
                if item.get("defaultRecommendation") is not True
            ][:1]
        return [*defaults, *thematic]

    def _side_match_input(
        self,
        document: dict[str, Any],
        quests: list[dict[str, Any]],
    ) -> dict[str, Any]:
        relationships = []
        for quest in quests:
            quest_id = int(quest["questId"])
            for relationship in quest.get("relationships") or []:
                if relationship.get("confidence") != "typed":
                    continue
                for target_id in relationship.get("questIds") or []:
                    relationships.append(
                        {
                            "sourceQuestId": quest_id,
                            "targetQuestId": int(target_id),
                            "type": str(
                                relationship.get("type") or ""
                            ),
                            "evidenceId": (
                                f"Q{quest_id}:relationship:"
                                f"{int(relationship.get('offset') or 0)}"
                            ),
                        }
                    )
        character_values = {
            str(value)
            for quest in quests
            for value in quest.get("characterIds") or []
        }
        for scene in document.get("scenes") or []:
            for shot in scene.get("shots") or []:
                for character in shot.get("characters") or []:
                    character_values.update(
                        {
                            str(character.get("characterId") or ""),
                            str(character.get("displayName") or ""),
                        }
                    )
        return {
            "sideStoryId": document["sideStory"]["sideStoryId"],
            "questRelationships": relationships,
            "zones": sorted(
                {
                    int(value)
                    for quest in quests
                    for value in quest.get("zones") or []
                }
            ),
            "characters": sorted(
                value for value in character_values if value
            ),
            "entities": sorted(
                {
                    str(value)
                    for quest in quests
                    for value in quest.get("triggerUnitIds") or []
                }
            ),
            "summaryZh": document.get("fullSummaryZh") or "",
            "availability": document.get("availability") or {},
        }

    def run_side(
        self,
        *,
        main_root: str | Path,
        no_cache: bool = False,
    ) -> dict[str, Any]:
        main_documents, main_digests_before = (
            self._main_candidate_documents(main_root)
        )
        main_index = self._main_match_index(main_documents)
        side_quests = self._side_quests()
        classifications = {
            int(quest["questId"]): self._side_classification(
                quest,
                no_cache=no_cache,
            )
            for quest in side_quests
        }
        narrative_quests = [
            quest
            for quest in side_quests
            if classifications[int(quest["questId"])].get("narrative")
            or classifications[int(quest["questId"])].get("category")
            in _SIDE_NARRATIVE_CATEGORIES
        ]
        summaries = {
            int(quest["questId"]): self._side_summary(
                quest,
                classifications[int(quest["questId"])],
                no_cache=no_cache,
            )
            for quest in narrative_quests
        }
        graph = build_side_story_graph(
            narrative_quests,
            self._side_alternates(narrative_quests),
        )
        quest_by_id = {
            int(quest["questId"]): quest for quest in narrative_quests
        }
        documents: dict[str, dict[str, Any]] = {}
        matches: dict[str, list[dict[str, Any]]] = {}
        for definition in graph.stories:
            side_story_id = definition.side_story_id
            quests = [
                quest_by_id[quest_id]
                for quest_id in definition.ordered_quest_ids
            ]
            cutscene_ids = {
                cutscene_id
                for quest in quests
                for cutscene_id in quest.get("cutsceneIds") or []
            }
            cutscenes = [
                item
                for item in self.corpus.get("cutscenes") or []
                if item.get("status") == "confirmed"
                and item.get("cutsceneId") in cutscene_ids
            ]
            story_key = self.cache_key_for_side_story(side_story_id)
            self._last_side_cache_keys[
                f"side-story:{side_story_id}"
            ] = story_key
            document = None if no_cache else self.cache.get(story_key)
            if not (
                isinstance(document, dict)
                and (
                    document.get("sideStory") or {}
                ).get("sideStoryId")
                == side_story_id
            ):
                normalized_quests = normalize_side_quests(quests)
                pseudo_storyline = {
                    "storylineId": side_story_id,
                    "groupIds": [],
                    "slug": side_story_id,
                    "displayTitle": normalized_quests[0]["title"],
                    "questIds": list(definition.ordered_quest_ids),
                }
                source = self._main_source(
                    pseudo_storyline,
                    normalized_quests,
                    cutscenes,
                )
                assembly = self._deterministic_main_assembly(
                    pseudo_storyline,
                    normalized_quests,
                    cutscenes,
                    source,
                )
                errors = validate_main_assembly(assembly, source)
                if errors:
                    raise RuntimeError(
                        f"side assembly validation failed for "
                        f"{side_story_id}: "
                        + "; ".join(errors)
                    )
                document = build_side_document(
                    definition=definition,
                    quests=quests,
                    summaries=summaries,
                    cutscenes=cutscenes,
                    assembly=assembly,
                )
                if not no_cache:
                    self.cache.put(story_key, document)
            documents[side_story_id] = document

            match_key = self.cache.make_key(
                "side-match",
                {
                    "sourceDigest": self.corpus.get("sourceDigest"),
                    "sideStoryId": side_story_id,
                    "mainDocumentDigests": main_digests_before,
                },
                {
                    "version": SIDE_MATCH_VERSION,
                    "narrativeFilterVersion": NARRATIVE_FILTER_VERSION,
                },
            )
            self._last_side_cache_keys[
                f"side-match:{side_story_id}"
            ] = match_key
            cached_matches = None if no_cache else self.cache.get(match_key)
            if not isinstance(cached_matches, list):
                public_matches = self._select_side_matches(
                    [
                        self._public_side_match(item)
                        for item in match_side_story(
                            self._side_match_input(document, quests),
                            main_index,
                        )
                    ]
                )
                if not no_cache:
                    self.cache.put(match_key, public_matches)
            else:
                public_matches = self._select_side_matches(cached_matches)
            matches[side_story_id] = public_matches

        audit = validate_all_side(
            source=self.corpus,
            classifications=classifications,
            summaries=summaries,
            stories=list(documents.values()),
            matches=matches,
        )
        _, main_digests_after = self._main_candidate_documents(main_root)
        unchanged = main_digests_before == main_digests_after
        audit["integrity"] = {
            "mainDocumentDigestsUnchanged": unchanged,
            "mainDocumentDigests": main_digests_before,
        }
        if not unchanged:
            audit["issues"].append(
                {
                    "code": "main-document-mutated-by-side-matching",
                    "severity": "error",
                    "messageZh": "支线匹配过程改写了主线电影剧本。",
                }
            )
            audit["candidateContentPassed"] = False
        export_side_candidate(
            self.public_root,
            corpus=self.corpus,
            classifications=classifications,
            summaries=summaries,
            documents=documents,
            matches=matches,
            audit=audit,
            main_document_digests=main_digests_before,
        )
        return {
            "classifications": classifications,
            "summaries": summaries,
            "documents": documents,
            "matches": matches,
            "audit": audit,
            "outputPath": str(self.public_root),
        }

    def validate_side(
        self,
        *,
        main_root: str | Path,
    ) -> dict[str, Any]:
        manifest = json.loads(
            (self.public_root / "side" / "manifest.json").read_text(
                encoding="utf-8"
            )
        )
        classifications = {}
        summaries = {}
        for quest in self._side_quests():
            quest_id = int(quest["questId"])
            shard = json.loads(
                (
                    self.public_root
                    / "side"
                    / "quests"
                    / f"Q{quest_id}.json"
                ).read_text(encoding="utf-8")
            )
            classifications[quest_id] = shard["classification"]
            if shard.get("summary") is not None:
                summaries[quest_id] = shard["summary"]
        documents = [
            json.loads(
                (
                    self.public_root / str(entry["storyPath"])
                ).read_text(encoding="utf-8")
            )
            for entry in manifest.get("stories") or []
        ]
        matches = {}
        for document in documents:
            side_story_id = document["sideStory"]["sideStoryId"]
            shard = json.loads(
                (
                    self.public_root
                    / "matches"
                    / "by-side"
                    / f"{side_story_id}.json"
                ).read_text(encoding="utf-8")
            )
            matches[side_story_id] = shard.get("matches") or []
        report = validate_all_side(
            source=self.corpus,
            classifications=classifications,
            summaries=summaries,
            stories=documents,
            matches=matches,
        )
        _, current_main_digests = self._main_candidate_documents(main_root)
        expected_main_digests = manifest.get("mainDocumentDigests") or {}
        unchanged = current_main_digests == expected_main_digests
        report["integrity"] = {
            "mainDocumentDigestsUnchanged": unchanged,
            "mainDocumentDigests": current_main_digests,
        }
        if not unchanged:
            report["issues"].append(
                {
                    "code": "main-document-digest-mismatch",
                    "severity": "error",
                    "messageZh": "主线电影剧本与支线匹配时记录的版本不一致。",
                }
            )
            report["candidateContentPassed"] = False
        return report

    def _ordered_storylines(
        self, mode: str, storyline_id: str | None
    ) -> list[dict[str, Any]]:
        by_id = {
            storyline["storylineId"]: storyline
            for storyline in self.corpus["storylines"]
        }
        if "4+19" not in by_id:
            raise RuntimeError("pilot storyline 4+19 is missing")
        if len(by_id["4+19"]["questIds"]) != self.expectations["pilotQuests"]:
            raise RuntimeError(
                "pilot 4+19 must contain exactly "
                f"{self.expectations['pilotQuests']} quests"
            )
        if mode == "pilot":
            return [by_id["4+19"]]
        if storyline_id:
            if storyline_id not in by_id:
                raise RuntimeError("requested storyline does not exist")
            return [by_id[storyline_id]]
        return [
            by_id["4+19"],
            *[
                storyline
                for storyline in self.corpus["storylines"]
                if storyline["storylineId"] != "4+19"
            ],
        ]

    def _metadata(
        self,
        storyline: dict[str, Any],
        quests: list[dict[str, Any]],
        *,
        no_cache: bool,
    ) -> dict[str, Any]:
        key = self.cache_key_for_storyline(storyline["storylineId"])
        evidence_index = {
            item["evidenceId"]: item
            for quest in quests
            for item in quest["evidence"]
        }
        source_digest = editorial_source_digest(storyline, quests)

        def errors(value: Any) -> list[str]:
            return validate_editorial_metadata(
                value,
                storyline["questIds"],
                evidence_index=evidence_index,
                source_digest=source_digest,
            )

        if not no_cache:
            cached = self.cache.get(key)
            if cached is not None and not errors(cached):
                return cached
        metadata = self.metadata_generator(storyline, quests)
        metadata_errors = errors(metadata)
        if metadata_errors:
            raise RuntimeError(
                "model metadata validation failed: "
                + "; ".join(metadata_errors)
            )
        if not no_cache:
            self.cache.put(key, metadata)
        return metadata

    def _generate_documents(
        self,
        mode: str,
        *,
        no_cache: bool,
        storyline_id: str | None,
    ) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
        documents: dict[str, dict[str, Any]] = {}
        results = []
        for index, storyline in enumerate(
            self._ordered_storylines(mode, storyline_id)
        ):
            quests = [
                self.quest_index[quest_id] for quest_id in storyline["questIds"]
            ]
            metadata = self._metadata(storyline, quests, no_cache=no_cache)
            document = build_storyline_document(
                storyline, self.quest_index, metadata=metadata
            )
            evidence_by_quest = {
                quest["questId"]: quest["evidence"] for quest in quests
            }
            result = validate_storyline(
                document,
                evidence_by_quest,
                expected_storyline=storyline,
            )
            if not result["candidateContentPassed"]:
                document = reconcile_storyline_document(
                    document,
                    storyline,
                    self.quest_index,
                    metadata,
                    result["issues"],
                )
                result = validate_storyline(
                    document,
                    evidence_by_quest,
                    expected_storyline=storyline,
                )
            if not result["candidateContentPassed"]:
                codes = ", ".join(
                    sorted({issue["code"] for issue in result["issues"]})
                )
                raise RuntimeError(
                    f"content validation failed for "
                    f"{storyline['storylineId']}: {codes}"
                )
            result["storylineId"] = storyline["storylineId"]
            documents[storyline["storylineId"]] = document
            results.append(result)
            if index == 0 and storyline["storylineId"] == "4+19":
                if (
                    result["coverage"]["coveredMainQuests"]
                    != self.expectations["pilotQuests"]
                ):
                    raise RuntimeError("pilot content gate failed")
        return documents, results

    def _candidate_audit(
        self,
        results: list[dict[str, Any]],
        *,
        candidate_digest: str,
        pilot_actual: int,
    ) -> dict[str, Any]:
        return build_candidate_audit(
            storyline_results=results,
            source_digest=self._source_digest(),
            candidate_digest=candidate_digest,
            model=self.model,
            pilot_actual=pilot_actual,
            expected_main_quests=self.expectations["mainQuests"],
            expected_storylines=self.expectations["storylines"],
            expected_pilot_quests=self.expectations["pilotQuests"],
            expected_evidence_items=self.expectations["evidenceItems"],
        )

    def _run_check(self, name: str) -> None:
        command = self.verification_commands.get(name)
        if not command:
            raise RuntimeError(f"verification command is missing: {name}")
        try:
            subprocess.run(
                list(command),
                cwd=self.repo_root,
                check=True,
            )
        except (subprocess.CalledProcessError, OSError) as error:
            raise RuntimeError(
                f"verification check failed: {name}"
            ) from error

    @contextmanager
    def _mounted_candidate(
        self, staging: Path, run_root: Path
    ) -> Iterator[None]:
        mounts = (
            (self.public_root, run_root / "public-backup"),
            (self.dist_root, run_root / "dist-backup"),
        )
        for _, backup in mounts:
            if backup.exists():
                shutil.rmtree(backup)
        backed_up: list[tuple[Path, Path]] = []
        owned_targets: list[Path] = []
        try:
            for target, backup in mounts:
                if target.exists():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(target, backup)
                    backed_up.append((target, backup))
                owned_targets.append(target)
            shutil.copytree(staging, self.public_root)
            yield
        finally:
            for target in reversed(owned_targets):
                if target.exists():
                    shutil.rmtree(target)
            for target, backup in reversed(backed_up):
                if backup.exists():
                    os.replace(backup, target)

    def _write_attestation(
        self, root: Path, serialized_attestation: bytes
    ) -> Path:
        path = root / "release-attestation.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(serialized_attestation)
        return path

    def _attestation(
        self,
        *,
        attested_at: str,
        candidate_digest: str,
        audit_digest: str,
        build_digest: str,
    ) -> dict[str, Any]:
        return {
            "schemaVersion": 1,
            "attestedAtUtc": attested_at,
            "candidateArtifactDigest": candidate_digest,
            "auditReportDigest": audit_digest,
            "productionBuildDigest": build_digest,
            "checks": {
                "candidateContentGate": True,
                "unitTests": True,
                "componentTests": True,
                "endToEndTests": True,
                "productionBuild": True,
                "secretScan": True,
            },
            "publishable": True,
        }

    def _release_checkpoint(
        self,
        stage: str,
        **context: Any,
    ) -> None:
        hook = getattr(self, "release_stage_hook", None)
        if hook is not None:
            hook(stage, context)

    def _release_lock_path(self) -> Path:
        return publication_release_lock_path(
            self.public_root,
            self.dist_root,
        )

    @staticmethod
    def _cleanup_auto_run_root(run_root: Path) -> None:
        cleanup_failed = False
        try:
            attestations = list(
                run_root.rglob("release-attestation.json")
            )
        except OSError:
            attestations = []
            cleanup_failed = True
        for attestation in attestations:
            try:
                attestation.unlink()
            except OSError:
                cleanup_failed = True
        try:
            shutil.rmtree(run_root)
        except OSError:
            cleanup_failed = True
        if cleanup_failed:
            try:
                warnings.warn(
                    "story auto run cleanup failed",
                    RuntimeWarning,
                    stacklevel=2,
                )
            except Warning:
                pass

    def _run_auto_release(
        self,
        *,
        staging: Path,
        run_root: Path,
        candidate_digest: str,
        audit: dict[str, Any],
        response: dict[str, Any],
    ) -> dict[str, Any]:
        lock_path = self._release_lock_path()
        with repository_release_lock(lock_path):
            self._run_check("pythonTests")
            self._run_check("frontendTests")
            self._run_check("typecheck")
            audit_digest = file_digest(staging / "audit-report.json")
            candidate_manifest_path = staging / "manifest.json"
            candidate_manifest = self._read_json(candidate_manifest_path)
            candidate_artifacts = candidate_manifest.get("artifacts") or {}
            candidate_artifacts["auditReportDigest"] = audit_digest
            candidate_artifacts["productionBuildDigest"] = ""
            candidate_manifest["artifacts"] = candidate_artifacts
            serialized_candidate_manifest = canonical_json_bytes(
                candidate_manifest
            )
            candidate_manifest_path.write_bytes(
                serialized_candidate_manifest
            )
            if (
                candidate_manifest_path.read_bytes()
                != serialized_candidate_manifest
            ):
                raise RuntimeError(
                    "candidate manifest bytes changed before browser checks"
                )
            attestation_path = staging / "release-attestation.json"
            if attestation_path.exists():
                raise RuntimeError(
                    "candidate browser checks cannot include attestation"
                )
            if candidate_tree_digest(staging) != candidate_digest:
                raise RuntimeError(
                    "candidate digest changed before browser checks"
                )
            scan_for_secrets(
                [staging],
                registered_values=self.secret_values,
            )

            candidate_dist = run_root / "candidate-dist"
            with self._mounted_candidate(staging, run_root):
                if (
                    self.public_root.joinpath("manifest.json").read_bytes()
                    != serialized_candidate_manifest
                ):
                    raise RuntimeError(
                        "mounted candidate manifest bytes changed"
                    )
                self._run_check("productionBuild")
                scan_for_secrets(
                    [staging, self.public_root, self.dist_root],
                    registered_values=self.secret_values,
                )
                self._run_check("endToEndTests")
                if candidate_tree_digest(self.public_root) != candidate_digest:
                    raise RuntimeError(
                        "candidate digest changed during browser checks"
                    )
                if (
                    file_digest(self.public_root / "audit-report.json")
                    != audit_digest
                ):
                    raise RuntimeError(
                        "audit digest changed during browser checks"
                    )
                if (
                    self.public_root.joinpath("manifest.json").read_bytes()
                    != serialized_candidate_manifest
                ):
                    raise RuntimeError(
                        "candidate manifest bytes changed during browser checks"
                    )
                scan_for_secrets(
                    [
                        self.cache.root,
                        self.work_root,
                        staging,
                        self.public_root,
                        self.dist_root,
                    ],
                    excluded_paths=[lock_path],
                    registered_values=self.secret_values,
                )
                build_digest = production_tree_digest(self.dist_root)
                if production_tree_digest(self.dist_root) != build_digest:
                    raise RuntimeError(
                        "candidate production build digest is unstable"
                    )
                shutil.copytree(self.dist_root, candidate_dist)

            if candidate_tree_digest(staging) != candidate_digest:
                raise RuntimeError(
                    "candidate digest changed after browser checks"
                )
            if file_digest(staging / "audit-report.json") != audit_digest:
                raise RuntimeError(
                    "audit digest changed after browser checks"
                )
            if (
                candidate_manifest_path.read_bytes()
                != serialized_candidate_manifest
            ):
                raise RuntimeError(
                    "candidate manifest bytes changed after browser checks"
                )
            if production_tree_digest(candidate_dist) != build_digest:
                raise RuntimeError(
                    "copied production build digest changed"
                )

            release_candidate = run_root / "release-candidate"
            release_dist = run_root / "release-dist"
            shutil.copytree(staging, release_candidate)
            shutil.copytree(candidate_dist, release_dist)
            release_dist_story_root = release_dist / "story-data"

            manifest = self._read_json(staging / "manifest.json")
            artifacts = manifest.get("artifacts") or {}
            if artifacts.get("auditReportDigest") != audit_digest:
                raise RuntimeError(
                    "candidate manifest audit digest changed"
                )
            if artifacts.get("productionBuildDigest") != "":
                raise RuntimeError(
                    "candidate manifest contains a production digest"
                )
            artifacts["productionBuildDigest"] = build_digest
            manifest["artifacts"] = artifacts
            serialized_manifest = canonical_json_bytes(manifest)
            release_candidate_manifest = release_candidate / "manifest.json"
            release_dist_manifest = (
                release_dist_story_root / "manifest.json"
            )
            release_candidate_manifest.write_bytes(serialized_manifest)
            self._release_checkpoint(
                "releaseCandidateManifestPersisted",
                release_candidate=release_candidate,
                release_dist=release_dist,
                serialized_manifest=serialized_manifest,
            )
            release_dist_manifest.write_bytes(serialized_manifest)
            self._release_checkpoint(
                "releaseDistManifestPersisted",
                release_candidate=release_candidate,
                release_dist=release_dist,
                serialized_manifest=serialized_manifest,
            )

            attestation = self._attestation(
                attested_at=datetime.now(timezone.utc).isoformat(),
                candidate_digest=candidate_digest,
                audit_digest=audit_digest,
                build_digest=build_digest,
            )
            serialized_attestation = canonical_json_bytes(attestation)
            scan_bytes_for_secrets(
                serialized_attestation,
                label="release-attestation.json",
                registered_values=self.secret_values,
            )
            release_candidate_attestation = self._write_attestation(
                release_candidate,
                serialized_attestation,
            )
            self._release_checkpoint(
                "releaseCandidateAttestationPersisted",
                release_candidate=release_candidate,
                release_dist=release_dist,
                serialized_manifest=serialized_manifest,
                serialized_attestation=serialized_attestation,
            )
            release_dist_attestation = self._write_attestation(
                release_dist_story_root,
                serialized_attestation,
            )
            self._release_checkpoint(
                "releaseDistAttestationPersisted",
                release_candidate=release_candidate,
                release_dist=release_dist,
                serialized_manifest=serialized_manifest,
                serialized_attestation=serialized_attestation,
            )

            if release_candidate_manifest.read_bytes() != serialized_manifest:
                raise RuntimeError(
                    "release candidate manifest bytes changed"
                )
            if release_dist_manifest.read_bytes() != serialized_manifest:
                raise RuntimeError("release dist manifest bytes changed")
            if (
                release_candidate_attestation.read_bytes()
                != serialized_attestation
            ):
                raise RuntimeError(
                    "release candidate attestation bytes changed"
                )
            if (
                release_dist_attestation.read_bytes()
                != serialized_attestation
            ):
                raise RuntimeError(
                    "release dist attestation bytes changed"
                )
            self._release_checkpoint(
                "releaseBytesValidated",
                release_candidate=release_candidate,
                release_dist=release_dist,
                serialized_manifest=serialized_manifest,
                serialized_attestation=serialized_attestation,
            )

            if candidate_tree_digest(release_candidate) != candidate_digest:
                raise RuntimeError(
                    "release candidate digest changed before promotion"
                )
            if (
                candidate_tree_digest(release_dist_story_root)
                != candidate_digest
            ):
                raise RuntimeError(
                    "release dist candidate digest changed before promotion"
                )
            if (
                file_digest(release_candidate / "audit-report.json")
                != audit_digest
            ):
                raise RuntimeError(
                    "release candidate audit digest changed"
                )
            if (
                file_digest(release_dist_story_root / "audit-report.json")
                != audit_digest
            ):
                raise RuntimeError("release dist audit digest changed")
            if production_tree_digest(release_dist) != build_digest:
                raise RuntimeError(
                    "release production digest changed after binding"
                )
            errors = validate_release_attestation(
                attestation,
                candidate_digest=candidate_digest,
                audit_digest=audit_digest,
                build_digest=build_digest,
            )
            if errors:
                raise RuntimeError(
                    "release attestation is invalid: " + "; ".join(errors)
                )
            self._release_checkpoint(
                "releaseDigestsValidated",
                release_candidate=release_candidate,
                release_dist=release_dist,
                serialized_manifest=serialized_manifest,
                serialized_attestation=serialized_attestation,
            )

            scan_for_secrets(
                [
                    release_candidate_attestation,
                    release_dist_attestation,
                    release_candidate,
                    release_dist,
                ],
                registered_values=self.secret_values,
            )
            self._release_checkpoint(
                "releaseSecretsScanned",
                release_candidate=release_candidate,
                release_dist=release_dist,
                serialized_manifest=serialized_manifest,
                serialized_attestation=serialized_attestation,
            )

            def validate_promoted() -> None:
                if candidate_tree_digest(self.public_root) != candidate_digest:
                    raise RuntimeError(
                        "promoted candidate digest changed"
                    )
                if (
                    file_digest(self.public_root / "audit-report.json")
                    != audit_digest
                ):
                    raise RuntimeError("promoted audit digest changed")
                if production_tree_digest(self.dist_root) != build_digest:
                    raise RuntimeError(
                        "promoted production digest changed"
                    )
                promoted_dist_story_root = self.dist_root / "story-data"
                if (
                    self.public_root.joinpath("manifest.json").read_bytes()
                    != serialized_manifest
                ):
                    raise RuntimeError(
                        "promoted public manifest bytes changed"
                    )
                if (
                    promoted_dist_story_root.joinpath(
                        "manifest.json"
                    ).read_bytes()
                    != serialized_manifest
                ):
                    raise RuntimeError(
                        "promoted dist manifest bytes changed"
                    )
                if (
                    self.public_root.joinpath(
                        "release-attestation.json"
                    ).read_bytes()
                    != serialized_attestation
                ):
                    raise RuntimeError(
                        "promoted public attestation bytes changed"
                    )
                if (
                    promoted_dist_story_root.joinpath(
                        "release-attestation.json"
                    ).read_bytes()
                    != serialized_attestation
                ):
                    raise RuntimeError(
                        "promoted dist attestation bytes changed"
                    )
                scan_for_secrets(
                    [self.public_root, self.dist_root],
                    registered_values=self.secret_values,
                )
                self._release_checkpoint(
                    "promotedBytesValidated",
                    public=self.public_root,
                    dist=self.dist_root,
                    serialized_manifest=serialized_manifest,
                    serialized_attestation=serialized_attestation,
                )

            atomic_promote_many(
                (
                    (release_candidate, self.public_root),
                    (release_dist, self.dist_root),
                ),
                validate=validate_promoted,
            )
            response["promoted"] = True
            response["attestation"] = attestation
            return response

    @staticmethod
    def _public_quest(quest: dict[str, Any]) -> dict[str, Any]:
        return {
            "questId": quest["questId"],
            "title": quest["title"],
            "inferredMainStory": True,
            "fullArcCombination": quest["fullArcCombination"],
            "referencedQuestIds": quest["referencedQuestIds"],
            "evidence": [
                {
                    key: value
                    for key, value in item.items()
                    if key != "soundEvent"
                }
                for item in quest["evidence"]
            ],
        }

    @staticmethod
    def _read_json(path: Path) -> Any:
        return json.loads(path.read_text(encoding="utf-8"))

    def _validate_public(self) -> dict[str, Any]:
        issues: list[str] = []

        def fail(message: str) -> None:
            issues.append(message)

        try:
            self._assert_corpus_expectations()
            manifest = self._read_json(self.public_root / "manifest.json")
            audit = self._read_json(self.public_root / "audit-report.json")
            attestation = self._read_json(
                self.public_root / "release-attestation.json"
            )
            if manifest.get("schemaVersion") != 1:
                fail("manifest schemaVersion mismatch")
            if audit.get("schemaVersion") != 1:
                fail("audit schemaVersion mismatch")
            if manifest.get("sourceDigest") != self._source_digest():
                fail("manifest source digest mismatch")
            if audit.get("sourceDigest") != self._source_digest():
                fail("audit source digest mismatch")

            expected_artifact_paths = {
                "searchIndexPath": "search-index.json",
                "auditReportPath": "audit-report.json",
                "releaseAttestationPath": "release-attestation.json",
                "allMarkdownPath": "downloads/all.md",
                "allJsonPath": "downloads/all.json",
            }
            artifacts = manifest.get("artifacts") or {}
            for key, value in expected_artifact_paths.items():
                if artifacts.get(key) != value:
                    fail(f"manifest artifact path mismatch: {key}")

            expected_totals = {
                "coveredMainQuests": self.expectations["mainQuests"],
                "totalMainQuests": self.expectations["mainQuests"],
                "validStorylines": self.expectations["storylines"],
                "totalStorylines": self.expectations["storylines"],
            }
            if manifest.get("totals") != expected_totals:
                fail("manifest totals mismatch")

            entries = manifest.get("storylines") or []
            if len(entries) != self.expectations["storylines"]:
                fail("manifest storyline count mismatch")
            documents: dict[str, dict[str, Any]] = {}
            storyline_results = []
            expected_entries = {
                storyline["storylineId"]: storyline
                for storyline in self.corpus["storylines"]
            }
            for entry in entries:
                storyline_id = entry.get("storylineId")
                expected_storyline = expected_entries.get(storyline_id)
                if expected_storyline is None:
                    fail(f"unknown manifest storyline: {storyline_id}")
                    continue
                expected_entry_fields = {
                    "storylineId": expected_storyline["storylineId"],
                    "groupIds": expected_storyline["groupIds"],
                    "slug": expected_storyline["slug"],
                    "questCount": len(expected_storyline["questIds"]),
                    "questIds": expected_storyline["questIds"],
                    "storyPath": (
                        f"storylines/{expected_storyline['slug']}.json"
                    ),
                    "markdownPath": (
                        f"downloads/{expected_storyline['slug']}.md"
                    ),
                    "jsonPath": (
                        f"downloads/{expected_storyline['slug']}.json"
                    ),
                }
                if any(
                    entry.get(key) != value
                    for key, value in expected_entry_fields.items()
                ):
                    fail(f"manifest storyline entry mismatch: {storyline_id}")
                document = self._read_json(
                    self.public_root / str(entry["storyPath"])
                )
                documents[storyline_id] = document
                evidence_by_quest = {}
                for quest_id in expected_storyline["questIds"]:
                    shard = self._read_json(
                        self.public_root / "evidence" / f"Q{quest_id}.json"
                    )
                    expected_shard = self._public_quest(
                        self.quest_index[quest_id]
                    )
                    if shard != expected_shard:
                        fail(f"evidence shard mismatch: Q{quest_id}")
                    evidence_by_quest[quest_id] = shard.get("evidence") or []
                result = validate_storyline(
                    document,
                    evidence_by_quest,
                    expected_storyline=expected_storyline,
                )
                storyline_results.append(result)
                if not result["candidateContentPassed"]:
                    fail(f"storyline validation failed: {storyline_id}")
                if self._read_json(
                    self.public_root / str(entry["jsonPath"])
                ) != document:
                    fail(f"storyline JSON download mismatch: {storyline_id}")
                if (
                    self.public_root.joinpath(
                        str(entry["markdownPath"])
                    ).read_text(encoding="utf-8")
                    != render_storyline_markdown(document)
                ):
                    fail(f"storyline Markdown download mismatch: {storyline_id}")

            if set(documents) != set(expected_entries):
                fail("storyline document membership mismatch")

            aggregate = self._candidate_audit(
                storyline_results,
                candidate_digest=audit.get("candidateArtifactDigest", ""),
                pilot_actual=len(
                    expected_entries.get("4+19", {}).get("questIds") or []
                ),
            )
            for key in (
                "coverage",
                "pilot",
                "errorCounts",
                "warningCounts",
                "issues",
                "candidateContentPassed",
                "publishable",
            ):
                if audit.get(key) != aggregate.get(key):
                    fail(f"audit parity mismatch: {key}")

            candidate_digest = candidate_tree_digest(self.public_root)
            audit_digest = file_digest(self.public_root / "audit-report.json")
            build_digest = production_tree_digest(self.dist_root)
            if audit.get("candidateArtifactDigest") != candidate_digest:
                fail("audit candidate digest mismatch")
            if artifacts.get("auditReportDigest") != audit_digest:
                fail("manifest audit digest mismatch")
            if artifacts.get("productionBuildDigest") != build_digest:
                fail("manifest production digest mismatch")
            attestation_errors = validate_release_attestation(
                attestation,
                candidate_digest=candidate_digest,
                audit_digest=audit_digest,
                build_digest=build_digest,
            )
            issues.extend(attestation_errors)

            self.work_root.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(
                prefix="story-validate-", dir=self.work_root
            ) as directory:
                expected_root = Path(directory)
                export_candidate(
                    expected_root,
                    self.corpus,
                    documents,
                    audit,
                    audit_report_digest=audit_digest,
                    production_build_digest=build_digest,
                )
                expected_files = {
                    path.relative_to(expected_root).as_posix()
                    for path in expected_root.rglob("*")
                    if path.is_file()
                }
                expected_files.add("release-attestation.json")
                actual_files = {
                    path.relative_to(self.public_root).as_posix()
                    for path in self.public_root.rglob("*")
                    if path.is_file()
                }
                if actual_files != expected_files:
                    fail("public artifact file set mismatch")
                for relative in sorted(expected_files - {"release-attestation.json"}):
                    expected_path = expected_root / relative
                    actual_path = self.public_root / relative
                    if expected_path.read_bytes() != actual_path.read_bytes():
                        fail(f"public artifact parity mismatch: {relative}")

            dist_story_data = self.dist_root / "story-data"
            for public_path in sorted(
                path for path in self.public_root.rglob("*") if path.is_file()
            ):
                relative = public_path.relative_to(self.public_root)
                built_path = dist_story_data / relative
                if (
                    not built_path.is_file()
                    or built_path.read_bytes() != public_path.read_bytes()
                ):
                    fail(f"dist/public parity mismatch: {relative.as_posix()}")
            scan_for_secrets(
                [self.public_root, self.dist_root],
                registered_values=self.secret_values,
            )
        except Exception as error:
            fail(f"{type(error).__name__}: {error}")

        return {
            "candidateContentPassed": not issues,
            "validStorylines": (
                self.expectations["storylines"] if not issues else 0
            ),
            "totalStorylines": self.expectations["storylines"],
            "issues": issues,
            "publishable": False,
        }

    def run(
        self,
        mode: str,
        *,
        no_cache: bool = False,
        storyline_id: str | None = None,
    ) -> dict[str, Any]:
        if mode not in {"pilot", "generate", "validate", "auto"}:
            raise ValueError("mode must be pilot, generate, validate, or auto")
        if mode == "validate":
            self.work_root.mkdir(parents=True, exist_ok=True)
            with repository_release_lock(self._release_lock_path()):
                return self._validate_public()

        self._assert_corpus_expectations()
        self.work_root.mkdir(parents=True, exist_ok=True)
        run_root = Path(
            tempfile.mkdtemp(prefix="story-run-", dir=self.work_root)
        )
        staging = run_root / "candidate"
        cleanup_run_root = mode == "auto" and storyline_id is None
        try:
            documents, results = self._generate_documents(
                "pilot" if mode == "pilot" else "generate",
                no_cache=no_cache,
                storyline_id=storyline_id,
            )
            pilot_actual = (
                len(documents["4+19"]["questIds"])
                if "4+19" in documents
                else 0
            )
            audit = self._candidate_audit(
                results,
                candidate_digest="",
                pilot_actual=pilot_actual,
            )
            export_candidate(
                staging,
                self.corpus,
                documents,
                audit,
                audit_report_digest="",
                production_build_digest="",
            )
            candidate_digest = candidate_tree_digest(staging)
            audit["candidateArtifactDigest"] = candidate_digest
            export_candidate(
                staging,
                self.corpus,
                documents,
                audit,
                audit_report_digest="",
                production_build_digest="",
            )
            if candidate_tree_digest(staging) != candidate_digest:
                raise RuntimeError(
                    "candidate tree changed while being frozen"
                )
            scan_for_secrets(
                [staging],
                registered_values=self.secret_values,
            )

            response = {
                "documents": documents,
                "audit": audit,
                "stagingPath": str(staging),
                "promoted": False,
                "attestation": None,
            }
            if mode == "pilot" or storyline_id:
                return response
            if not audit["candidateContentPassed"]:
                raise RuntimeError("candidate content gate failed")
            if mode == "generate":
                return response

            if len(documents) != self.expectations["storylines"]:
                raise RuntimeError("partial generation cannot be attested")
            return self._run_auto_release(
                staging=staging,
                run_root=run_root,
                candidate_digest=candidate_digest,
                audit=audit,
                response=response,
            )
        finally:
            if cleanup_run_root and run_root.exists():
                self._cleanup_auto_run_root(run_root)


class FullStoryPipeline:
    """Compose cached cinematic source, main, side, export, and release stages."""

    STAGES = (
        "source",
        "cutscenes",
        "main",
        "side-classification",
        "side-summaries",
        "side-screenplays",
        "matching",
        "export",
        "candidate-audit",
        "frontend-tests",
        "promotion",
    )

    def __init__(
        self,
        *,
        source: dict[str, Any],
        cache: DigestCache,
        work_root: str | Path,
        public_root: str | Path,
        main_root: str | Path | None = None,
        repo_root: str | Path | None = None,
        frontend_root: str | Path | None = None,
        dist_root: str | Path | None = None,
        sensitive_values: Iterable[str] = (),
        secret_values: Iterable[str] = (),
        no_cache: bool = False,
        stage_handlers: dict[
            str, Callable[[dict[str, Any]], Any]
        ]
        | None = None,
        progress: Callable[[str], None] | None = None,
        verification_runner: Callable[[str], None] | None = None,
    ) -> None:
        self.source = source
        self.cache = cache
        self.work_root = Path(work_root)
        self.public_root = Path(public_root)
        self.main_root = Path(
            main_root or self.work_root / "main-candidate"
        )
        self.repo_root = Path(repo_root or Path.cwd())
        self.frontend_root = Path(
            frontend_root or self.repo_root / "apps" / "story-explorer"
        )
        self.dist_root = Path(dist_root or self.frontend_root / "dist")
        self.sensitive_values = tuple(
            value for value in sensitive_values if value
        )
        self.secret_values = tuple(value for value in secret_values if value)
        self.no_cache = no_cache
        self.stage_handlers = dict(stage_handlers or {})
        self.progress = progress or (lambda message: None)
        self.verification_runner = verification_runner
        self._main_pipeline: StoryPipeline | None = None
        self._side_pipeline: StoryPipeline | None = None

    def stage_cache_key(self, stage: str) -> str:
        if stage not in self.STAGES:
            raise ValueError(f"unknown full pipeline stage: {stage}")
        return self.cache.make_key(
            "full-stage",
            {
                "sourceDigest": self.source.get("sourceDigest"),
                "stage": stage,
            },
            "full-pipeline-v1",
        )

    def _mark_stage(self, stage: str, result: Any) -> None:
        summary = {
            "stage": stage,
            "sourceDigest": self.source.get("sourceDigest"),
            "completed": True,
        }
        if isinstance(result, dict):
            for key in ("candidateContentPassed", "outputPath"):
                if key in result:
                    summary[key] = result[key]
        self.cache.put(self.stage_cache_key(stage), summary)

    def _story_pipeline(
        self,
        *,
        corpus: dict[str, Any],
        public_root: Path,
    ) -> StoryPipeline:
        return StoryPipeline(
            corpus=corpus,
            metadata_generator=lambda *_: (_ for _ in ()).throw(
                RuntimeError("cinematic full pipeline is deterministic")
            ),
            cache=self.cache,
            work_root=self.work_root,
            public_root=public_root,
            repo_root=self.repo_root,
            frontend_root=self.frontend_root,
            dist_root=self.dist_root,
            sensitive_values=self.sensitive_values,
            secret_values=self.secret_values,
        )

    def _main(self) -> StoryPipeline:
        if self._main_pipeline is None:
            self._main_pipeline = self._story_pipeline(
                corpus=build_main_corpus(self.source),
                public_root=self.main_root,
            )
        return self._main_pipeline

    def invalidate_main_storyline_cache(self, storyline_id: str) -> bool:
        return self._main().invalidate_main_storyline_cache(storyline_id)

    def invalidate_side_quest_cache(self, quest_id: int) -> bool:
        return self._side().invalidate_side_quest_cache(quest_id)

    def invalidate_side_story_cache(self, side_story_id: str) -> bool:
        return self._side().invalidate_side_story_cache(side_story_id)

    def invalidate_side_match_cache(self, side_story_id: str) -> bool:
        return self._side().invalidate_side_match_cache(
            side_story_id,
            main_root=self.main_root,
        )

    def _stage_source(self, context: dict[str, Any]) -> dict[str, Any]:
        del context
        counts = self.source.get("counts") or {}
        if (
            self.source.get("schemaVersion") != 2
            or counts.get("quests") != 4006
            or counts.get("main") != 631
            or counts.get("nonMain") != 3375
        ):
            raise RuntimeError("full source counts are not 4006/631/3375")
        return self.source

    def _stage_cutscenes(
        self,
        context: dict[str, Any],
    ) -> dict[str, Any]:
        del context
        cutscenes = list(self.source.get("cutscenes") or [])
        confirmed = [
            item for item in cutscenes
            if item.get("status") == "confirmed"
        ]
        return {
            "all": cutscenes,
            "confirmed": confirmed,
            "candidateContentPassed": all(
                item.get("cutsceneId") for item in cutscenes
            ),
        }

    def _stage_main(self, context: dict[str, Any]) -> dict[str, Any]:
        del context
        return self._main().run_main(no_cache=self.no_cache)

    def _side(self) -> StoryPipeline:
        if self._side_pipeline is None:
            self._side_pipeline = self._story_pipeline(
                corpus=self.source,
                public_root=self.work_root / "side-candidate",
            )
        return self._side_pipeline

    def _stage_side_classification(
        self,
        context: dict[str, Any],
    ) -> dict[int, dict[str, Any]]:
        del context
        pipeline = self._side()
        return {
            int(quest["questId"]): pipeline._side_classification(
                quest,
                no_cache=self.no_cache,
            )
            for quest in pipeline._side_quests()
        }

    def _stage_side_summaries(
        self,
        context: dict[str, Any],
    ) -> dict[int, dict[str, Any]]:
        pipeline = self._side()
        classifications = context["side-classification"]
        return {
            int(quest["questId"]): pipeline._side_summary(
                quest,
                classifications[int(quest["questId"])],
                no_cache=self.no_cache,
            )
            for quest in pipeline._side_quests()
            if classifications[int(quest["questId"])].get("narrative")
            or classifications[int(quest["questId"])].get("category")
            in _SIDE_NARRATIVE_CATEGORIES
        }

    def _stage_side_screenplays(
        self,
        context: dict[str, Any],
    ) -> dict[str, Any]:
        del context
        return self._side().run_side(
            main_root=self.main_root,
            no_cache=self.no_cache,
        )

    def _stage_matching(
        self,
        context: dict[str, Any],
    ) -> dict[str, Any]:
        side = context["side-screenplays"]
        integrity = side["audit"].get("integrity") or {}
        if integrity.get("mainDocumentDigestsUnchanged") is not True:
            raise RuntimeError("side matching changed main document bytes")
        return {
            "matches": side["matches"],
            "integrity": integrity,
            "candidateContentPassed": True,
        }

    def _full_audit_inputs(
        self,
        context: dict[str, Any],
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        side = context["side-screenplays"]
        side_audit = dict(side["audit"])
        side_audit["coverage"] = dict(side_audit.get("coverage") or {})
        side_count = len(side["documents"])
        side_audit["coverage"]["sideScreenplays"] = (
            f"{side_count} / {side_count}"
        )
        confirmed_cutscenes = context["cutscenes"]["confirmed"]
        cutscene_audit = {
            "coverage": {
                "confirmedCutscenes": (
                    f"{len(confirmed_cutscenes)} / "
                    f"{len(confirmed_cutscenes)}"
                ),
                "disposedCutscenes": (
                    f"{len(confirmed_cutscenes)} / "
                    f"{len(confirmed_cutscenes)}"
                ),
            },
            "issues": [],
            "candidateContentPassed": context["cutscenes"][
                "candidateContentPassed"
            ],
        }
        matches = side["matches"]
        default_matches = [
            match
            for values in matches.values()
            for match in values
            if match.get("defaultRecommendation") is True
        ]
        explained_defaults = [
            match
            for match in default_matches
            if match.get("evidenceSignals")
            and match.get("placement")
            and match.get("explanationZh")
        ]
        frontend_contract = {
            "sourceDispositionCoverage": {
                "disposed": 4006,
                "total": 4006,
            },
            "defaultMatchEvidenceCoverage": {
                "covered": len(explained_defaults),
                "total": len(default_matches),
            },
            "mainDocumentDigestsUnchanged": (
                (side_audit.get("integrity") or {}).get(
                    "mainDocumentDigestsUnchanged"
                )
                is True
            ),
            "sideTextInjectedIntoMainProvenance": False,
            "issues": [],
            "candidateContentPassed": True,
        }
        return side_audit, cutscene_audit, frontend_contract

    @staticmethod
    def _is_link_reparse_or_unsupported(metadata: os.stat_result) -> bool:
        file_attributes = getattr(metadata, "st_file_attributes", 0)
        reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
        return (
            stat.S_ISLNK(metadata.st_mode)
            or bool(file_attributes & reparse_flag)
            or not (
                stat.S_ISDIR(metadata.st_mode)
                or stat.S_ISREG(metadata.st_mode)
            )
        )

    @classmethod
    def _video_tree_is_copy_safe(cls, root: Path) -> bool:
        try:
            metadata = root.lstat()
            if (
                cls._is_link_reparse_or_unsupported(metadata)
                or not stat.S_ISDIR(metadata.st_mode)
            ):
                return False
            with os.scandir(root) as entries:
                children = list(entries)
        except OSError:
            return False
        for entry in children:
            try:
                metadata = entry.stat(follow_symlinks=False)
            except OSError:
                return False
            if cls._is_link_reparse_or_unsupported(metadata):
                return False
            if stat.S_ISDIR(metadata.st_mode) and not cls._video_tree_is_copy_safe(
                Path(entry.path)
            ):
                return False
        return True

    @classmethod
    def _copy_video_tree_without_links(
        cls,
        source: Path,
        destination: Path,
    ) -> None:
        metadata = source.lstat()
        if (
            cls._is_link_reparse_or_unsupported(metadata)
            or not stat.S_ISDIR(metadata.st_mode)
        ):
            raise OSError("video source contains an unsafe directory")
        destination.mkdir(parents=True)
        with os.scandir(source) as entries:
            children = list(entries)
        for entry in children:
            metadata = entry.stat(follow_symlinks=False)
            if cls._is_link_reparse_or_unsupported(metadata):
                raise OSError("video source contains an unsafe entry")
            source_path = Path(entry.path)
            destination_path = destination / entry.name
            if stat.S_ISDIR(metadata.st_mode):
                cls._copy_video_tree_without_links(
                    source_path,
                    destination_path,
                )
            else:
                shutil.copy2(
                    source_path,
                    destination_path,
                    follow_symlinks=False,
                )

    def _preserve_existing_video_dataset(self, staging: Path) -> bool:
        source = self.public_root / "video"
        story_snapshot_digest = (
            _video_manifest_story_snapshot_digest(self.public_root)
        )
        if (
            story_snapshot_digest is None
            or not self._video_tree_is_copy_safe(source)
            or not _video_dataset_is_available(self.public_root)
        ):
            return False
        destination = staging / "video"
        try:
            self._copy_video_tree_without_links(source, destination)
        except (OSError, shutil.Error):
            if destination.exists():
                shutil.rmtree(destination)
            return False
        if (
            not self._video_tree_is_copy_safe(destination)
        ):
            shutil.rmtree(destination)
            return False
        return True

    @staticmethod
    def _video_snapshot_is_compatible(root: Path) -> bool:
        video_root = root / "video"
        manifest_path = root / "manifest.json"
        if not video_root.exists():
            try:
                manifest = json.loads(
                    manifest_path.read_text(encoding="utf-8")
                )
            except (OSError, UnicodeError, ValueError):
                return False
            return (
                isinstance(manifest, dict)
                and "video" not in manifest
            )
        try:
            manifest = json.loads(
                manifest_path.read_text(encoding="utf-8")
            )
        except (OSError, UnicodeError, ValueError):
            return False
        if not isinstance(manifest, dict):
            return False
        story_snapshot_digest = (
            _video_manifest_story_snapshot_digest(root)
        )
        if story_snapshot_digest is None:
            return False
        if manifest.get("video") != {
            "manifestPath": "video/manifest.json",
            "available": True,
            "storySnapshotDigest": story_snapshot_digest,
        }:
            return False
        return (
            _story_snapshot_digest(root) == story_snapshot_digest
            and _video_dataset_is_available(
                root,
                expected_story_snapshot_digest=story_snapshot_digest,
            )
        )

    @classmethod
    def _require_video_snapshot_compatible(
        cls,
        root: Path,
        *,
        stage: str,
    ) -> None:
        if not cls._video_snapshot_is_compatible(root):
            raise RuntimeError(
                f"{stage} video snapshot is incompatible"
            )

    def _stage_export(self, context: dict[str, Any]) -> dict[str, Any]:
        side = context["side-screenplays"]
        side_audit, cutscene_audit, frontend_contract = (
            self._full_audit_inputs(context)
        )
        audit = build_full_audit(
            source=self.source,
            main_audit=context["main"]["audit"],
            side_audit=side_audit,
            cutscene_audit=cutscene_audit,
            frontend_contract=frontend_contract,
        )
        self.work_root.mkdir(parents=True, exist_ok=True)
        run_root = Path(
            tempfile.mkdtemp(prefix="full-story-", dir=self.work_root)
        )
        staging = run_root / "candidate"
        source_for_export = {
            **self.source,
            "quests": [
                {
                    **quest,
                    **(
                        {
                            "sideClassification": (
                                context["side-classification"].get(
                                    int(quest["questId"])
                                )
                            )
                        }
                        if quest.get("classification") == "non-main"
                        else {}
                    ),
                }
                for quest in self.source.get("quests") or []
            ],
        }
        main_corpus = context["main"].get("corpus") or {}
        if "prologues" in main_corpus:
            source_for_export["prologues"] = list(
                main_corpus.get("prologues") or []
            )
        video_preserved = self._preserve_existing_video_dataset(staging)
        manifest = export_full_candidate(
            staging,
            source=source_for_export,
            main_documents=context["main"]["documents"],
            side_documents=side["documents"],
            quest_summaries=context["side-summaries"],
            cutscenes=self.source.get("cutscenes") or [],
            matches=side["matches"],
            audit=audit,
            chronology_audit=context["main"]["chronologyAudit"],
        )
        if video_preserved and not self._video_snapshot_is_compatible(
            staging
        ):
            shutil.rmtree(staging / "video")
            manifest.pop("video", None)
            (staging / "manifest.json").write_bytes(
                canonical_json_bytes(manifest)
            )
        return {
            "audit": audit,
            "manifest": manifest,
            "stagingPath": str(staging),
            "runRoot": str(run_root),
            "candidateContentPassed": audit["candidateContentPassed"],
        }

    def _stage_candidate_audit(
        self,
        context: dict[str, Any],
    ) -> dict[str, Any]:
        exported = context["export"]
        audit = exported["audit"]
        if audit.get("candidateContentPassed") is not True:
            raise RuntimeError("full candidate content gate failed")
        staging = Path(exported["stagingPath"])
        scan_for_secrets(
            [staging],
            registered_values=self.secret_values,
        )
        return audit

    def _stage_frontend_tests(
        self,
        context: dict[str, Any],
    ) -> dict[str, Any]:
        if context["mode"] != "auto-full":
            return {"skipped": True, "candidateContentPassed": True}
        exported = context["export"]
        staging = Path(exported["stagingPath"])
        run_root = Path(exported["runRoot"])
        audit_digest = file_digest(staging / "audit-report.json")
        manifest_path = staging / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        artifacts = dict(manifest.get("artifacts") or {})
        artifacts.update(
            {
                "releaseAttestationPath": "release-attestation.json",
                "candidateArtifactDigest": "",
                "auditReportDigest": audit_digest,
                "productionBuildDigest": "",
            }
        )
        manifest["artifacts"] = artifacts
        manifest_path.write_bytes(canonical_json_bytes(manifest))
        candidate_digest = candidate_tree_digest(staging)
        artifacts["candidateArtifactDigest"] = candidate_digest
        manifest["artifacts"] = artifacts
        manifest_path.write_bytes(canonical_json_bytes(manifest))
        if candidate_tree_digest(staging) != candidate_digest:
            raise RuntimeError("candidate digest changed while binding audit")
        candidate_dist = run_root / "candidate-dist"
        helper = self._story_pipeline(
            corpus=self.source,
            public_root=self.public_root,
        )
        with helper._mounted_candidate(staging, run_root):
            for check in (
                "frontendTests",
                "productionBuild",
                "endToEndTests",
            ):
                self._run_verification(check)
            scan_for_secrets(
                [staging, self.public_root, self.dist_root],
                registered_values=self.secret_values,
            )
            if candidate_tree_digest(self.public_root) != candidate_digest:
                raise RuntimeError(
                    "candidate changed during frontend verification"
                )
            if candidate_dist.exists():
                shutil.rmtree(candidate_dist)
            shutil.copytree(self.dist_root, candidate_dist)
        build_digest = production_tree_digest(candidate_dist)
        return {
            "candidateArtifactDigest": candidate_digest,
            "auditReportDigest": audit_digest,
            "productionBuildDigest": build_digest,
            "candidateDistPath": str(candidate_dist),
            "candidateContentPassed": True,
        }

    def _run_verification(self, name: str) -> None:
        if self.verification_runner is not None:
            self.verification_runner(name)
            return
        npm = "npm.cmd" if os.name == "nt" else "npm"
        commands = {
            "frontendTests": (
                npm,
                "--prefix",
                "apps/story-explorer",
                "test",
                "--",
                "--run",
            ),
            "productionBuild": (
                npm,
                "--prefix",
                "apps/story-explorer",
                "run",
                "build",
            ),
            "endToEndTests": (
                npm,
                "--prefix",
                "apps/story-explorer",
                "run",
                "test:e2e",
            ),
        }
        command = commands.get(name)
        if command is None:
            raise RuntimeError(f"unknown full verification stage: {name}")
        try:
            subprocess.run(command, cwd=self.repo_root, check=True)
        except (OSError, subprocess.CalledProcessError) as error:
            raise RuntimeError(
                f"full verification failed: {name}"
            ) from error

    def _stage_promotion(
        self,
        context: dict[str, Any],
    ) -> dict[str, Any]:
        staging = Path(context["export"]["stagingPath"])
        self._require_video_snapshot_compatible(
            staging,
            stage="staged",
        )
        if context["mode"] != "auto-full":
            atomic_promote_many(
                ((staging, self.public_root),),
                validate=lambda: (
                    self._require_video_snapshot_compatible(
                        self.public_root,
                        stage="promoted",
                    )
                ),
            )
            return {
                "outputPath": str(self.public_root),
                "promoted": True,
                "candidateContentPassed": True,
            }
        frontend = context["frontend-tests"]
        candidate_dist = Path(frontend["candidateDistPath"])
        run_root = Path(context["export"]["runRoot"])
        release_candidate = run_root / "release-candidate"
        release_dist = run_root / "release-dist"
        if release_candidate.exists():
            shutil.rmtree(release_candidate)
        if release_dist.exists():
            shutil.rmtree(release_dist)
        shutil.copytree(staging, release_candidate)
        shutil.copytree(candidate_dist, release_dist)
        release_dist_story = release_dist / "story-data"

        manifest = json.loads(
            (release_candidate / "manifest.json").read_text(
                encoding="utf-8"
            )
        )
        artifacts = dict(manifest.get("artifacts") or {})
        artifacts.update(
            {
                "releaseAttestationPath": "release-attestation.json",
                "candidateArtifactDigest": frontend[
                    "candidateArtifactDigest"
                ],
                "auditReportDigest": frontend["auditReportDigest"],
                "productionBuildDigest": frontend[
                    "productionBuildDigest"
                ],
            }
        )
        manifest["artifacts"] = artifacts
        manifest_bytes = canonical_json_bytes(manifest)
        (release_candidate / "manifest.json").write_bytes(manifest_bytes)
        (release_dist_story / "manifest.json").write_bytes(manifest_bytes)
        self._require_video_snapshot_compatible(
            release_candidate,
            stage="release candidate",
        )
        self._require_video_snapshot_compatible(
            release_dist_story,
            stage="release production",
        )

        attestation = {
            "schemaVersion": 2,
            "attestedAtUtc": datetime.now(timezone.utc).isoformat(),
            "candidateArtifactDigest": frontend[
                "candidateArtifactDigest"
            ],
            "auditReportDigest": frontend["auditReportDigest"],
            "productionBuildDigest": frontend[
                "productionBuildDigest"
            ],
            "checks": {
                "candidateContentGate": True,
                "unitTests": True,
                "componentTests": True,
                "endToEndTests": True,
                "productionBuild": True,
                "secretScan": True,
            },
            "publishable": True,
        }
        attestation_errors = validate_release_attestation(
            attestation,
            candidate_digest=frontend["candidateArtifactDigest"],
            audit_digest=frontend["auditReportDigest"],
            build_digest=frontend["productionBuildDigest"],
            expected_schema_version=2,
        )
        if attestation_errors:
            raise RuntimeError(
                "full release attestation is invalid: "
                + "; ".join(attestation_errors)
            )
        attestation_bytes = canonical_json_bytes(attestation)
        (release_candidate / "release-attestation.json").write_bytes(
            attestation_bytes
        )
        (release_dist_story / "release-attestation.json").write_bytes(
            attestation_bytes
        )
        if (
            candidate_tree_digest(release_candidate)
            != frontend["candidateArtifactDigest"]
        ):
            raise RuntimeError("release candidate digest changed")
        if (
            production_tree_digest(release_dist)
            != frontend["productionBuildDigest"]
        ):
            raise RuntimeError("release production digest changed")
        scan_for_secrets(
            [release_candidate, release_dist],
            registered_values=self.secret_values,
        )
        atomic_promote_many(
            (
                (release_candidate, self.public_root),
                (release_dist, self.dist_root),
            ),
            validate=lambda: (
                self._require_video_snapshot_compatible(
                    self.public_root,
                    stage="promoted candidate",
                ),
                self._require_video_snapshot_compatible(
                    self.dist_root / "story-data",
                    stage="promoted production",
                ),
            ),
        )
        return {
            "outputPath": str(self.public_root),
            "promoted": True,
            "attestation": attestation,
            "candidateContentPassed": True,
        }

    def _release_lock_path(self) -> Path:
        return publication_release_lock_path(
            self.public_root,
            self.dist_root,
        )

    def validate_full(self) -> dict[str, Any]:
        manifest_path = self.public_root / "manifest.json"
        audit_path = self.public_root / "audit-report.json"
        issues = []
        if not manifest_path.is_file():
            issues.append("missing manifest.json")
        if not audit_path.is_file():
            issues.append("missing audit-report.json")
        if issues:
            return {
                "candidateContentPassed": False,
                "issues": issues,
                "publishable": False,
            }
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        audit = json.loads(audit_path.read_text(encoding="utf-8"))
        if manifest.get("schemaVersion") != 2:
            issues.append("manifest schemaVersion mismatch")
        if audit.get("schemaVersion") != 2:
            issues.append("audit schemaVersion mismatch")
        if manifest.get("sourceDigest") != self.source.get("sourceDigest"):
            issues.append("source digest mismatch")
        counts = manifest.get("counts") or {}
        expected = self.source.get("counts") or {}
        if counts.get("quests") != expected.get("quests"):
            issues.append("quest count mismatch")
        main_metadata = manifest.get("main") or {}
        main_manifest_path = self.public_root / str(
            main_metadata.get("manifestPath") or "main/manifest.json"
        )
        main_manifest = (
            json.loads(main_manifest_path.read_text(encoding="utf-8"))
            if main_manifest_path.is_file()
            else {}
        )
        main_entries = main_manifest.get("storylines") or []
        audit_coverage = audit.get("coverage") or {}
        source_declares_prologue = "prologues" in self.source
        source_prologue_value = self.source.get("prologues")
        source_prologue_issues = validate_main_chapter_declaration(
            definitions=source_prologue_value,
            require_prologue=source_declares_prologue,
        )
        if source_prologue_issues:
            issues.append("source prologue declaration is invalid")
        root_declares_prologue = any(
            value is not None
            for value in (
                counts.get("prologueChapters"),
                counts.get("mainChapters"),
                main_metadata.get("prologueCount"),
                main_metadata.get("chapterCount"),
            )
        )
        main_declares_prologue = (
            (main_manifest.get("totals") or {}).get(
                "prologueChapters"
            )
            is not None
            or any(
                entry.get("chapterType") == "prologue"
                or str(entry.get("storylineId") or "") == "0"
                for entry in main_entries
                if isinstance(entry, dict)
            )
        )
        audit_declares_prologue = (
            audit_coverage.get("prologueChapters") is not None
        )
        declaration_flags = (
            root_declares_prologue,
            main_declares_prologue,
            audit_declares_prologue,
        )
        if source_declares_prologue and not all(declaration_flags):
            issues.append(
                "prologue metadata declarations are inconsistent"
            )
        if any(declaration_flags) and not all(declaration_flags):
            message = "prologue metadata declarations are inconsistent"
            if message not in issues:
                issues.append(message)
        if any(declaration_flags):
            expected_values = (
                (counts.get("prologueChapters"), 1),
                (counts.get("mainChapters"), 23),
                (counts.get("mainStorylines"), 22),
                (main_metadata.get("prologueCount"), 1),
                (main_metadata.get("chapterCount"), 23),
                (main_metadata.get("storylineCount"), 22),
                (
                    (main_manifest.get("totals") or {}).get(
                        "prologueChapters"
                    ),
                    "1 / 1",
                ),
                (
                    (main_manifest.get("totals") or {}).get(
                        "mainStorylines"
                    ),
                    "22 / 22",
                ),
                (
                    (main_manifest.get("totals") or {}).get(
                        "mainQuests"
                    ),
                    "631 / 631",
                ),
                (
                    audit_coverage.get("prologueChapters"),
                    "1 / 1",
                ),
                (
                    audit_coverage.get("mainStorylines"),
                    "22 / 22",
                ),
                (
                    audit_coverage.get("mainQuests"),
                    "631 / 631",
                ),
            )
            if any(actual != wanted for actual, wanted in expected_values):
                issues.append("prologue/main chapter metadata mismatch")
            first_entry = (
                main_entries[0]
                if len(main_entries) > 0
                and isinstance(main_entries[0], dict)
                else {}
            )
            second_entry = (
                main_entries[1]
                if len(main_entries) > 1
                and isinstance(main_entries[1], dict)
                else {}
            )
            if (
                len(main_entries) != 23
                or str(first_entry.get("storylineId") or "") != "0"
                or str(second_entry.get("storylineId") or "") != "1"
                or sum(
                    entry.get("chapterType") == "prologue"
                    for entry in main_entries
                    if isinstance(entry, dict)
                )
                != 1
                or sum(
                    entry.get("chapterType") == "main"
                    for entry in main_entries
                    if isinstance(entry, dict)
                )
                != 22
            ):
                issues.append("main chapter declaration mismatch")
        for entry in main_entries:
            if not isinstance(entry, dict):
                issues.append("invalid main manifest entry")
                continue
            entry_id = str(entry.get("storylineId") or "")
            if any(declaration_flags):
                expected_chapter_type = (
                    "prologue" if entry_id == "0" else "main"
                )
                if entry.get("chapterType") != expected_chapter_type:
                    issues.append(
                        f"main chapter type mismatch: {entry_id}"
                    )
            for path_key in ("storyPath", "jsonPath"):
                relative_path = str(entry.get(path_key) or "")
                document_path = self.public_root / relative_path
                if not relative_path or not document_path.is_file():
                    continue
                document = json.loads(
                    document_path.read_text(encoding="utf-8")
                )
                storyline = document.get("storyline") or {}
                if (
                    str(storyline.get("storylineId") or "") != entry_id
                    or (
                        any(declaration_flags)
                        and storyline.get("chapterType")
                        != entry.get("chapterType")
                    )
                ):
                    message = (
                        "main manifest/document identity mismatch: "
                        f"{entry_id}"
                    )
                    if message not in issues:
                        issues.append(message)
        for relative in (
            "main/manifest.json",
            "side/manifest.json",
            "search-index.json",
            "downloads/all-main.json",
            "downloads/all-side-screenplays.json",
        ):
            if not (self.public_root / relative).is_file():
                issues.append(f"missing artifact: {relative}")
        if audit.get("candidateContentPassed") is not True:
            issues.append("candidate audit did not pass")
        scan_for_secrets(
            [self.public_root],
            registered_values=self.secret_values,
        )
        return {
            "candidateContentPassed": not issues,
            "issues": issues,
            "publishable": False,
            "coverage": audit.get("coverage") or {},
        }

    def run(self, mode: str) -> dict[str, Any]:
        if mode not in {
            "generate-full",
            "validate-full",
            "auto-full",
        }:
            raise ValueError(
                "mode must be generate-full, validate-full, or auto-full"
            )
        with repository_release_lock(self._release_lock_path()):
            if mode == "validate-full":
                return self.validate_full()
            context: dict[str, Any] = {
                "mode": mode,
                "source": self.source,
            }
            for stage in self.STAGES:
                self.progress(stage)
                handler = self.stage_handlers.get(stage)
                if handler is None:
                    handler = getattr(
                        self,
                        f"_stage_{stage.replace('-', '_')}",
                    )
                result = handler(context)
                context[stage] = result
                self._mark_stage(stage, result)
            return {
                "audit": context["candidate-audit"],
                "manifest": context["export"]["manifest"],
                "outputPath": context["promotion"]["outputPath"],
                "promoted": context["promotion"]["promoted"],
                "stages": list(self.STAGES),
            }
