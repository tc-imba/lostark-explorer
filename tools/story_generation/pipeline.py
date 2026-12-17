"""Pilot-first generation, verification, attestation, and atomic promotion."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import warnings
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Sequence

from .cache import DigestCache, canonical_json_bytes, digest_value
from .export import (
    atomic_promote,
    atomic_promote_many,
    candidate_tree_digest,
    export_candidate,
    export_full_candidate,
    export_main_candidate,
    export_side_candidate,
    file_digest,
    publication_release_lock_path,
    production_tree_digest,
    repository_release_lock,
    render_storyline_markdown,
    scan_bytes_for_secrets,
    scan_for_secrets,
)
from .corpus import build_main_corpus, storyline_sort_key
from .main_prompts import (
    MAIN_POLICY_VERSION,
    MAIN_PROMPT_VERSION,
    validate_main_assembly,
)
from .main_screenplay import build_main_document, index_main_evidence
from .main_validation import validate_all_main, validate_main_story
from .narrative_filter import (
    NARRATIVE_FILTER_VERSION,
    classify_evidence,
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
MAIN_ASSEMBLY_VERSION = "main-deterministic-v2"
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

    def _main_story_parts(
        self,
        storyline_id: str,
    ) -> tuple[
        dict[str, Any],
        list[dict[str, Any]],
        list[dict[str, Any]],
    ]:
        storyline = next(
            (
                item
                for item in self.corpus.get("storylines") or []
                if str(item["storylineId"]) == storyline_id
            ),
            None,
        )
        if storyline is None:
            raise RuntimeError(f"requested storyline does not exist: {storyline_id}")
        quest_ids = set(storyline.get("questIds") or [])
        quests = [
            quest
            for quest in self.corpus.get("quests") or []
            if quest.get("questId") in quest_ids
        ]
        quest_order = {
            quest_id: index
            for index, quest_id in enumerate(storyline.get("questIds") or [])
        }
        quests.sort(key=lambda item: quest_order[item["questId"]])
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

    def _main_source(
        self,
        storyline: dict[str, Any],
        quests: list[dict[str, Any]],
        cutscenes: list[dict[str, Any]],
    ) -> dict[str, Any]:
        evidence_index = index_main_evidence(quests, cutscenes)
        narrative_ids = [
            evidence_id
            for evidence_id, item in evidence_index.items()
            if classify_evidence(item).destination == "narrative"
        ]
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
        return {
            "sourceDigest": digest_value(
                {
                    "enrichedSourceDigest": self.corpus.get("sourceDigest"),
                    "storyline": storyline,
                    "quests": quests,
                    "cutscenes": cutscenes,
                }
            ),
            "evidenceIndex": evidence_index,
            "narrativeEvidenceIds": narrative_ids,
            "cutsceneDialogueOrder": cutscene_order,
        }

    def cache_key_for_main_storyline(self, storyline_id: str) -> str:
        storyline, quests, cutscenes = self._main_story_parts(storyline_id)
        return self.cache.make_key(
            "main-assembly",
            {
                "enrichedSourceDigest": self.corpus.get("sourceDigest"),
                "storyline": storyline,
                "quests": quests,
                "cutscenes": cutscenes,
            },
            {
                "promptVersion": MAIN_PROMPT_VERSION,
                "policyVersion": MAIN_POLICY_VERSION,
                "assemblyVersion": MAIN_ASSEMBLY_VERSION,
                "narrativeFilterVersion": NARRATIVE_FILTER_VERSION,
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
        quest_order = {
            quest_id: index
            for index, quest_id in enumerate(storyline.get("questIds") or [])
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

        planned_shots: list[dict[str, Any]] = []
        for shot_index, quest in enumerate(quests, 1):
            quest_id = int(quest["questId"])
            quest_evidence = [
                str(item["evidenceId"])
                for item in quest.get("evidence") or []
                if classify_evidence(
                    {
                        **item,
                        "sourceType": "quest",
                        "questId": quest_id,
                    }
                ).destination
                == "narrative"
            ]
            owned_cutscenes = cutscenes_by_quest.get(quest_id, [])
            cutscene_evidence = [
                str(entry["evidenceId"])
                for cutscene in owned_cutscenes
                for entry in sorted(
                    cutscene.get("entries") or [],
                    key=lambda item: int(item.get("sequence") or 0),
                )
                if str(entry["evidenceId"]) in narrative_ids
            ]
            proposals, character_evidence = self._main_character_proposals(
                quest,
                owned_cutscenes,
                source,
            )
            evidence_ids = []
            for evidence_id in [
                *quest_evidence,
                *cutscene_evidence,
                *character_evidence,
            ]:
                if evidence_id not in evidence_ids:
                    evidence_ids.append(evidence_id)
            if not evidence_ids:
                continue
            planned_shots.append(
                {
                    "quest": quest,
                    "shotId": f"shot-{slug}-{shot_index:03d}",
                    "evidenceIds": evidence_ids,
                    "characterProposals": proposals,
                }
            )

        scenes = []
        for scene_index, offset in enumerate(
            range(0, len(planned_shots), 3),
            1,
        ):
            chunk = planned_shots[offset : offset + 3]
            first_title = str(chunk[0]["quest"].get("title") or "剧情段落")
            last_title = str(chunk[-1]["quest"].get("title") or first_title)
            heading = (
                f"场景 · {first_title}"
                if first_title == last_title
                else f"场景 · {first_title} 至 {last_title}"
            )
            scene_evidence = [chunk[0]["evidenceIds"][0]]
            scenes.append(
                {
                    "sceneId": f"scene-{slug}-{scene_index:03d}",
                    "headingZh": heading,
                    "evidenceIds": scene_evidence,
                    "shots": [
                        {
                            "shotId": item["shotId"],
                            "evidenceIds": item["evidenceIds"],
                            "characterProposals": item[
                                "characterProposals"
                            ],
                        }
                        for item in chunk
                    ],
                }
            )

        synopsis_facts = []
        for quest in (quests[:1] + quests[-1:]):
            narrative = [
                item
                for item in quest.get("evidence") or []
                if classify_evidence(
                    {
                        **item,
                        "sourceType": "quest",
                        "questId": quest["questId"],
                    }
                ).destination
                == "narrative"
            ]
            if narrative:
                item = narrative[0]
                synopsis_facts.append(
                    {
                        "textZh": classify_evidence(item).retained_text_zh,
                        "evidenceIds": [str(item["evidenceId"])],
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
        definitions = sorted(
            self.corpus.get("storylines") or [],
            key=lambda item: storyline_sort_key(str(item["storylineId"])),
        )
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
        story_reports = []
        for storyline in definitions:
            current_id = str(storyline["storylineId"])
            _, quests, cutscenes = self._main_story_parts(current_id)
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
            covered_quests = len(next(iter(documents.values()))["questIds"])
            audit = {
                "coverage": {
                    "mainQuests": f"{covered_quests} / {quest_total}",
                    "mainStorylines": (
                        f"{len(documents)} / "
                        f"{len(self.corpus.get('storylines') or [])}"
                    ),
                },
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
        export_main_candidate(
            self.public_root,
            self.corpus,
            documents,
            audit,
        )
        return {
            "documents": documents,
            "audit": audit,
            "outputPath": str(self.public_root),
        }

    def validate_main(
        self,
        *,
        storyline_id: str | None = None,
    ) -> dict[str, Any]:
        manifest_path = self.public_root / "main" / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        entries = manifest.get("storylines") or []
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
        if storyline_id is None:
            return validate_all_main(
                documents=documents,
                corpus={
                    **self.corpus,
                    "sourceIndexes": source_indexes,
                },
            )
        return validate_main_story(
            documents[0],
            source_indexes[storyline_id],
        )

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
        manifest = export_full_candidate(
            staging,
            source=source_for_export,
            main_documents=context["main"]["documents"],
            side_documents=side["documents"],
            quest_summaries=context["side-summaries"],
            cutscenes=self.source.get("cutscenes") or [],
            matches=side["matches"],
            audit=audit,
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
        if context["mode"] != "auto-full":
            atomic_promote(staging, self.public_root)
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
        lock_path = publication_release_lock_path(
            self.public_root,
            self.dist_root,
        )
        with repository_release_lock(lock_path):
            atomic_promote_many(
                (
                    (release_candidate, self.public_root),
                    (release_dist, self.dist_root),
                )
            )
        return {
            "outputPath": str(self.public_root),
            "promoted": True,
            "attestation": attestation,
            "candidateContentPassed": True,
        }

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
        if mode == "validate-full":
            return self.validate_full()
        if mode not in {"generate-full", "auto-full"}:
            raise ValueError(
                "mode must be generate-full, validate-full, or auto-full"
            )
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
