import copy
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

from tools.story_generation import export as export_module
from tools.story_generation import pipeline as pipeline_module
from tools.story_generation.cache import DigestCache, digest_value
from tools.story_generation.export import (
    SecretLeakError,
    atomic_promote,
    candidate_tree_digest,
    export_candidate,
    export_full_candidate,
    export_main_candidate,
    export_side_candidate,
    file_digest,
    production_tree_digest,
    render_main_story_markdown,
    render_storyline_markdown,
    scan_for_secrets,
    tree_digest,
)
from tools.story_generation.corpus import storyline_sort_key
from tools.story_generation.pipeline import FullStoryPipeline, StoryPipeline
from tools.story_generation.main_prompts import validate_main_assembly
from tools.story_generation.prompts import (
    ADAPTATION_POLICY_VERSION,
    editorial_source_digest,
)


def synthetic_corpus():
    pilot_ids = list(range(1001, 1017))
    storylines = [
        {
            "storylineId": "4+19",
            "groupIds": [4, 19],
            "slug": "4-19",
            "questIds": pilot_ids,
            "orderBasis": "dependency",
            "orderNotes": [],
        }
    ]
    quests = []
    for quest_id in pilot_ids:
        quests.append(_quest(quest_id, [4, 19]))
    for group_id in range(1, 22):
        if group_id == 4:
            storyline_id = "4"
        elif group_id == 19:
            storyline_id = "19"
        else:
            storyline_id = str(group_id)
        quest_id = 2000 + group_id
        storylines.append(
            {
                "storylineId": storyline_id,
                "groupIds": [group_id],
                "slug": storyline_id,
                "questIds": [quest_id],
                "orderBasis": "numeric",
                "orderNotes": ["synthetic"],
            }
        )
        quests.append(_quest(quest_id, [group_id]))
    storylines = storylines[:22]
    allowed = {qid for storyline in storylines for qid in storyline["questIds"]}
    quests = [quest for quest in quests if quest["questId"] in allowed]
    return {"schemaVersion": 1, "quests": quests, "storylines": storylines}


def _quest(quest_id, groups):
    evidence_id = f"Q{quest_id}:storyNode:0001"
    return {
        "questId": quest_id,
        "title": f"任务 {quest_id}",
        "inferredMainStory": True,
        "fullArcCombination": groups,
        "referencedQuestIds": [],
        "evidence": [
            {
                "evidenceId": evidence_id,
                "questId": quest_id,
                "localizationKey": f"que.{quest_id}.01",
                "kind": "storyNode",
                "rawChinese": f"前往地点 {quest_id}",
                "normalizedChinese": f"前往地点 {quest_id}",
                "explicitlyReferenced": True,
                "sourceOrder": 0,
            }
        ],
    }


def metadata_for(storyline, quests):
    first = storyline["questIds"][0]
    return {
        "titleZh": f"故事线 {storyline['storylineId']}",
        "synopsisFacts": [
            {
                "textZh": "故事从这里开始",
                "evidenceIds": [
                    next(
                        quest["evidence"][0]["evidenceId"]
                        for quest in quests
                        if quest["questId"] == first
                    )
                ],
                "questIds": [first],
            }
        ],
        "sceneHeadings": {
            str(quest["questId"]): f"场景 {quest['questId']}" for quest in quests
        },
        "orderingNotes": [],
        "characterProposals": [],
        "metadataAudit": {
            "sourceDigest": editorial_source_digest(storyline, quests),
            "policyVersion": ADAPTATION_POLICY_VERSION,
            "checks": {
                "synopsisFacts": True,
                "characterProposals": True,
                "adaptationPolicy": True,
            },
            "findings": [],
        },
    }


class RecordingGenerator:
    def __init__(self, fail_on=None):
        self.calls = []
        self.fail_on = fail_on

    def __call__(self, storyline, quests):
        self.calls.append(storyline["storylineId"])
        if storyline["storylineId"] == self.fail_on:
            raise RuntimeError("repair exhausted")
        return metadata_for(storyline, quests)


FIXTURE_EXPECTATIONS = {
    "mainQuests": 37,
    "storylines": 22,
    "pilotQuests": 16,
    "evidenceItems": 37,
}


def synthetic_main_corpus(source_digest="sha256:main-source-fixture"):
    storyline_ids = sorted(
        [str(value) for value in range(1, 21)] + ["4+19", "19+20"],
        key=storyline_sort_key,
    )
    quest_ids = list(range(1, 632))
    storylines = []
    quests = []
    cursor = 0
    for index, storyline_id in enumerate(storyline_ids):
        remaining = len(storyline_ids) - index
        size = (len(quest_ids) - cursor + remaining - 1) // remaining
        members = quest_ids[cursor : cursor + size]
        cursor += size
        storylines.append(
            {
                "storylineId": storyline_id,
                "groupIds": [
                    int(part) for part in storyline_id.split("+")
                ],
                "slug": storyline_id.replace("+", "-"),
                "displayTitle": (
                    "钥之石板与边境灾祸"
                    if storyline_id == "1"
                    else f"故事线 {storyline_id}"
                ),
                "questIds": members,
                "orderBasis": "numeric",
                "orderNotes": [],
            }
        )
        for quest_id in members:
            quests.append(
                {
                    "questId": quest_id,
                    "title": f"任务 {quest_id}",
                    "inferredMainStory": True,
                    "fullArcCombination": [
                        int(part) for part in storyline_id.split("+")
                    ],
                    "referencedQuestIds": [],
                    "relationships": [],
                    "zones": [],
                    "cutsceneIds": [],
                    "cutsceneCandidateIds": [],
                    "characterIds": [],
                    "evidence": [
                        {
                            "evidenceId": f"Q{quest_id}:title:0001",
                            "questId": quest_id,
                            "kind": "title",
                            "normalizedChinese": f"任务 {quest_id}",
                            "sourceOrder": 0,
                        },
                        {
                            "evidenceId": f"Q{quest_id}:summary:0001",
                            "questId": quest_id,
                            "kind": "summary",
                            "normalizedChinese": (
                                f"主角发现了任务 {quest_id} 的剧情线索。"
                            ),
                            "sourceOrder": 1,
                        },
                    ],
                }
            )
    return {
        "schemaVersion": 2,
        "sourceSchemaVersion": 2,
        "sourceDigest": source_digest,
        "quests": quests,
        "cutscenes": [],
        "characters": [],
        "storylines": storylines,
    }


def synthetic_side_corpus():
    def evidence(quest_id, kind, ordinal, text):
        return {
            "evidenceId": f"Q{quest_id}:{kind}:{ordinal:04d}",
            "questId": quest_id,
            "kind": kind,
            "rawChinese": text,
            "sourceOrder": ordinal - 1,
        }

    return {
        "schemaVersion": 2,
        "sourceDigest": "sha256:side-source-fixture",
        "counts": {
            "quests": 4,
            "main": 1,
            "nonMain": 3,
            "cutscenes": 1,
            "characters": 1,
        },
        "quests": [
            {
                "questId": 1,
                "classification": "main",
                "isMainStoryInferred": True,
                "mainGroupIds": [1],
                "referencedQuestIds": [],
                "relationships": [],
                "zones": [10],
                "cutsceneIds": [],
                "characterIds": ["CHR1"],
                "alternateGroupIds": [],
                "policy": {},
                "loaStructure": {},
                "evidence": [evidence(1, "summary", 1, "村庄遭到袭击。")],
            },
            {
                "questId": 100,
                "classification": "non-main",
                "isMainStoryInferred": False,
                "mainGroupIds": [],
                "referencedQuestIds": [1],
                "relationships": [
                    {
                        "type": "precede",
                        "className": "QuestConditionPrecede",
                        "questIds": [1],
                        "offset": 1,
                        "confidence": "typed",
                    }
                ],
                "zones": [10],
                "cutsceneIds": ["C100"],
                "characterIds": ["CHR1"],
                "alternateGroupIds": [],
                "policy": {},
                "loaStructure": {},
                "evidence": [
                    evidence(100, "title", 1, "守望者的请求"),
                    evidence(100, "summary", 1, "守望者讲述灾祸前夜的异象。"),
                    evidence(100, "talk", 1, "那道红光从边境升起。"),
                ],
            },
            {
                "questId": 101,
                "classification": "non-main",
                "isMainStoryInferred": False,
                "mainGroupIds": [],
                "referencedQuestIds": [100],
                "relationships": [
                    {
                        "type": "precede",
                        "className": "QuestConditionPrecede",
                        "questIds": [100],
                        "offset": 2,
                        "confidence": "typed",
                    }
                ],
                "zones": [10],
                "cutsceneIds": [],
                "characterIds": [],
                "alternateGroupIds": [],
                "policy": {},
                "loaStructure": {},
                "evidence": [
                    evidence(101, "title", 1, "灾后余音"),
                    evidence(101, "summary", 1, "幸存者回忆灾祸后的清晨。"),
                ],
            },
            {
                "questId": 102,
                "classification": "non-main",
                "isMainStoryInferred": False,
                "mainGroupIds": [],
                "referencedQuestIds": [],
                "relationships": [],
                "zones": [],
                "cutsceneIds": [],
                "characterIds": [],
                "alternateGroupIds": [],
                "policy": {},
                "loaStructure": {},
                "evidence": [
                    evidence(102, "title", 1, "[指引]打开菜单"),
                    evidence(102, "stageObjective", 1, "点击菜单按钮。"),
                ],
            },
        ],
        "cutscenes": [
            {
                "cutsceneId": "C100",
                "status": "confirmed",
                "questIds": [100],
                "characterIds": ["CHR1"],
                "entries": [
                    {
                        "evidenceId": "C100:dialogue:0001",
                        "sequence": 1,
                        "textZh": "边境的风已经变了。",
                        "characterId": "CHR1",
                    }
                ],
            }
        ],
        "characters": [
            {
                "characterId": "CHR1",
                "displayName": "艾伦",
                "aliases": ["艾伦", "阿曼", "Armen", "아만"],
                "evidenceIds": [],
            }
        ],
    }


def write_main_candidate_fixture(root):
    document = {
        "schemaVersion": 2,
        "storyline": {
            "storylineId": "1",
            "groupIds": [1],
            "slug": "1",
            "displayTitle": "钥之石板与边境灾祸",
        },
        "titleZh": "钥之石板与边境灾祸",
        "synopsisZh": "村庄遭到袭击。",
        "synopsisProvenance": [
            {"textZh": "村庄遭到袭击。", "evidenceIds": ["Q1:summary:0001"]}
        ],
        "questIds": [1],
        "cutsceneIds": [],
        "scenes": [
            {
                "sceneId": "scene-1-001",
                "sequence": 1,
                "headingZh": "外景 · 边境村庄 · 夜",
                "questIds": [1],
                "cutsceneIds": [],
                "shots": [
                    {
                        "shotId": "shot-1-001",
                        "sequence": 1,
                        "characterAssessment": "identified",
                        "characters": [
                            {
                                "characterId": "CHR1",
                                "displayName": "艾伦",
                                "status": "known",
                                "confidence": 1.0,
                                "evidenceIds": ["Q1:summary:0001"],
                                "rationaleZh": "来源明确。",
                            }
                        ],
                        "blocks": [
                            {
                                "blockId": "block-1-001",
                                "type": "fact",
                                "textZh": "村庄遭到袭击。",
                                "provenance": {
                                    "mode": "normalized",
                                    "evidenceIds": ["Q1:summary:0001"],
                                },
                            }
                        ],
                        "provenance": {
                            "questEvidenceIds": ["Q1:summary:0001"],
                            "cutsceneEvidenceIds": [],
                        },
                    }
                ],
            }
        ],
        "dispositions": [],
        "metrics": {
            "questCount": 1,
            "cutsceneCount": 0,
            "sceneCount": 1,
            "shotCount": 1,
            "narrativeEvidenceCount": 1,
            "disposedEvidenceCount": 1,
        },
    }
    (root / "main" / "storylines").mkdir(parents=True)
    (root / "main" / "storylines" / "1.json").write_text(
        json.dumps(document, ensure_ascii=False),
        encoding="utf-8",
    )
    (root / "main" / "manifest.json").write_text(
        json.dumps(
            {
                "schemaVersion": 2,
                "storylines": [
                    {
                        "storylineId": "1",
                        "storyPath": "main/storylines/1.json",
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return document


class CacheTests(unittest.TestCase):
    def test_digest_cache_reuses_unchanged_values_and_invalidates_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = DigestCache(Path(directory))
            key1 = cache.make_key("storyline", {"source": [1]}, "prompt-v1")
            cache.put(key1, {"title": "cached"})
            self.assertEqual({"title": "cached"}, cache.get(key1))
            self.assertEqual(key1, cache.make_key("storyline", {"source": [1]}, "prompt-v1"))
            self.assertNotEqual(
                key1, cache.make_key("storyline", {"source": [2]}, "prompt-v1")
            )
            self.assertNotEqual(
                key1, cache.make_key("storyline", {"source": [1]}, "prompt-v2")
            )
            self.assertEqual(digest_value({"b": 2, "a": 1}), digest_value({"a": 1, "b": 2}))

    def test_pipeline_cache_key_includes_all_behavior_versions_and_can_be_invalidated(self):
        corpus = synthetic_corpus()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pipeline = StoryPipeline(
                corpus=corpus,
                metadata_generator=RecordingGenerator(),
                cache=DigestCache(root / "cache"),
                work_root=root / "work",
                public_root=root / "public",
                expectations={
                    "mainQuests": 37,
                    "storylines": 22,
                    "pilotQuests": 16,
                    "evidenceItems": 37,
                },
            )
            key = pipeline.cache_key_for_storyline("4+19")
            changed = StoryPipeline(
                corpus=corpus,
                metadata_generator=RecordingGenerator(),
                cache=DigestCache(root / "cache"),
                work_root=root / "work2",
                public_root=root / "public",
                expectations={
                    "mainQuests": 37,
                    "storylines": 22,
                    "pilotQuests": 16,
                    "evidenceItems": 37,
                },
                generator_version="generator-v-next",
            )
            self.assertNotEqual(key, changed.cache_key_for_storyline("4+19"))
            pipeline.cache.put(key, {"cached": True})
            self.assertTrue(pipeline.invalidate_storyline_cache("4+19"))
            self.assertIsNone(pipeline.cache.get(key))

    def test_main_cache_key_binds_source_prompt_policy_and_targeted_invalidation(self):
        corpus = synthetic_main_corpus()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pipeline = StoryPipeline(
                corpus=corpus,
                metadata_generator=RecordingGenerator(),
                cache=DigestCache(root / "cache"),
                work_root=root / "work",
                public_root=root / "public",
            )
            key = pipeline.cache_key_for_main_storyline("1")
            changed_source = StoryPipeline(
                corpus=synthetic_main_corpus("sha256:changed-source"),
                metadata_generator=RecordingGenerator(),
                cache=DigestCache(root / "cache"),
                work_root=root / "work2",
                public_root=root / "public",
            )
            with mock.patch.object(
                pipeline_module,
                "MAIN_PROMPT_VERSION",
                "main-cinematic-next",
            ):
                prompt_key = pipeline.cache_key_for_main_storyline("1")
            with mock.patch.object(
                pipeline_module,
                "MAIN_POLICY_VERSION",
                "cinematic-policy-next",
            ):
                policy_key = pipeline.cache_key_for_main_storyline("1")

            self.assertNotEqual(
                key,
                changed_source.cache_key_for_main_storyline("1"),
            )
            self.assertNotEqual(key, prompt_key)
            self.assertNotEqual(key, policy_key)
            pipeline.cache.put(key, {"cached": True})
            self.assertTrue(pipeline.invalidate_main_storyline_cache("1"))
            self.assertIsNone(pipeline.cache.get(key))

    def test_cli_supports_targeted_invalidate_and_removes_check_results(self):
        from tools.story_generation.cli import _parser

        parser = _parser()
        args = parser.parse_args(
            ["generate", "--invalidate", "4+19", "--invalidate", "10"]
        )
        self.assertEqual(["4+19", "10"], args.invalidate)
        with self.assertRaises(SystemExit):
            parser.parse_args(["auto", "--check-results", "trusted.json"])

    def test_default_frontend_checks_use_platform_specific_npm_executable(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pipeline = StoryPipeline(
                corpus=synthetic_corpus(),
                metadata_generator=RecordingGenerator(),
                cache=DigestCache(root / "cache"),
                work_root=root / "work",
                public_root=root / "public",
                expectations=FIXTURE_EXPECTATIONS,
            )
            npm_checks = (
                "frontendTests",
                "typecheck",
                "productionBuild",
                "endToEndTests",
            )
            windows = pipeline._default_verification_commands(
                platform_name="nt"
            )
            non_windows = pipeline._default_verification_commands(
                platform_name="posix"
            )
            self.assertTrue(
                all(windows[name][0] == "npm.cmd" for name in npm_checks)
            )
            self.assertTrue(
                all(non_windows[name][0] == "npm" for name in npm_checks)
            )


class SecretScanTests(unittest.TestCase):
    def test_pipeline_scans_with_exact_secret_values_not_redaction_canaries(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pipeline = StoryPipeline(
                corpus=synthetic_corpus(),
                metadata_generator=RecordingGenerator(),
                cache=DigestCache(root / "cache"),
                work_root=root / "work",
                public_root=root / "public",
                sensitive_values=(
                    "proxy.example",
                    "/v1/responses",
                    "super-secret-token-123456",
                ),
                secret_values=("super-secret-token-123456",),
                expectations=FIXTURE_EXPECTATIONS,
            )

            with mock.patch.object(
                pipeline_module,
                "scan_for_secrets",
            ) as scanner:
                pipeline.run("generate")

            self.assertTrue(scanner.call_args_list)
            for call in scanner.call_args_list:
                self.assertEqual(
                    ("super-secret-token-123456",),
                    tuple(call.kwargs["registered_values"]),
                )


class FullPipelineTests(unittest.TestCase):
    def test_declares_the_complete_cached_stage_order(self):
        self.assertEqual(
            (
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
            ),
            FullStoryPipeline.STAGES,
        )

    def test_side_screenplay_failure_retains_prior_caches_and_blocks_release(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cache = DigestCache(root / "cache")
            calls = []

            def handler(stage):
                def run(context):
                    calls.append(stage)
                    if stage == "side-screenplays":
                        raise RuntimeError("side screenplay failed")
                    return {"stage": stage}

                return run

            pipeline = FullStoryPipeline(
                source={
                    "schemaVersion": 2,
                    "sourceDigest": "sha256:full-pipeline-fixture",
                    "counts": {
                        "quests": 4006,
                        "main": 631,
                        "nonMain": 3375,
                        "cutscenes": 0,
                        "characters": 0,
                    },
                    "quests": [],
                    "cutscenes": [],
                    "characters": [],
                    "warnings": [],
                },
                cache=cache,
                work_root=root / "work",
                public_root=root / "public",
                stage_handlers={
                    stage: handler(stage)
                    for stage in FullStoryPipeline.STAGES
                },
            )

            with self.assertRaisesRegex(
                RuntimeError,
                "side screenplay failed",
            ):
                pipeline.run("auto-full")

            self.assertEqual(
                [
                    "source",
                    "cutscenes",
                    "main",
                    "side-classification",
                    "side-summaries",
                    "side-screenplays",
                ],
                calls,
            )
            for stage in (
                "source",
                "cutscenes",
                "main",
                "side-classification",
                "side-summaries",
            ):
                self.assertIsNotNone(
                    cache.get(pipeline.stage_cache_key(stage))
                )
            self.assertIsNone(
                cache.get(pipeline.stage_cache_key("side-screenplays"))
            )
            self.assertFalse((root / "public").exists())

    def test_targeted_invalidations_delegate_to_main_and_side_caches(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pipeline = FullStoryPipeline(
                source={
                    "schemaVersion": 2,
                    "sourceDigest": "sha256:full-invalidation-fixture",
                    "counts": {
                        "quests": 4006,
                        "main": 631,
                        "nonMain": 3375,
                        "cutscenes": 0,
                        "characters": 0,
                    },
                    "quests": [],
                    "cutscenes": [],
                    "characters": [],
                    "warnings": [],
                },
                cache=DigestCache(root / "cache"),
                work_root=root / "work",
                public_root=root / "public",
                main_root=root / "main",
            )
            main_helper = mock.Mock()
            side_helper = mock.Mock()
            main_helper.invalidate_main_storyline_cache.return_value = True
            side_helper.invalidate_side_quest_cache.return_value = True
            side_helper.invalidate_side_story_cache.return_value = True
            side_helper.invalidate_side_match_cache.return_value = True

            with mock.patch.object(
                pipeline,
                "_main",
                return_value=main_helper,
            ), mock.patch.object(
                pipeline,
                "_side",
                return_value=side_helper,
            ):
                self.assertTrue(
                    pipeline.invalidate_main_storyline_cache("1")
                )
                self.assertTrue(pipeline.invalidate_side_quest_cache(105103))
                self.assertTrue(
                    pipeline.invalidate_side_story_cache("S105103")
                )
                self.assertTrue(
                    pipeline.invalidate_side_match_cache("S105103")
                )

            main_helper.invalidate_main_storyline_cache.assert_called_once_with(
                "1"
            )
            side_helper.invalidate_side_quest_cache.assert_called_once_with(
                105103
            )
            side_helper.invalidate_side_story_cache.assert_called_once_with(
                "S105103"
            )
            side_helper.invalidate_side_match_cache.assert_called_once_with(
                "S105103",
                main_root=root / "main",
            )


class FullReleaseTests(unittest.TestCase):
    def release_fixture(self, root, *, fail_e2e=False):
        public = root / "public"
        dist = root / "dist"
        staging = root / "run" / "candidate"
        public.mkdir(parents=True)
        dist.mkdir(parents=True)
        staging.mkdir(parents=True)
        (public / "old.txt").write_text("old-public", encoding="utf-8")
        (dist / "old.txt").write_text("old-dist", encoding="utf-8")
        audit = {
            "schemaVersion": 2,
            "sourceDigest": "sha256:release-source",
            "coverage": {},
            "issues": [],
            "candidateContentPassed": True,
            "publishable": False,
        }
        (staging / "audit-report.json").write_text(
            json.dumps(audit),
            encoding="utf-8",
        )
        (staging / "manifest.json").write_text(
            json.dumps(
                {
                    "schemaVersion": 2,
                    "sourceDigest": "sha256:release-source",
                    "artifacts": {
                        "auditReportPath": "audit-report.json",
                    },
                }
            ),
            encoding="utf-8",
        )
        (staging / "content.json").write_text(
            '{"ok":true}',
            encoding="utf-8",
        )

        def verify(name):
            if name == "productionBuild":
                if dist.exists():
                    shutil.rmtree(dist)
                (dist / "story-data").mkdir(parents=True)
                (dist / "index.html").write_text(
                    "<!doctype html>",
                    encoding="utf-8",
                )
                shutil.copytree(
                    public,
                    dist / "story-data",
                    dirs_exist_ok=True,
                )
            if name == "endToEndTests" and fail_e2e:
                raise RuntimeError("fixture E2E failed")

        pipeline = FullStoryPipeline(
            source={
                "schemaVersion": 2,
                "sourceDigest": "sha256:release-source",
                "counts": {
                    "quests": 4006,
                    "main": 631,
                    "nonMain": 3375,
                    "cutscenes": 0,
                    "characters": 0,
                },
                "quests": [],
                "cutscenes": [],
            },
            cache=DigestCache(root / "cache"),
            work_root=root / "work",
            public_root=public,
            dist_root=dist,
            verification_runner=verify,
        )
        context = {
            "mode": "auto-full",
            "candidate-audit": audit,
            "export": {
                "stagingPath": str(staging),
                "runRoot": str(root / "run"),
            },
        }
        return pipeline, context, public, dist

    def test_release_binds_digests_and_atomically_promotes_public_and_dist(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pipeline, context, public, dist = self.release_fixture(root)

            frontend = pipeline._stage_frontend_tests(context)
            context["frontend-tests"] = frontend
            promoted = pipeline._stage_promotion(context)

            attestation = json.loads(
                (public / "release-attestation.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertTrue(attestation["publishable"])
            self.assertEqual(
                frontend["candidateArtifactDigest"],
                attestation["candidateArtifactDigest"],
            )
            self.assertEqual(
                frontend["auditReportDigest"],
                attestation["auditReportDigest"],
            )
            self.assertEqual(
                frontend["productionBuildDigest"],
                attestation["productionBuildDigest"],
            )
            self.assertEqual(
                (public / "manifest.json").read_bytes(),
                (dist / "story-data" / "manifest.json").read_bytes(),
            )
            self.assertTrue(promoted["promoted"])

    def test_release_validates_schema_v2_attestation_before_promotion(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pipeline, context, _, _ = self.release_fixture(root)
            frontend = pipeline._stage_frontend_tests(context)
            context["frontend-tests"] = frontend

            with mock.patch.object(
                pipeline_module,
                "validate_release_attestation",
                wraps=pipeline_module.validate_release_attestation,
            ) as validator:
                pipeline._stage_promotion(context)

            validator.assert_called_once()
            self.assertEqual(
                2,
                validator.call_args.kwargs["expected_schema_version"],
            )

    def test_failing_e2e_leaves_old_public_and_dist_byte_identical(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pipeline, context, public, dist = self.release_fixture(
                root,
                fail_e2e=True,
            )
            public_before = tree_digest(public)
            dist_before = tree_digest(dist)

            with self.assertRaisesRegex(
                RuntimeError,
                "fixture E2E failed",
            ):
                pipeline._stage_frontend_tests(context)

            self.assertEqual(public_before, tree_digest(public))
            self.assertEqual(dist_before, tree_digest(dist))


class MainSideExportTests(unittest.TestCase):
    def test_side_export_writes_story_quest_match_and_aggregate_artifacts(self):
        corpus = synthetic_side_corpus()
        classifications = {
            100: {"questId": 100, "category": "narrative-world"},
            101: {"questId": 101, "category": "narrative-world"},
            102: {"questId": 102, "category": "gameplay-guide"},
        }
        summaries = {
            100: {"questId": 100, "shortSummaryZh": "灾祸前夜。"},
            101: {"questId": 101, "shortSummaryZh": "灾后清晨。"},
        }
        story = {
            "schemaVersion": 2,
            "sideStory": {
                "sideStoryId": "S100",
                "rootQuestIds": [100],
                "orderedQuestIds": [100, 101],
                "branches": [],
                "classVariants": [],
                "orderingBasis": "typed-relationships",
                "warnings": [],
            },
            "availability": {
                "classKeys": [],
                "repeatable": False,
                "historicalEvent": False,
                "warnings": [],
            },
            "titleZh": "守望者的请求",
            "shortSummaryZh": "灾祸前夜。",
            "fullSummaryZh": "守望者讲述边境灾祸。",
            "fullSummaryProvenance": [],
            "questIds": [100, 101],
            "cutsceneIds": ["C100"],
            "scenes": [],
            "dispositions": [],
            "metrics": {},
        }
        matches = {
            "S100": [
                {
                    "sideStoryId": "S100",
                    "level": "confirmed",
                    "target": {
                        "storylineId": "1",
                        "sceneId": "scene-1-001",
                        "shotId": "shot-1-001",
                    },
                    "placement": "during",
                    "supplementType": "character-background",
                    "explanationZh": "存在显式任务关系。",
                    "evidenceSignals": [{"kind": "typed-quest-relation"}],
                    "availabilityWarnings": [],
                    "defaultRecommendation": True,
                }
            ]
        }
        audit = {
            "coverage": {
                "classifiedNonMainQuests": "3 / 3",
                "summarizedNarrativeQuests": "2 / 2",
                "assignedNarrativeQuests": "2 / 2",
                "sideStories": 1,
            },
            "candidateContentPassed": True,
        }

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = export_side_candidate(
                root,
                corpus=corpus,
                classifications=classifications,
                summaries=summaries,
                documents={"S100": story},
                matches=matches,
                audit=audit,
            )

            expected = (
                "side/manifest.json",
                "side/stories/S100.json",
                "side/quests/Q100.json",
                "side/quests/Q102.json",
                "side/downloads/S100.json",
                "side/downloads/S100.md",
                "matches/by-main/1.json",
                "matches/by-side/S100.json",
                "downloads/all-side-summaries.json",
                "downloads/all-side-summaries.md",
                "downloads/all-side-screenplays.json",
            )
            for relative in expected:
                self.assertTrue((root / relative).is_file(), relative)
            self.assertEqual(1, manifest["totals"]["sideStories"])
            self.assertEqual(3, manifest["totals"]["classifiedNonMainQuests"])

    def test_main_export_writes_isolated_v2_paths_and_shot_markdown(self):
        documents, corpus = (
            __import__(
                "tools.story_generation.tests.test_main_validation",
                fromlist=["aggregate_fixture"],
            )
            .aggregate_fixture()
        )
        document_map = {
            document["storyline"]["storylineId"]: document
            for document in documents
        }
        audit = {
            "coverage": {
                "mainQuests": "631 / 631",
                "mainStorylines": "22 / 22",
            },
            "issues": [],
            "errorCounts": {},
            "candidateContentPassed": True,
        }

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = export_main_candidate(
                root,
                corpus,
                document_map,
                audit,
            )

            expected = (
                "main/storylines/1.json",
                "main/downloads/1.json",
                "main/downloads/1.md",
                "main/manifest.json",
                "main/audit-report.json",
                "downloads/all-main.json",
                "downloads/all-main.md",
            )
            for relative in expected:
                self.assertTrue((root / relative).is_file(), relative)
            markdown = render_main_story_markdown(document_map["1"])
            self.assertIn("镜头", markdown)
            self.assertIn("出场角色", markdown)
            self.assertEqual(
                [
                    item["storylineId"]
                    for item in manifest["storylines"]
                ],
                sorted(
                    [item["storylineId"] for item in corpus["storylines"]],
                    key=storyline_sort_key,
                ),
            )
            self.assertFalse((root / "manifest.json").exists())


class FullExportTests(unittest.TestCase):
    def fixture(self):
        documents, _ = (
            __import__(
                "tools.story_generation.tests.test_main_validation",
                fromlist=["aggregate_fixture"],
            )
            .aggregate_fixture()
        )
        main_documents = {
            document["storyline"]["storylineId"]: document
            for document in documents
        }
        source_quests = []
        for quest_id in range(1, 632):
            source_quests.append(
                {
                    "questId": quest_id,
                    "classification": "main",
                    "relationships": [],
                    "zones": [],
                    "cutsceneIds": [],
                    "characterIds": [],
                    "evidence": [
                        {
                            "evidenceId": f"Q{quest_id}:summary:0001",
                            "questId": quest_id,
                            "kind": "summary",
                            "rawChinese": f"主线任务 {quest_id}。",
                            "normalizedChinese": f"主线任务 {quest_id}。",
                            "sourceOrder": 0,
                        }
                    ],
                }
            )
        source_quests.append(
            {
                "questId": 900100,
                "classification": "non-main",
                "relationships": [],
                "zones": [101],
                "cutsceneIds": ["C100"],
                "characterIds": ["CHR1"],
                "sourcePath": r"D:\private\quest.bin",
                "rawBinaryOffset": 123456,
                "prompt": "private prompt",
                "rawResponse": "private model response",
                "endpointUrl": "https://proxy.private/v1/responses",
                "bearerToken": "super-secret-token",
                "evidence": [
                    {
                        "evidenceId": "Q900100:summary:0001",
                        "questId": 900100,
                        "localizationKey": "que.900100.summary",
                        "kind": "summary",
                        "rawChinese": "守望者回忆灾祸前夜。",
                        "normalizedChinese": "守望者回忆灾祸前夜。",
                        "explicitlyReferenced": True,
                        "sourceOrder": 0,
                        "soundEvent": "event:/voice/guardian",
                        "rawBinaryOffset": 999,
                    }
                ],
            }
        )
        source_quests.append(
            {
                "questId": 900101,
                "classification": "non-main",
                "relationships": [],
                "zones": [],
                "cutsceneIds": [],
                "characterIds": [],
                "evidence": [],
            }
        )
        source = {
            "schemaVersion": 2,
            "generatedAtUtc": "2026-07-28T00:00:00+00:00",
            "sourceDigest": "sha256:full-export-fixture",
            "counts": {
                "quests": len(source_quests),
                "main": 631,
                "nonMain": 2,
                "cutscenes": 1,
                "characters": 1,
            },
            "quests": source_quests,
            "cutscenes": [],
            "characters": [],
            "warnings": [],
        }
        side_document = {
            "schemaVersion": 2,
            "sideStory": {
                "sideStoryId": "S900100",
                "rootQuestIds": [900100],
                "orderedQuestIds": [900100],
                "branches": [],
                "classVariants": [],
                "orderingBasis": "standalone",
                "warnings": [],
            },
            "availability": {
                "classKeys": [],
                "repeatable": False,
                "historicalEvent": False,
                "warnings": [],
            },
            "titleZh": "守望者的请求",
            "shortSummaryZh": "灾祸前夜。",
            "fullSummaryZh": "守望者回忆边境红光。",
            "fullSummaryProvenance": [
                {
                    "textZh": "守望者回忆边境红光。",
                    "evidenceIds": ["Q900100:summary:0001"],
                }
            ],
            "questIds": [900100],
            "cutsceneIds": ["C100"],
            "scenes": [
                {
                    "sceneId": "scene-S900100-001",
                    "sequence": 1,
                    "headingZh": "外景 · 边境岗哨 · 夜",
                    "questIds": [900100],
                    "cutsceneIds": ["C100"],
                    "shots": [
                        {
                            "shotId": "shot-S900100-001",
                            "sequence": 1,
                            "characterAssessment": "identified",
                            "characters": [
                                {
                                    "characterId": "CHR1",
                                    "displayName": "艾伦",
                                    "status": "inferred",
                                    "confidence": 0.8,
                                    "evidenceIds": [
                                        "Q900100:summary:0001"
                                    ],
                                    "rationaleZh": "来源支持。",
                                }
                            ],
                            "blocks": [
                                {
                                    "blockId": "block-S900100-001",
                                    "type": "fact",
                                    "textZh": "守望者回忆边境红光。",
                                    "provenance": {
                                        "mode": "normalized",
                                        "evidenceIds": [
                                            "Q900100:summary:0001"
                                        ],
                                    },
                                }
                            ],
                            "provenance": {
                                "questEvidenceIds": [
                                    "Q900100:summary:0001"
                                ],
                                "cutsceneEvidenceIds": [
                                    "C100:dialogue:0001"
                                ],
                            },
                        }
                    ],
                }
            ],
            "dispositions": [],
            "metrics": {
                "questCount": 1,
                "cutsceneCount": 1,
                "sceneCount": 1,
                "shotCount": 1,
                "narrativeEvidenceCount": 2,
                "disposedEvidenceCount": 2,
            },
        }
        summaries = {
            900100: {
                "questId": 900100,
                "shortSummaryZh": "灾祸前夜。",
                "prompt": "private summary prompt",
                "rawResponse": "private summary response",
                "facts": [
                    {
                        "textZh": "守望者回忆边境红光。",
                        "evidenceIds": ["Q900100:summary:0001"],
                    }
                ],
            }
        }
        cutscenes = [
            {
                "cutsceneId": "C100",
                "status": "confirmed",
                "questIds": [900100],
                "characterIds": ["CHR1"],
                "entries": [
                    {
                        "evidenceId": "C100:dialogue:0001",
                        "sequence": 1,
                        "textZh": "边境的风已经变了。",
                        "characterId": "CHR1",
                    }
                ],
                "sourcePath": r"D:\private\cutscene.bin",
                "rawResponse": "private cutscene response",
                "shotData": [
                    {
                        "label": "wide establishing shot",
                        "sourcePath": r"D:\private\camera.bin",
                        "rawBinaryOffset": 888,
                    }
                ],
            }
        ]
        matches = {
            "S900100": [
                {
                    "sideStoryId": "S900100",
                    "level": "high",
                    "target": {
                        "storylineId": "1",
                        "sceneId": "scene-1-001",
                        "shotId": "shot-1-001",
                    },
                    "placement": "during",
                    "supplementType": "worldbuilding",
                    "explanationZh": "共享区域与角色。",
                    "evidenceSignals": [
                        {"kind": "shared-zone"},
                        {"kind": "shared-character"},
                    ],
                    "availabilityWarnings": [],
                    "defaultRecommendation": True,
                }
            ]
        }
        audit = {
            "schemaVersion": 2,
            "generatedAtUtc": "2026-07-28T00:00:00+00:00",
            "sourceDigest": source["sourceDigest"],
            "coverage": {
                "quests": f"{len(source_quests)} / {len(source_quests)}",
                "mainQuests": "631 / 631",
                "mainStorylines": "22 / 22",
                "classifiedNonMainQuests": "2 / 2",
                "narrativeSideSummaries": "all / all",
                "sideScreenplays": "all / all",
            },
            "categoryCounts": {"narrative-world": 1, "system-only": 1},
            "matchLevelCounts": {"high": 1},
            "cutsceneCoverage": {"confirmedCutscenes": "1 / 1"},
            "errorCounts": {},
            "warningCounts": {},
            "issues": [],
            "candidateContentPassed": True,
            "publishable": False,
        }
        return (
            source,
            main_documents,
            {"S900100": side_document},
            summaries,
            cutscenes,
            matches,
            audit,
        )

    def test_writes_complete_schema_v2_candidate_tree(self):
        fixture = self.fixture()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = export_full_candidate(
                root,
                source=fixture[0],
                main_documents=fixture[1],
                side_documents=fixture[2],
                quest_summaries=fixture[3],
                cutscenes=fixture[4],
                matches=fixture[5],
                audit=fixture[6],
            )

            for relative in (
                "manifest.json",
                "audit-report.json",
                "main/manifest.json",
                "side/manifest.json",
                "quests/Q1.json",
                "quests/Q900100.json",
                "cutscenes/C100.json",
                "matches/by-main/1.json",
                "matches/by-side/S900100.json",
                "search-index.json",
                "downloads/all-main.json",
                "downloads/all-main.md",
                "downloads/all-side-summaries.json",
                "downloads/all-side-summaries.md",
                "downloads/all-side-screenplays.json",
            ):
                self.assertTrue((root / relative).is_file(), relative)
            self.assertEqual(2, manifest["schemaVersion"])
            self.assertEqual(633, manifest["counts"]["quests"])
            self.assertEqual(22, manifest["main"]["storylineCount"])
            self.assertEqual(1, manifest["side"]["storyCount"])

    def test_exports_public_projections_without_private_source_material(self):
        fixture = self.fixture()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            export_full_candidate(
                root,
                source=fixture[0],
                main_documents=fixture[1],
                side_documents=fixture[2],
                quest_summaries=fixture[3],
                cutscenes=fixture[4],
                matches=fixture[5],
                audit=fixture[6],
            )

            quest = json.loads(
                (root / "quests" / "Q900100.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(
                "event:/voice/guardian",
                quest["evidence"][0]["soundEvent"],
            )
            published = "\n".join(
                path.read_text(encoding="utf-8", errors="ignore")
                for path in root.rglob("*")
                if path.is_file()
            )
            self.assertIn("wide establishing shot", published)
            for forbidden in (
                r"D:\private\quest.bin",
                r"D:\private\cutscene.bin",
                "private prompt",
                "private model response",
                "private cutscene response",
                "private summary prompt",
                "private summary response",
                r"D:\private\camera.bin",
                "proxy.private",
                "super-secret-token",
                "rawBinaryOffset",
            ):
                self.assertNotIn(forbidden, published)


class ExportTests(unittest.TestCase):
    def test_markdown_and_json_have_block_and_citation_parity(self):
        corpus = synthetic_corpus()
        storyline = corpus["storylines"][0]
        quest_index = {quest["questId"]: quest for quest in corpus["quests"]}
        from tools.story_generation.screenplay import build_storyline_document

        document = build_storyline_document(
            storyline,
            quest_index,
            metadata=metadata_for(
                storyline, [quest_index[qid] for qid in storyline["questIds"]]
            ),
        )
        markdown = render_storyline_markdown(document)
        for scene in document["scenes"]:
            for block in scene["blocks"]:
                self.assertIn(block["textZh"], markdown)
                for quest_id in block["provenance"]["questIds"]:
                    self.assertIn(f"[Q{quest_id}]", markdown)

    def test_export_writes_manifest_storylines_evidence_search_audit_and_downloads(self):
        corpus = synthetic_corpus()
        quest_index = {quest["questId"]: quest for quest in corpus["quests"]}
        from tools.story_generation.screenplay import build_storyline_document

        storyline = corpus["storylines"][0]
        documents = {
            storyline["storylineId"]: build_storyline_document(
                storyline,
                quest_index,
                metadata=metadata_for(
                    storyline, [quest_index[qid] for qid in storyline["questIds"]]
                ),
            )
        }
        audit = {
            "schemaVersion": 1,
            "generatedAtUtc": "2026-07-27T12:00:00Z",
            "sourceDigest": "source-fixture",
            "candidateArtifactDigest": "",
            "model": "gpt-5.6-sol",
            "pilot": {
                "storylineId": "4+19",
                "expectedQuestCount": 16,
                "actualQuestCount": 16,
                "passed": True,
            },
            "coverage": {
                "totalMainQuests": 16,
                "coveredMainQuests": 16,
                "totalStorylines": 1,
                "validStorylines": 1,
                "totalEvidenceItems": 16,
                "disposedEvidenceItems": 16,
                "screenplayEvidenceItems": 16,
                "appendixEvidenceItems": 0,
            },
            "errorCounts": {},
            "warningCounts": {},
            "issues": [],
            "candidateContentPassed": True,
            "publishable": False,
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            export_candidate(root, corpus, documents, audit)
            expected = [
                "manifest.json",
                "audit-report.json",
                "search-index.json",
                "storylines/4-19.json",
                "evidence/Q1001.json",
                "downloads/4-19.json",
                "downloads/4-19.md",
                "downloads/all.json",
                "downloads/all.md",
            ]
            for relative in expected:
                self.assertTrue((root / relative).is_file(), relative)
            manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(
                {
                    "coveredMainQuests": 16,
                    "totalMainQuests": 16,
                    "validStorylines": 1,
                    "totalStorylines": 1,
                },
                manifest["totals"],
            )
            entry = manifest["storylines"][0]
            self.assertEqual("storylines/4-19.json", entry["storyPath"])
            self.assertEqual("downloads/4-19.md", entry["markdownPath"])
            self.assertEqual("downloads/4-19.json", entry["jsonPath"])
            self.assertEqual([4, 19], entry["groupIds"])
            self.assertEqual("4-19", entry["slug"])
            self.assertEqual(16, entry["questCount"])
            self.assertEqual(
                {
                    "searchIndexPath",
                    "auditReportPath",
                    "releaseAttestationPath",
                    "allMarkdownPath",
                    "allJsonPath",
                },
                set(manifest["artifacts"]),
            )
            public_evidence = (root / "evidence" / "Q1001.json").read_text(
                encoding="utf-8"
            )
            evidence_payload = json.loads(public_evidence)
            self.assertNotIn("schemaVersion", evidence_payload)
            self.assertTrue(evidence_payload["inferredMainStory"])
            self.assertIn("localizationKey", evidence_payload["evidence"][0])
            search = json.loads(
                (root / "search-index.json").read_text(encoding="utf-8")
            )
            self.assertEqual(1, search["schemaVersion"])
            self.assertTrue(search["results"])
            self.assertTrue(
                all(
                    result["kind"] in {"screenplay", "evidence", "appendix"}
                    for result in search["results"]
                )
            )

    def test_search_includes_quest_titles_speakers_adaptations_and_appendix_reasons(self):
        corpus = synthetic_corpus()
        quest_index = {quest["questId"]: quest for quest in corpus["quests"]}
        from tools.story_generation.screenplay import build_storyline_document

        storyline = corpus["storylines"][0]
        first_quest = quest_index[storyline["questIds"][0]]
        first_quest["evidence"].append(
            {
                "evidenceId": f"Q{first_quest['questId']}:dialogue:0001",
                "questId": first_quest["questId"],
                "localizationKey": "que.dialogue",
                "kind": "dialogue",
                "rawChinese": "马上出发。",
                "normalizedChinese": "马上出发。",
                "explicitlyReferenced": True,
                "sourceOrder": 1,
            }
        )
        metadata = metadata_for(
            storyline, [quest_index[qid] for qid in storyline["questIds"]]
        )
        metadata["characterProposals"] = [
            {
                "displayName": "守卫（推断）",
                "status": "inferred",
                "confidence": 0.8,
                "evidenceIds": [
                    f"Q{first_quest['questId']}:dialogue:0001"
                ],
                "rationaleZh": "来源支持。",
            }
        ]
        document = build_storyline_document(
            storyline, quest_index, metadata=metadata
        )
        audit = {
            "schemaVersion": 1,
            "generatedAtUtc": "2026-07-27T12:00:00Z",
            "sourceDigest": "source",
            "candidateArtifactDigest": "",
            "model": "gpt-5.6-sol",
            "pilot": {
                "storylineId": "4+19",
                "expectedQuestCount": 16,
                "actualQuestCount": 16,
                "passed": True,
            },
            "coverage": {
                "totalMainQuests": 16,
                "coveredMainQuests": 16,
                "totalStorylines": 1,
                "validStorylines": 1,
                "totalEvidenceItems": 17,
                "disposedEvidenceItems": 17,
                "screenplayEvidenceItems": 17,
                "appendixEvidenceItems": 0,
            },
            "errorCounts": {},
            "warningCounts": {},
            "issues": [],
            "candidateContentPassed": True,
            "publishable": False,
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            export_candidate(
                root, corpus, {"4+19": document}, audit
            )
            search_text = (root / "search-index.json").read_text(
                encoding="utf-8"
            )
            self.assertIn(str(first_quest["questId"]), search_text)
            self.assertIn(first_quest["title"], search_text)
            self.assertIn("守卫（推断）", search_text)
            self.assertIn("角色名来自经证据约束的模型推断建议", search_text)

    def test_secret_scan_detects_exact_values_and_patterns(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            safe = root / "safe.json"
            safe.write_text('{"model":"gpt-5.6-sol"}', encoding="utf-8")
            scan_for_secrets([root], registered_values={"super-secret"})
            safe.write_text(
                '{"Authorization":"Bearer super-secret"}',
                encoding="utf-8",
            )
            with self.assertRaises(SecretLeakError):
                scan_for_secrets([root], registered_values={"super-secret"})

    def test_secret_scan_deduplicates_overlapping_resolved_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            nested = root / "nested"
            nested.mkdir()
            target = nested / "safe.txt"
            target.write_text("safe", encoding="utf-8")
            original_read_bytes = Path.read_bytes
            reads = []

            def counting_read_bytes(path):
                reads.append(path.resolve())
                return original_read_bytes(path)

            with mock.patch.object(Path, "read_bytes", counting_read_bytes):
                scan_for_secrets([root, nested, target])

            self.assertEqual(1, reads.count(target.resolve()))

    def test_production_tree_digest_excludes_release_attestation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "index.html").write_text("<html></html>", encoding="utf-8")
            digest = production_tree_digest(root)
            (root / "release-attestation.json").write_text(
                '{"publishable":true}',
                encoding="utf-8",
            )
            self.assertEqual(digest, production_tree_digest(root))

    def test_candidate_digest_excludes_audit_but_production_digest_includes_it(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "index.html").write_text("<html></html>", encoding="utf-8")
            candidate_digest = candidate_tree_digest(root)
            production_digest = production_tree_digest(root)
            (root / "audit-report.json").write_text(
                '{"publishable":false}',
                encoding="utf-8",
            )
            self.assertEqual(candidate_digest, candidate_tree_digest(root))
            self.assertNotEqual(production_digest, production_tree_digest(root))

    def test_tree_digests_bind_raw_json_bytes_and_arbitrary_digest_named_fields(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            payload = root / "payload.json"
            payload.write_bytes(b'{"value":1}')
            candidate_digest = candidate_tree_digest(root)
            production_digest = production_tree_digest(root)
            payload.write_bytes(b'{ "value": 1 }')
            self.assertNotEqual(candidate_digest, candidate_tree_digest(root))
            self.assertNotEqual(production_digest, production_tree_digest(root))

            for field in (
                "candidateArtifactDigest",
                "auditReportDigest",
                "productionBuildDigest",
            ):
                with self.subTest(field=field):
                    payload.write_text(
                        json.dumps(
                            {"nested": {field: "first"}},
                            separators=(",", ":"),
                        ),
                        encoding="utf-8",
                    )
                    candidate_digest = candidate_tree_digest(root)
                    production_digest = production_tree_digest(root)
                    payload.write_text(
                        json.dumps(
                            {"nested": {field: "second"}},
                            separators=(",", ":"),
                        ),
                        encoding="utf-8",
                    )
                    self.assertNotEqual(
                        candidate_digest,
                        candidate_tree_digest(root),
                    )
                    self.assertNotEqual(
                        production_digest,
                        production_tree_digest(root),
                    )

    def test_tree_digest_exclusions_match_only_exact_artifact_paths(self):
        cases = (
            ("not-release-attestation.json", True, True),
            ("not-audit-report.json", True, True),
            ("nested/release-attestation.json", True, True),
            ("nested/audit-report.json", True, True),
            ("audit-report.json", False, True),
            ("release-attestation.json", False, False),
            ("story-data/audit-report.json", False, True),
            ("story-data/release-attestation.json", False, False),
        )
        for relative, candidate_changes, production_changes in cases:
            with self.subTest(relative=relative):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    (root / "index.html").write_text(
                        "<html></html>",
                        encoding="utf-8",
                    )
                    candidate_digest = candidate_tree_digest(root)
                    production_digest = production_tree_digest(root)
                    path = root / relative
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text("artifact", encoding="utf-8")
                    self.assertEqual(
                        candidate_changes,
                        candidate_digest != candidate_tree_digest(root),
                    )
                    self.assertEqual(
                        production_changes,
                        production_digest != production_tree_digest(root),
                    )

    def test_tree_digests_project_only_precise_circular_json_fields(self):
        for prefix in (Path(), Path("story-data")):
            with self.subTest(prefix=prefix.as_posix()):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    story_root = root / prefix
                    downloads = story_root / "downloads"
                    downloads.mkdir(parents=True)
                    manifest_path = story_root / "manifest.json"
                    all_path = downloads / "all.json"
                    manifest = {
                        "artifacts": {
                            "auditReportDigest": "audit-one",
                            "productionBuildDigest": "build-one",
                        },
                        "nested": {
                            "auditReportDigest": "nested-audit-one",
                            "productionBuildDigest": "nested-build-one",
                        },
                    }
                    all_payload = {
                        "audit": {
                            "candidateArtifactDigest": "candidate-one",
                            "nested": {
                                "candidateArtifactDigest": "nested-one",
                            },
                        },
                        "candidateArtifactDigest": "outer-one",
                    }
                    manifest_path.write_text(
                        json.dumps(manifest, separators=(",", ":")),
                        encoding="utf-8",
                    )
                    all_path.write_text(
                        json.dumps(all_payload, separators=(",", ":")),
                        encoding="utf-8",
                    )
                    candidate_digest = candidate_tree_digest(root)
                    production_digest = production_tree_digest(root)

                    manifest["artifacts"]["auditReportDigest"] = "audit-two"
                    manifest["artifacts"]["productionBuildDigest"] = "build-two"
                    all_payload["audit"]["candidateArtifactDigest"] = (
                        "candidate-two"
                    )
                    manifest_path.write_text(
                        json.dumps(manifest, separators=(",", ":")),
                        encoding="utf-8",
                    )
                    all_path.write_text(
                        json.dumps(all_payload, separators=(",", ":")),
                        encoding="utf-8",
                    )
                    self.assertEqual(
                        candidate_digest,
                        candidate_tree_digest(root),
                    )
                    self.assertNotEqual(
                        production_digest,
                        production_tree_digest(root),
                    )

                    manifest["nested"]["auditReportDigest"] = (
                        "nested-audit-two"
                    )
                    manifest_path.write_text(
                        json.dumps(manifest, separators=(",", ":")),
                        encoding="utf-8",
                    )
                    self.assertNotEqual(
                        candidate_digest,
                        candidate_tree_digest(root),
                    )
                    self.assertNotEqual(
                        production_digest,
                        production_tree_digest(root),
                    )

    def test_production_digest_binds_known_audit_and_candidate_digest_fields(self):
        cases = (
            (
                Path("manifest.json"),
                ("artifacts", "auditReportDigest"),
            ),
            (
                Path("story-data") / "manifest.json",
                ("artifacts", "auditReportDigest"),
            ),
            (
                Path("downloads") / "all.json",
                ("audit", "candidateArtifactDigest"),
            ),
            (
                Path("story-data") / "downloads" / "all.json",
                ("audit", "candidateArtifactDigest"),
            ),
        )
        for relative, field_path in cases:
            with self.subTest(relative=relative.as_posix()):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    path = root / relative
                    path.parent.mkdir(parents=True, exist_ok=True)
                    if field_path[0] == "artifacts":
                        value = {
                            "artifacts": {
                                "auditReportDigest": "audit-one",
                                "productionBuildDigest": "build-one",
                            }
                        }
                    else:
                        value = {
                            "audit": {
                                "candidateArtifactDigest": "candidate-one",
                            }
                        }
                    path.write_text(
                        json.dumps(value, separators=(",", ":")),
                        encoding="utf-8",
                    )
                    digest = production_tree_digest(root)
                    value[field_path[0]][field_path[1]] += "-changed"
                    path.write_text(
                        json.dumps(value, separators=(",", ":")),
                        encoding="utf-8",
                    )
                    self.assertNotEqual(
                        digest,
                        production_tree_digest(root),
                    )

    def test_production_digest_projects_only_manifest_production_build_digest(self):
        for relative in (
            Path("manifest.json"),
            Path("story-data") / "manifest.json",
        ):
            with self.subTest(relative=relative.as_posix()):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    path = root / relative
                    path.parent.mkdir(parents=True, exist_ok=True)
                    manifest = {
                        "artifacts": {
                            "auditReportDigest": "audit",
                            "productionBuildDigest": "build-one",
                        }
                    }
                    path.write_text(
                        json.dumps(manifest, separators=(",", ":")),
                        encoding="utf-8",
                    )
                    digest = production_tree_digest(root)
                    manifest["artifacts"]["productionBuildDigest"] = (
                        "build-two"
                    )
                    path.write_text(
                        json.dumps(manifest, separators=(",", ":")),
                        encoding="utf-8",
                    )
                    self.assertEqual(
                        digest,
                        production_tree_digest(root),
                    )

    def test_atomic_promotion_replaces_target_and_consumes_staging(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "public"
            staging = root / "staging"
            target.mkdir()
            staging.mkdir()
            (target / "old.txt").write_text("old", encoding="utf-8")
            (staging / "new.txt").write_text("new", encoding="utf-8")
            atomic_promote(staging, target)
            self.assertFalse(staging.exists())
            self.assertFalse((target / "old.txt").exists())
            self.assertEqual("new", (target / "new.txt").read_text(encoding="utf-8"))

    def test_atomic_promotion_cleanup_failure_is_nonfatal_after_commit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "public"
            staging = root / "staging"
            target.mkdir()
            staging.mkdir()
            (target / "old.txt").write_text("old", encoding="utf-8")
            (staging / "new.txt").write_text("new", encoding="utf-8")
            original_rmtree = export_module.shutil.rmtree

            def fail_backup_cleanup(path, *args, **kwargs):
                if ".backup-" in Path(path).name:
                    raise OSError("cleanup failed")
                return original_rmtree(path, *args, **kwargs)

            with mock.patch.object(
                export_module.shutil,
                "rmtree",
                side_effect=fail_backup_cleanup,
            ):
                try:
                    atomic_promote(staging, target)
                except Exception as error:
                    self.fail(f"committed promotion reported failure: {error}")

            self.assertEqual(
                "new",
                (target / "new.txt").read_text(encoding="utf-8"),
            )

    def test_atomic_promote_many_rolls_back_when_second_target_fails(self):
        promote_many = getattr(export_module, "atomic_promote_many", None)
        self.assertIsNotNone(promote_many)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first_target = root / "public"
            second_target = root / "dist"
            first_staging = root / "release-public"
            second_staging = root / "release-dist"
            for path, value in (
                (first_target, "old-public"),
                (second_target, "old-dist"),
                (first_staging, "new-public"),
                (second_staging, "new-dist"),
            ):
                path.mkdir()
                (path / "value.txt").write_text(value, encoding="utf-8")
            original_replace = export_module.os.replace

            def fail_second(source, target):
                if (
                    Path(source).resolve() == second_staging.resolve()
                    and Path(target).resolve() == second_target.resolve()
                ):
                    raise OSError("second target failed")
                return original_replace(source, target)

            with mock.patch.object(
                export_module.os,
                "replace",
                side_effect=fail_second,
            ):
                with self.assertRaisesRegex(OSError, "second target failed"):
                    promote_many(
                        (
                            (first_staging, first_target),
                            (second_staging, second_target),
                        )
                    )

            self.assertEqual(
                "old-public",
                (first_target / "value.txt").read_text(encoding="utf-8"),
            )
            self.assertEqual(
                "old-dist",
                (second_target / "value.txt").read_text(encoding="utf-8"),
            )

    def test_atomic_promote_many_cleanup_failure_is_nonfatal_after_commit(self):
        promote_many = getattr(export_module, "atomic_promote_many", None)
        self.assertIsNotNone(promote_many)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pairs = []
            for name in ("public", "dist"):
                target = root / name
                staging = root / f"release-{name}"
                target.mkdir()
                staging.mkdir()
                (target / "value.txt").write_text("old", encoding="utf-8")
                (staging / "value.txt").write_text("new", encoding="utf-8")
                pairs.append((staging, target))
            original_rmtree = export_module.shutil.rmtree

            def fail_backup_cleanup(path, *args, **kwargs):
                if ".backup-" in Path(path).name:
                    raise OSError("cleanup failed")
                return original_rmtree(path, *args, **kwargs)

            with mock.patch.object(
                export_module.shutil,
                "rmtree",
                side_effect=fail_backup_cleanup,
            ):
                try:
                    promote_many(pairs)
                except Exception as error:
                    self.fail(f"committed pair promotion reported failure: {error}")

            for _, target in pairs:
                self.assertEqual(
                    "new",
                    (target / "value.txt").read_text(encoding="utf-8"),
                )

    def test_repository_release_lock_fails_fast_on_contention(self):
        repository_lock = getattr(export_module, "repository_release_lock", None)
        self.assertIsNotNone(repository_lock)
        with tempfile.TemporaryDirectory() as directory:
            lock_path = Path(directory) / "release.lock"
            with repository_lock(lock_path):
                with self.assertRaisesRegex(
                    RuntimeError,
                    "^story release lock is already held$",
                ):
                    with repository_lock(lock_path):
                        self.fail("contended lock was acquired")

    def test_publication_release_lock_path_uses_resolved_target_identity(self):
        lock_path_for = getattr(
            export_module,
            "publication_release_lock_path",
            None,
        )
        self.assertIsNotNone(lock_path_for)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            public = root / "outputs" / "public"
            dist = root / "outputs" / "dist"
            first = lock_path_for(public, dist)
            second = lock_path_for(
                public.parent / "." / public.name,
                dist.parent / "." / dist.name,
            )

            self.assertEqual(first, second)
            self.assertEqual(
                Path(tempfile.gettempdir()).resolve()
                / "lostark-explorer-release-locks",
                first.parent,
            )
            self.assertRegex(first.name, r"^[0-9a-f]{64}\.lock$")
            self.assertFalse(first.is_relative_to(root.resolve()))
            self.assertFalse(first.exists())

    def test_secret_scan_excludes_only_the_exact_held_release_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            work_root = Path(directory)
            lock_path = work_root / ".release.lock"
            with export_module.repository_release_lock(lock_path):
                scan_for_secrets(
                    [work_root],
                    excluded_paths=[lock_path],
                    registered_values={"registered-secret"},
                )
                (work_root / "retained.log").write_text(
                    "registered-secret",
                    encoding="utf-8",
                )
                with self.assertRaises(SecretLeakError):
                    scan_for_secrets(
                        [work_root],
                        excluded_paths=[lock_path],
                        registered_values={"registered-secret"},
                    )


def verification_commands(root: Path, public: Path, dist: Path):
    log = root / "verification.log"

    def marker(name):
        return [
            sys.executable,
            "-c",
            (
                "from pathlib import Path;"
                f"p=Path(r'{log}');"
                f"p.write_text((p.read_text() if p.exists() else '')+'{name}\\n')"
            ),
        ]

    build_script = (
        "from pathlib import Path;import shutil;"
        f"log=Path(r'{log}');"
        "log.write_text((log.read_text() if log.exists() else '')+'BUILD\\n');"
        f"src=Path(r'{public}');dst=Path(r'{dist}');"
        "assert not (src/'release-attestation.json').exists(),"
        "'production build saw release-attestation.json';"
        "shutil.rmtree(dst,ignore_errors=True);"
        "dst.mkdir(parents=True,exist_ok=True);"
        "shutil.copytree(src,dst/'story-data');"
        "(dst/'index.html').write_text('<html></html>',encoding='utf-8')"
    )
    e2e_script = (
        "from pathlib import Path;import json;"
        f"log=Path(r'{log}');"
        "log.write_text((log.read_text() if log.exists() else '')+'E2E\\n');"
        f"public=Path(r'{public}');"
        "audit=json.loads((public/'audit-report.json').read_text(encoding='utf-8'));"
        "assert audit['candidateContentPassed'] is True;"
        "attestation_path=public/'release-attestation.json';"
        "assert not attestation_path.exists()"
    )
    return {
        "pythonTests": marker("PYTHON"),
        "frontendTests": marker("FRONTEND"),
        "typecheck": marker("TYPECHECK"),
        "productionBuild": [sys.executable, "-c", build_script],
        "endToEndTests": [sys.executable, "-c", e2e_script],
    }


class PipelineTests(unittest.TestCase):
    def make_pipeline(
        self,
        root,
        *,
        corpus=None,
        generator=None,
        sensitive=(),
        cache=None,
    ):
        corpus = corpus or synthetic_corpus()
        public = root / "public"
        dist = root / "dist"
        return StoryPipeline(
            corpus=corpus,
            metadata_generator=generator or RecordingGenerator(),
            cache=cache or DigestCache(root / "cache"),
            work_root=root / "work",
            public_root=public,
            dist_root=dist,
            repo_root=root,
            frontend_root=root / "frontend",
            verification_commands=verification_commands(root, public, dist),
            sensitive_values=sensitive,
            expectations=FIXTURE_EXPECTATIONS,
        )

    def test_production_defaults_reject_synthetic_counts(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pipeline = StoryPipeline(
                corpus=synthetic_corpus(),
                metadata_generator=RecordingGenerator(),
                cache=DigestCache(root / "cache"),
                work_root=root / "work",
                public_root=root / "public",
            )
            with self.assertRaisesRegex(RuntimeError, "631"):
                pipeline.run("generate")

    def test_run_main_builds_and_exports_all_naturally_ordered_documents(self):
        corpus = synthetic_main_corpus()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pipeline = StoryPipeline(
                corpus=corpus,
                metadata_generator=RecordingGenerator(),
                cache=DigestCache(root / "cache"),
                work_root=root / "work",
                public_root=root / "public",
            )

            result = pipeline.run_main()

            self.assertEqual(
                sorted(
                    [item["storylineId"] for item in corpus["storylines"]],
                    key=storyline_sort_key,
                ),
                list(result["documents"]),
            )
            self.assertEqual(
                "22 / 22",
                result["audit"]["coverage"]["mainStorylines"],
            )
            self.assertEqual(
                "631 / 631",
                result["audit"]["coverage"]["mainQuests"],
            )
            self.assertTrue(result["audit"]["candidateContentPassed"])
            self.assertTrue(
                (root / "public" / "main" / "manifest.json").is_file()
            )

    def test_run_side_generates_complete_audited_artifacts_without_mutating_main(self):
        corpus = synthetic_side_corpus()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            main_root = root / "main-candidate"
            write_main_candidate_fixture(main_root)
            main_before = candidate_tree_digest(main_root)
            pipeline = StoryPipeline(
                corpus=corpus,
                metadata_generator=RecordingGenerator(),
                cache=DigestCache(root / "cache"),
                work_root=root / "work",
                public_root=root / "full-candidate",
            )

            result = pipeline.run_side(main_root=main_root)

            self.assertEqual(
                "3 / 3",
                result["audit"]["coverage"]["classifiedNonMainQuests"],
            )
            self.assertEqual(
                "2 / 2",
                result["audit"]["coverage"]["summarizedNarrativeQuests"],
            )
            self.assertEqual(1, len(result["documents"]))
            self.assertTrue(result["audit"]["candidateContentPassed"])
            self.assertEqual(main_before, candidate_tree_digest(main_root))
            self.assertTrue(
                (
                    root
                    / "full-candidate"
                    / "side"
                    / "stories"
                    / "S100.json"
                ).is_file()
            )

            validation = pipeline.validate_side(main_root=main_root)
            self.assertTrue(validation["candidateContentPassed"])

    def test_side_cache_namespaces_support_targeted_invalidation(self):
        corpus = synthetic_side_corpus()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            main_root = root / "main-candidate"
            write_main_candidate_fixture(main_root)
            pipeline = StoryPipeline(
                corpus=corpus,
                metadata_generator=RecordingGenerator(),
                cache=DigestCache(root / "cache"),
                work_root=root / "work",
                public_root=root / "full-candidate",
            )
            pipeline.run_side(main_root=main_root)

            self.assertTrue(pipeline.invalidate_side_quest_cache(100))
            self.assertTrue(pipeline.invalidate_side_story_cache("S100"))
            self.assertTrue(pipeline.invalidate_side_match_cache("S100"))

    def test_side_cache_keys_bind_narrative_filter_version(self):
        corpus = synthetic_side_corpus()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            main_root = root / "main-candidate"
            write_main_candidate_fixture(main_root)
            pipeline = StoryPipeline(
                corpus=corpus,
                metadata_generator=RecordingGenerator(),
                cache=DigestCache(root / "cache"),
                work_root=root / "work",
                public_root=root / "full-candidate",
            )
            baseline = {
                "classification": pipeline.cache_key_for_side_classification(
                    100
                ),
                "summary": pipeline.cache_key_for_side_summary(100),
                "story": pipeline.cache_key_for_side_story("S100"),
                "match": pipeline.cache_key_for_side_match(
                    "S100",
                    main_root=main_root,
                ),
            }

            with mock.patch.object(
                pipeline_module,
                "NARRATIVE_FILTER_VERSION",
                "narrative-filter-future",
            ):
                changed = {
                    "classification": (
                        pipeline.cache_key_for_side_classification(100)
                    ),
                    "summary": pipeline.cache_key_for_side_summary(100),
                    "story": pipeline.cache_key_for_side_story("S100"),
                    "match": pipeline.cache_key_for_side_match(
                        "S100",
                        main_root=main_root,
                    ),
                }

            self.assertEqual(set(baseline), set(changed))
            self.assertTrue(
                all(
                    baseline[key] != changed[key]
                    for key in baseline
                )
            )

    def test_main_cache_key_binds_narrative_filter_version(self):
        corpus = synthetic_main_corpus()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pipeline = StoryPipeline(
                corpus=corpus,
                metadata_generator=RecordingGenerator(),
                cache=DigestCache(root / "cache"),
                work_root=root / "work",
                public_root=root / "main-candidate",
            )
            baseline = pipeline.cache_key_for_main_storyline("1")

            with mock.patch.object(
                pipeline_module,
                "NARRATIVE_FILTER_VERSION",
                "narrative-filter-future",
            ):
                changed = pipeline.cache_key_for_main_storyline("1")

            self.assertNotEqual(baseline, changed)

    def test_side_pipeline_keeps_all_default_matches_and_bounds_thematic_references(self):
        matches = [
            {
                "level": "confirmed",
                "defaultRecommendation": True,
                "target": {"storylineId": "1", "shotId": "confirmed"},
            },
            {
                "level": "high",
                "defaultRecommendation": True,
                "target": {"storylineId": "1", "shotId": "high"},
            },
            *[
                {
                    "level": "thematic",
                    "defaultRecommendation": False,
                    "target": {
                        "storylineId": "1",
                        "shotId": f"thematic-{index}",
                    },
                }
                for index in range(12)
            ],
        ]

        selected = StoryPipeline._select_side_matches(matches)

        self.assertEqual(
            ["confirmed", "high"],
            [item["level"] for item in selected[:2]],
        )
        self.assertEqual(
            5,
            sum(item["level"] == "thematic" for item in selected),
        )
        self.assertEqual(7, len(selected))

    def test_deterministic_main_assembly_excludes_blank_cutscene_entries(self):
        corpus = {
            "schemaVersion": 2,
            "sourceDigest": "sha256:blank-cutscene",
            "characters": [],
            "storylines": [
                {
                    "storylineId": "1",
                    "groupIds": [1],
                    "slug": "1",
                    "displayTitle": "钥之石板与边境灾祸",
                    "questIds": [1],
                }
            ],
            "quests": [
                {
                    "questId": 1,
                    "title": "开始",
                    "cutsceneIds": ["C1"],
                    "characterIds": [],
                    "evidence": [
                        {
                            "evidenceId": "Q1:summary:0001",
                            "kind": "summary",
                            "normalizedChinese": "主角发现剧情线索。",
                        }
                    ],
                }
            ],
            "cutscenes": [
                {
                    "cutsceneId": "C1",
                    "status": "confirmed",
                    "questIds": [1],
                    "characterIds": [],
                    "entries": [
                        {
                            "evidenceId": "C1:dialogue:0001",
                            "sequence": 1,
                            "textZh": "必须继续前进。",
                        },
                        {
                            "evidenceId": "C1:dialogue:0002",
                            "sequence": 2,
                            "textZh": "  ",
                        },
                    ],
                }
            ],
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pipeline = StoryPipeline(
                corpus=corpus,
                metadata_generator=RecordingGenerator(),
                cache=DigestCache(root / "cache"),
                work_root=root / "work",
                public_root=root / "public",
            )
            storyline, quests, cutscenes = pipeline._main_story_parts("1")
            source = pipeline._main_source(
                storyline,
                quests,
                cutscenes,
            )
            assembly = pipeline._deterministic_main_assembly(
                storyline,
                quests,
                cutscenes,
                source,
            )

            self.assertEqual([], validate_main_assembly(assembly, source))
            shot_ids = assembly["scenes"][0]["shots"][0]["evidenceIds"]
            self.assertIn("C1:dialogue:0001", shot_ids)
            self.assertNotIn("C1:dialogue:0002", shot_ids)

    def test_deterministic_main_assembly_infers_cn_character_from_two_signals(self):
        corpus = {
            "schemaVersion": 2,
            "sourceDigest": "sha256:character-signals",
            "characters": [
                {
                    "characterId": "CHR00010091",
                    "displayName": "艾伦",
                    "aliases": ["艾伦", "阿曼", "아만", "Armen"],
                    "npcIds": [10091],
                    "localizationKeys": ["tip.name.npc.armen"],
                    "evidenceIds": [],
                }
            ],
            "storylines": [
                {
                    "storylineId": "1",
                    "groupIds": [1],
                    "slug": "1",
                    "displayTitle": "钥之石板与边境灾祸",
                    "questIds": [1],
                }
            ],
            "quests": [
                {
                    "questId": 1,
                    "title": "开始",
                    "cutsceneIds": [],
                    "characterIds": [],
                    "evidence": [
                        {
                            "evidenceId": "Q1:summary:0001",
                            "kind": "summary",
                            "normalizedChinese": "艾伦在圣泉等待主角。",
                        },
                        {
                            "evidenceId": "Q1:dialogue:0001",
                            "kind": "dialogue",
                            "normalizedChinese": "啊！你来了。",
                            "soundEvent": (
                                "S_Dialog_Arthemis1."
                                "Aman_que_206002_Talk_01"
                            ),
                        },
                    ],
                }
            ],
            "cutscenes": [],
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pipeline = StoryPipeline(
                corpus=corpus,
                metadata_generator=RecordingGenerator(),
                cache=DigestCache(root / "cache"),
                work_root=root / "work",
                public_root=root / "public",
            )
            storyline, quests, cutscenes = pipeline._main_story_parts("1")
            source = pipeline._main_source(
                storyline,
                quests,
                cutscenes,
            )
            assembly = pipeline._deterministic_main_assembly(
                storyline,
                quests,
                cutscenes,
                source,
            )

            self.assertEqual([], validate_main_assembly(assembly, source))
            proposal = assembly["scenes"][0]["shots"][0][
                "characterProposals"
            ][0]
            self.assertEqual("艾伦", proposal["displayName"])
            self.assertEqual("inferred", proposal["status"])
            self.assertGreaterEqual(proposal["confidence"], 0.75)
            self.assertEqual(
                {
                    "Q1:summary:0001",
                    "Q1:dialogue:0001",
                },
                set(proposal["evidenceIds"]),
            )

    def test_validate_main_reads_existing_candidate_without_regenerating(self):
        corpus = synthetic_main_corpus()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            generator = RecordingGenerator()
            pipeline = StoryPipeline(
                corpus=corpus,
                metadata_generator=generator,
                cache=DigestCache(root / "cache"),
                work_root=root / "work",
                public_root=root / "public",
            )
            pipeline.run_main()

            report = pipeline.validate_main()

            self.assertTrue(report["candidateContentPassed"])
            self.assertEqual("22 / 22", report["coverage"]["mainStorylines"])
            self.assertEqual([], generator.calls)

    def test_pilot_runs_first_and_full_generate_enforces_honest_fixture_counts(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            generator = RecordingGenerator()
            pipeline = self.make_pipeline(root, generator=generator)
            result = pipeline.run("generate")
            self.assertEqual("4+19", generator.calls[0])
            self.assertEqual(22, len(generator.calls))
            self.assertEqual(22, len(result["documents"]))
            self.assertTrue(result["audit"]["candidateContentPassed"])
            self.assertEqual(37, result["audit"]["coverage"]["totalMainQuests"])
            self.assertEqual(37, result["audit"]["coverage"]["totalEvidenceItems"])
            self.assertEqual(
                {"known": 0, "inferred": 0, "unknown": 0},
                result["audit"]["characterAttributions"],
            )
            self.assertEqual({}, result["audit"]["adaptations"])
            self.assertEqual(22, len(result["audit"]["storylines"]))
            self.assertEqual(
                {
                    "storylineId": "4+19",
                    "questCoverage": "16 / 16",
                    "evidenceCoverage": "16 / 16",
                    "errors": 0,
                },
                result["audit"]["storylines"][0],
            )

    def test_cache_reuses_all_storylines_and_invalidates_only_changed_storyline(self):
        corpus = synthetic_corpus()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = RecordingGenerator()
            self.make_pipeline(root, corpus=corpus, generator=first).run("generate")
            self.assertEqual(22, len(first.calls))

            second = RecordingGenerator()
            self.make_pipeline(root, corpus=corpus, generator=second).run("generate")
            self.assertEqual([], second.calls)

            changed = copy.deepcopy(corpus)
            changed["quests"][0]["evidence"][0]["normalizedChinese"] += "（变更）"
            third = RecordingGenerator()
            self.make_pipeline(root, corpus=changed, generator=third).run("generate")
            self.assertEqual(["4+19"], third.calls)

    def test_repair_failure_leaves_last_known_good_public_assets_unchanged(self):
        corpus = synthetic_corpus()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            public = root / "public"
            public.mkdir()
            (public / "sentinel.txt").write_text("known-good", encoding="utf-8")
            generator = RecordingGenerator(
                fail_on=corpus["storylines"][1]["storylineId"]
            )
            pipeline = self.make_pipeline(root, corpus=corpus, generator=generator)
            with self.assertRaises(RuntimeError):
                pipeline.run("generate")
            self.assertEqual(
                "known-good",
                (public / "sentinel.txt").read_text(encoding="utf-8"),
            )

    def test_run_check_wraps_subprocess_failure_with_stage_and_cause(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pipeline = self.make_pipeline(root)
            pipeline.verification_commands["pythonTests"] = [
                sys.executable,
                "-c",
                "raise SystemExit(19)",
            ]
            try:
                pipeline._run_check("pythonTests")
            except Exception as error:
                self.assertIsInstance(error, RuntimeError)
                self.assertEqual(
                    "verification check failed: pythonTests",
                    str(error),
                )
                self.assertIsInstance(
                    error.__cause__,
                    subprocess.CalledProcessError,
                )
            else:
                self.fail("failing verification command did not raise")

    def test_run_check_wraps_process_launch_failure_with_stage_and_cause(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pipeline = self.make_pipeline(root)
            pipeline.verification_commands["typecheck"] = [
                str(root / "missing-verifier"),
            ]
            try:
                pipeline._run_check("typecheck")
            except Exception as error:
                self.assertIsInstance(error, RuntimeError)
                self.assertEqual(
                    "verification check failed: typecheck",
                    str(error),
                )
                self.assertIsInstance(error.__cause__, OSError)
            else:
                self.fail("missing verification executable did not raise")

    def test_mounted_candidate_preserves_shared_trees_when_public_backup_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pipeline = self.make_pipeline(root)
            staging = root / "candidate"
            staging.mkdir()
            run_root = root / "run"
            run_root.mkdir()
            (staging / "candidate.txt").write_text(
                "candidate",
                encoding="utf-8",
            )
            for target, value in (
                (pipeline.public_root, "known-public"),
                (pipeline.dist_root, "known-dist"),
            ):
                target.mkdir(parents=True)
                (target / "sentinel.txt").write_text(value, encoding="utf-8")

            def snapshot(path):
                return {
                    item.relative_to(path).as_posix(): item.read_bytes()
                    for item in path.rglob("*")
                    if item.is_file()
                }

            public_before = snapshot(pipeline.public_root)
            dist_before = snapshot(pipeline.dist_root)
            original_replace = pipeline_module.os.replace

            def fail_public_backup(source, target):
                if Path(source) == pipeline.public_root:
                    raise OSError("public backup failed")
                return original_replace(source, target)

            with mock.patch.object(
                pipeline_module.os,
                "replace",
                side_effect=fail_public_backup,
            ):
                with self.assertRaisesRegex(OSError, "public backup failed"):
                    with pipeline._mounted_candidate(staging, run_root):
                        self.fail("candidate mount unexpectedly succeeded")

            self.assertEqual(public_before, snapshot(pipeline.public_root))
            self.assertEqual(dist_before, snapshot(pipeline.dist_root))

    def test_mounted_candidate_preserves_shared_trees_when_dist_backup_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pipeline = self.make_pipeline(root)
            staging = root / "candidate"
            staging.mkdir()
            run_root = root / "run"
            run_root.mkdir()
            (staging / "candidate.txt").write_text(
                "candidate",
                encoding="utf-8",
            )
            for target, value in (
                (pipeline.public_root, "known-public"),
                (pipeline.dist_root, "known-dist"),
            ):
                target.mkdir(parents=True)
                (target / "sentinel.txt").write_text(value, encoding="utf-8")

            def snapshot(path):
                return {
                    item.relative_to(path).as_posix(): item.read_bytes()
                    for item in path.rglob("*")
                    if item.is_file()
                }

            public_before = snapshot(pipeline.public_root)
            dist_before = snapshot(pipeline.dist_root)
            original_replace = pipeline_module.os.replace

            def fail_dist_backup(source, target):
                if Path(source) == pipeline.dist_root:
                    raise OSError("dist backup failed")
                return original_replace(source, target)

            with mock.patch.object(
                pipeline_module.os,
                "replace",
                side_effect=fail_dist_backup,
            ):
                with self.assertRaisesRegex(OSError, "dist backup failed"):
                    with pipeline._mounted_candidate(staging, run_root):
                        self.fail("candidate mount unexpectedly succeeded")

            self.assertEqual(public_before, snapshot(pipeline.public_root))
            self.assertEqual(dist_before, snapshot(pipeline.dist_root))

    def test_mounted_candidate_rolls_back_partial_candidate_copy_setup(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pipeline = self.make_pipeline(root)
            staging = root / "candidate"
            staging.mkdir()
            run_root = root / "run"
            run_root.mkdir()
            (staging / "candidate.txt").write_text(
                "candidate",
                encoding="utf-8",
            )
            for target, value in (
                (pipeline.public_root, "known-public"),
                (pipeline.dist_root, "known-dist"),
            ):
                target.mkdir(parents=True)
                (target / "sentinel.txt").write_text(value, encoding="utf-8")

            def snapshot(path):
                return {
                    item.relative_to(path).as_posix(): item.read_bytes()
                    for item in path.rglob("*")
                    if item.is_file()
                }

            public_before = snapshot(pipeline.public_root)
            dist_before = snapshot(pipeline.dist_root)

            def fail_partial_copy(_source, target):
                target = Path(target)
                target.mkdir(parents=True)
                (target / "partial.txt").write_text(
                    "partial",
                    encoding="utf-8",
                )
                raise OSError("candidate copy failed")

            with mock.patch.object(
                pipeline_module.shutil,
                "copytree",
                side_effect=fail_partial_copy,
            ):
                with self.assertRaisesRegex(OSError, "candidate copy failed"):
                    with pipeline._mounted_candidate(staging, run_root):
                        self.fail("candidate mount unexpectedly succeeded")

            self.assertEqual(public_before, snapshot(pipeline.public_root))
            self.assertEqual(dist_before, snapshot(pipeline.dist_root))

    def test_auto_fails_fast_when_repository_release_lock_is_contended(self):
        repository_lock = getattr(export_module, "repository_release_lock", None)
        lock_path_for = getattr(
            export_module,
            "publication_release_lock_path",
            None,
        )
        self.assertIsNotNone(repository_lock)
        self.assertIsNotNone(lock_path_for)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            public = root / "public"
            dist = root / "dist"
            public.mkdir()
            dist.mkdir()
            (public / "sentinel.txt").write_text(
                "known-public",
                encoding="utf-8",
            )
            (dist / "sentinel.txt").write_text(
                "known-dist",
                encoding="utf-8",
            )
            pipeline = self.make_pipeline(root)
            pipeline.work_root.mkdir(parents=True, exist_ok=True)
            lock_path = lock_path_for(
                pipeline.public_root,
                pipeline.dist_root,
            )

            with repository_lock(lock_path):
                with self.assertRaisesRegex(
                    RuntimeError,
                    "^story release lock is already held$",
                ):
                    pipeline.run("auto")

            self.assertEqual(
                "known-public",
                (public / "sentinel.txt").read_text(encoding="utf-8"),
            )
            self.assertEqual(
                "known-dist",
                (dist / "sentinel.txt").read_text(encoding="utf-8"),
            )
            self.assertEqual(
                [],
                list(pipeline.work_root.glob("story-run-*")),
            )

    def test_validate_contends_on_the_same_work_root_release_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pipeline = self.make_pipeline(root)
            pipeline.work_root.mkdir(parents=True, exist_ok=True)
            lock_path_for = getattr(
                export_module,
                "publication_release_lock_path",
                None,
            )
            self.assertIsNotNone(lock_path_for)
            lock_path = lock_path_for(
                pipeline.public_root,
                pipeline.dist_root,
            )

            with export_module.repository_release_lock(lock_path):
                with self.assertRaisesRegex(
                    RuntimeError,
                    "^story release lock is already held$",
                ):
                    pipeline.run("validate")

    def test_different_work_roots_contend_for_shared_publication_targets(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            public = root / "shared" / "public"
            dist = root / "shared" / "dist"
            first = self.make_pipeline(root / "first")
            second = self.make_pipeline(root / "second")
            for pipeline in (first, second):
                pipeline.public_root = public
                pipeline.dist_root = dist
                pipeline.verification_commands = verification_commands(
                    pipeline.repo_root,
                    public,
                    dist,
                )

            self.assertNotEqual(first.work_root, second.work_root)
            captured_locks = []

            @contextmanager
            def capture_lock(path):
                captured_locks.append(Path(path))
                yield

            with mock.patch.object(
                pipeline_module,
                "repository_release_lock",
                capture_lock,
            ):
                first.run("validate")

            self.assertEqual(1, len(captured_locks))
            first_lock = captured_locks[0]
            with export_module.repository_release_lock(first_lock):
                with self.assertRaisesRegex(
                    RuntimeError,
                    "^story release lock is already held$",
                ):
                    second.run("auto")

            self.assertEqual(
                [],
                list(second.work_root.glob("story-run-*")),
            )

    def test_auto_cleans_run_root_when_generation_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pipeline = self.make_pipeline(
                root,
                generator=RecordingGenerator(fail_on="4+19"),
            )

            with self.assertRaisesRegex(RuntimeError, "repair exhausted"):
                pipeline.run("auto")

            self.assertEqual([], list(pipeline.work_root.glob("story-run-*")))
            self.assertEqual(
                [],
                list(pipeline.work_root.rglob("release-attestation.json")),
            )

    def test_auto_cleans_run_root_when_initial_export_or_freeze_fails(self):
        for fail_call in (1, 2):
            with self.subTest(fail_call=fail_call):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    pipeline = self.make_pipeline(root)
                    real_export = pipeline_module.export_candidate
                    calls = 0

                    def fail_selected_export(*args, **kwargs):
                        nonlocal calls
                        calls += 1
                        if calls == fail_call:
                            raise RuntimeError(
                                f"export failure {fail_call}"
                            )
                        return real_export(*args, **kwargs)

                    with mock.patch.object(
                        pipeline_module,
                        "export_candidate",
                        side_effect=fail_selected_export,
                    ):
                        with self.assertRaisesRegex(
                            RuntimeError,
                            f"^export failure {fail_call}$",
                        ):
                            pipeline.run("auto")

                    self.assertEqual(
                        [],
                        list(pipeline.work_root.glob("story-run-*")),
                    )
                    self.assertEqual(
                        [],
                        list(
                            pipeline.work_root.rglob(
                                "release-attestation.json"
                            )
                        ),
                    )

    def test_auto_cleans_run_root_when_initial_candidate_secret_scan_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pipeline = self.make_pipeline(root)

            with mock.patch.object(
                pipeline_module,
                "scan_for_secrets",
                side_effect=SecretLeakError("initial candidate leak"),
            ):
                with self.assertRaisesRegex(
                    SecretLeakError,
                    "^initial candidate leak$",
                ):
                    pipeline.run("auto")

            self.assertEqual([], list(pipeline.work_root.glob("story-run-*")))
            self.assertEqual(
                [],
                list(pipeline.work_root.rglob("release-attestation.json")),
            )

    def test_auto_cleanup_failure_warns_without_failing_successful_promotion(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pipeline = self.make_pipeline(root)
            original_rmtree = pipeline_module.shutil.rmtree

            def fail_run_root_cleanup(path, *args, **kwargs):
                path = Path(path)
                if (
                    path.parent == pipeline.work_root
                    and path.name.startswith("story-run-")
                ):
                    raise OSError("sensitive cleanup detail")
                return original_rmtree(path, *args, **kwargs)

            with mock.patch.object(
                pipeline_module.shutil,
                "rmtree",
                side_effect=fail_run_root_cleanup,
            ):
                with self.assertWarnsRegex(
                    RuntimeWarning,
                    "^story auto run cleanup failed$",
                ):
                    result = pipeline.run("auto")

            self.assertTrue(result["promoted"])
            retained = list(pipeline.work_root.glob("story-run-*"))
            self.assertEqual(1, len(retained))
            self.assertEqual(
                [],
                list(retained[0].rglob("release-attestation.json")),
            )
            self.assertTrue(
                (pipeline.public_root / "release-attestation.json").is_file()
            )

    def test_auto_executes_real_subprocess_checks_digests_trees_and_promotes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pipeline = self.make_pipeline(root)
            result = pipeline.run("auto")
            self.assertTrue(result["promoted"])
            self.assertEqual(
                [
                    "PYTHON",
                    "FRONTEND",
                    "TYPECHECK",
                    "BUILD",
                    "E2E",
                ],
                (root / "verification.log").read_text(encoding="utf-8").splitlines(),
            )
            public = root / "public"
            dist = root / "dist"
            audit = json.loads(
                (public / "audit-report.json").read_text(encoding="utf-8")
            )
            attestation = json.loads(
                (public / "release-attestation.json").read_text(encoding="utf-8")
            )
            manifest = json.loads(
                (public / "manifest.json").read_text(encoding="utf-8")
            )
            manifest_bytes = (public / "manifest.json").read_bytes()
            attestation_bytes = (
                public / "release-attestation.json"
            ).read_bytes()
            self.assertEqual(
                candidate_tree_digest(public),
                audit["candidateArtifactDigest"],
            )
            self.assertEqual(
                candidate_tree_digest(public),
                attestation["candidateArtifactDigest"],
            )
            self.assertEqual(
                file_digest(public / "audit-report.json"),
                attestation["auditReportDigest"],
            )
            self.assertEqual(
                production_tree_digest(dist),
                attestation["productionBuildDigest"],
            )
            self.assertEqual(
                attestation["auditReportDigest"],
                manifest["artifacts"]["auditReportDigest"],
            )
            self.assertEqual(
                attestation["productionBuildDigest"],
                manifest["artifacts"]["productionBuildDigest"],
            )
            self.assertEqual(
                manifest_bytes,
                (dist / "story-data" / "manifest.json").read_bytes(),
            )
            self.assertEqual(
                attestation_bytes,
                (
                    dist / "story-data" / "release-attestation.json"
                ).read_bytes(),
            )
            self.assertEqual(
                [],
                list((root / "work").rglob("release-attestation.json")),
            )
            self.assertFalse(
                any(
                    path.name
                    in {
                        "release-candidate",
                        "release-dist",
                        "candidate-dist",
                    }
                    for path in (root / "work").rglob("*")
                    if path.is_dir()
                )
            )

    def test_auto_binds_audit_digest_in_canonical_manifest_before_build(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            public = root / "public"
            dist = root / "dist"
            pipeline = self.make_pipeline(root)
            build_script = (
                "from pathlib import Path;import hashlib,json,shutil;"
                f"src=Path(r'{public}');dst=Path(r'{dist}');"
                "manifest_path=src/'manifest.json';"
                "raw=manifest_path.read_bytes();"
                "manifest=json.loads(raw.decode('utf-8'));"
                "canonical=json.dumps(manifest,ensure_ascii=False,"
                "sort_keys=True,separators=(',',':')).encode('utf-8');"
                "assert raw==canonical,'manifest bytes are not canonical';"
                "artifacts=manifest['artifacts'];"
                "audit_digest=hashlib.sha256("
                "(src/'audit-report.json').read_bytes()).hexdigest();"
                "assert artifacts['auditReportDigest']==audit_digest,"
                "'manifest audit digest is not bound before build';"
                "assert artifacts['productionBuildDigest']=='',"
                "'candidate manifest has a production digest';"
                "shutil.rmtree(dst,ignore_errors=True);"
                "dst.mkdir(parents=True,exist_ok=True);"
                "shutil.copytree(src,dst/'story-data');"
                "(dst/'index.html').write_text('<html></html>',encoding='utf-8')"
            )
            pipeline.verification_commands["productionBuild"] = [
                sys.executable,
                "-c",
                build_script,
            ]

            result = pipeline.run("auto")

            self.assertTrue(result["promoted"])

    def test_auto_secret_scans_candidate_public_and_dist_before_promotion(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pipeline = self.make_pipeline(root, sensitive=("registered-secret",))
            commands = verification_commands(
                root, root / "public", root / "dist"
            )
            commands["productionBuild"] = [
                sys.executable,
                "-c",
                (
                    "from pathlib import Path;"
                    f"d=Path(r'{root / 'dist'}');d.mkdir(parents=True,exist_ok=True);"
                    "(d/'leak.txt').write_text('registered-secret',encoding='utf-8')"
                ),
            ]
            pipeline.verification_commands = commands
            with self.assertRaises(SecretLeakError):
                pipeline.run("auto")
            self.assertFalse((root / "public" / "manifest.json").exists())

    def test_auto_scans_cache_metadata_before_constructing_attestation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            public = root / "public"
            public.mkdir(parents=True)
            (public / "sentinel.txt").write_text("known-good", encoding="utf-8")
            pipeline = self.make_pipeline(
                root, sensitive=("registered-secret",)
            )
            pipeline.cache.root.mkdir(parents=True)
            (pipeline.cache.root / "retained-metadata.json").write_text(
                "registered-secret",
                encoding="utf-8",
            )

            with self.assertRaises(SecretLeakError):
                pipeline.run("auto")

            self.assertEqual(
                "known-good",
                (public / "sentinel.txt").read_text(encoding="utf-8"),
            )
            self.assertEqual(
                [],
                list(root.rglob("release-attestation.json")),
            )

    def test_auto_scans_retained_work_logs_before_constructing_attestation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            public = root / "public"
            public.mkdir(parents=True)
            (public / "sentinel.txt").write_text("known-good", encoding="utf-8")
            pipeline = self.make_pipeline(
                root, sensitive=("registered-secret",)
            )
            pipeline.work_root.mkdir(parents=True)
            (pipeline.work_root / "retained.log").write_text(
                "registered-secret",
                encoding="utf-8",
            )

            with self.assertRaises(SecretLeakError):
                pipeline.run("auto")

            self.assertEqual(
                "known-good",
                (public / "sentinel.txt").read_text(encoding="utf-8"),
            )
            self.assertEqual(
                [],
                list(root.rglob("release-attestation.json")),
            )

    def test_auto_gate_failures_leave_every_tree_unattested_and_unpromoted(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shared_cache = DigestCache(root / "shared-cache")
            self.make_pipeline(root / "prime", cache=shared_cache).run("generate")
            failure_command = [
                sys.executable,
                "-c",
                "raise SystemExit(23)",
            ]
            cases = (
                "pythonTests",
                "frontendTests",
                "typecheck",
                "productionBuild",
                "endToEndTests",
                "secretScan",
            )

            for name in cases:
                with self.subTest(check=name):
                    case_root = root / name
                    public = case_root / "public"
                    public.mkdir(parents=True)
                    (public / "sentinel.txt").write_text(
                        "known-good",
                        encoding="utf-8",
                    )
                    sensitive = (
                        ("registered-secret",) if name == "secretScan" else ()
                    )
                    pipeline = self.make_pipeline(
                        case_root,
                        cache=shared_cache,
                        sensitive=sensitive,
                    )
                    commands = verification_commands(
                        case_root,
                        public,
                        case_root / "dist",
                    )
                    expected_error = RuntimeError
                    if name == "secretScan":
                        leak = case_root / "work" / "retained.log"
                        commands["endToEndTests"] = [
                            sys.executable,
                            "-c",
                            (
                                "from pathlib import Path;"
                                f"Path(r'{leak}').write_text("
                                "'registered-secret',encoding='utf-8')"
                            ),
                        ]
                        expected_error = SecretLeakError
                    else:
                        commands[name] = failure_command
                    pipeline.verification_commands = commands

                    with self.assertRaises(expected_error):
                        pipeline.run("auto")

                    self.assertEqual(
                        "known-good",
                        (public / "sentinel.txt").read_text(encoding="utf-8"),
                    )
                    for tree_name in ("work", "public", "dist"):
                        tree = case_root / tree_name
                        attestations = (
                            list(tree.rglob("release-attestation.json"))
                            if tree.exists()
                            else []
                        )
                        self.assertEqual([], attestations, tree_name)

    def test_auto_release_stage_failures_leave_shared_trees_unchanged_and_clean(self):
        stages = (
            "releaseCandidateManifestPersisted",
            "releaseDistManifestPersisted",
            "releaseCandidateAttestationPersisted",
            "releaseDistAttestationPersisted",
            "releaseDigestsValidated",
            "releaseSecretsScanned",
            "releaseBytesValidated",
            "promotedBytesValidated",
        )

        def snapshot(root):
            return {
                path.relative_to(root).as_posix(): path.read_bytes()
                for path in root.rglob("*")
                if path.is_file()
            }

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shared_cache = DigestCache(root / "shared-cache")
            self.make_pipeline(root / "prime", cache=shared_cache).run("generate")
            for stage in stages:
                with self.subTest(stage=stage):
                    case_root = root / stage
                    public = case_root / "public"
                    dist = case_root / "dist"
                    public.mkdir(parents=True)
                    dist.mkdir(parents=True)
                    (public / "sentinel.txt").write_text(
                        "known-public",
                        encoding="utf-8",
                    )
                    (dist / "sentinel.txt").write_text(
                        "known-dist",
                        encoding="utf-8",
                    )
                    public_before = snapshot(public)
                    dist_before = snapshot(dist)
                    pipeline = self.make_pipeline(
                        case_root,
                        cache=shared_cache,
                    )

                    def fail_stage(current, _context, expected=stage):
                        if current == expected:
                            raise RuntimeError(f"injected failure: {current}")

                    pipeline.release_stage_hook = fail_stage
                    with self.assertRaisesRegex(
                        RuntimeError,
                        f"^injected failure: {stage}$",
                    ):
                        pipeline.run("auto")

                    self.assertEqual(public_before, snapshot(public))
                    self.assertEqual(dist_before, snapshot(dist))
                    self.assertEqual(
                        [],
                        list(case_root.rglob("release-attestation.json")),
                    )
                    work_root = case_root / "work"
                    temporary_release_trees = [
                        path
                        for path in work_root.rglob("*")
                        if path.is_dir()
                        and path.name
                        in {
                            "release-candidate",
                            "release-dist",
                            "candidate-dist",
                        }
                    ]
                    self.assertEqual([], temporary_release_trees)

    def test_auto_rejects_semantic_equivalent_release_manifest_byte_mutation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            public = root / "public"
            dist = root / "dist"
            public.mkdir()
            dist.mkdir()
            (public / "sentinel.txt").write_text(
                "known-public",
                encoding="utf-8",
            )
            (dist / "sentinel.txt").write_text(
                "known-dist",
                encoding="utf-8",
            )
            pipeline = self.make_pipeline(root)

            def mutate_manifest(stage, context):
                if stage != "releaseDistAttestationPersisted":
                    return
                path = context["release_dist"] / "story-data" / "manifest.json"
                value = json.loads(path.read_text(encoding="utf-8"))
                path.write_text(
                    json.dumps(value, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )

            pipeline.release_stage_hook = mutate_manifest
            with self.assertRaisesRegex(
                RuntimeError,
                "^release dist manifest bytes changed$",
            ):
                pipeline.run("auto")

            self.assertEqual(
                "known-public",
                (public / "sentinel.txt").read_text(encoding="utf-8"),
            )
            self.assertEqual(
                "known-dist",
                (dist / "sentinel.txt").read_text(encoding="utf-8"),
            )
            self.assertEqual([], list(root.rglob("release-attestation.json")))

    def test_validate_mode_enforces_manifest_search_download_evidence_audit_and_attestation_parity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pipeline = self.make_pipeline(root)
            pipeline.run("auto")
            valid = pipeline.run("validate")
            self.assertTrue(valid["candidateContentPassed"])
            self.assertEqual(22, valid["totalStorylines"])

            checks = [
                root / "public" / "search-index.json",
                root / "public" / "evidence" / "Q1001.json",
                root / "public" / "downloads" / "4-19.json",
                root / "public" / "audit-report.json",
                root / "public" / "release-attestation.json",
            ]
            for path in checks:
                original = path.read_bytes()
                path.write_text("{}", encoding="utf-8")
                with self.subTest(path=path.name):
                    self.assertFalse(
                        pipeline.run("validate")["candidateContentPassed"]
                    )
                path.write_bytes(original)

    def test_pilot_is_non_publishable_and_does_not_run_release_checks(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pipeline = self.make_pipeline(root)
            pilot = pipeline.run("pilot")
            self.assertEqual(["4+19"], list(pilot["documents"]))
            self.assertFalse(pilot["promoted"])
            self.assertFalse(pilot["audit"]["candidateContentPassed"])
            self.assertFalse((root / "verification.log").exists())


class WorkflowTests(unittest.TestCase):
    def test_pages_final_attestation_binds_exact_manifest_bytes(self):
        repo_root = Path(__file__).resolve().parents[3]
        workflow = (
            repo_root / ".github" / "workflows" / "story-explorer-pages.yml"
        ).read_text(encoding="utf-8")

        self.assertIn(
            "serialized_manifest = canonical_json_bytes(staged_manifest)",
            workflow,
        )
        self.assertIn(
            "staged_manifest_path.write_bytes(serialized_manifest)",
            workflow,
        )
        self.assertIn(
            "if staged_manifest_path.read_bytes() != serialized_manifest:",
            workflow,
        )
        self.assertIn(
            "if manifest_path.read_bytes() != serialized_manifest:",
            workflow,
        )
        self.assertIn(
            "if staged_attestation_path.read_bytes() != serialized_attestation:",
            workflow,
        )
        self.assertIn(
            "if attestation_path.read_bytes() != serialized_attestation:",
            workflow,
        )

    def test_pages_candidate_e2e_allowlists_only_real_and_generated_specs(self):
        repo_root = Path(__file__).resolve().parents[3]
        workflow = (
            repo_root / ".github" / "workflows" / "story-explorer-pages.yml"
        ).read_text(encoding="utf-8")
        generated_config = workflow.split(
            "cat > \"$config\" <<'JS'\n",
            maxsplit=1,
        )[1].split("\n          JS", maxsplit=1)[0]

        self.assertIn("testMatch: [", generated_config)
        test_match = generated_config.split(
            "testMatch: [",
            maxsplit=1,
        )[1].split("],", maxsplit=1)[0]
        patterns = [
            line.strip().rstrip(",")
            for line in test_match.splitlines()
            if line.strip()
        ]
        self.assertEqual(
            [
                '"**/real-artifacts.spec.ts"',
                '"**/ci-candidate.spec.ts"',
            ],
            patterns,
        )
        self.assertNotIn("story-explorer.spec.ts", generated_config)
        self.assertNotIn("--grep", workflow)
        self.assertIn(
            'test("CI browser candidate remains non-publishable"',
            workflow,
        )
        self.assertIn(
            "expect(attestation.status()).toBe(404)",
            workflow,
        )

    def test_pages_gates_use_an_isolated_candidate_as_build_authority(self):
        repo_root = Path(__file__).resolve().parents[3]
        workflow = (
            repo_root / ".github" / "workflows" / "story-explorer-pages.yml"
        ).read_text(encoding="utf-8")

        self.assertIn(
            "CANDIDATE_DIR: ${{ runner.temp }}/story-explorer-candidate",
            workflow,
        )
        self.assertIn(
            'source_root = Path("apps/story-explorer/public/story-data")',
            workflow,
        )
        self.assertIn(
            'candidate_root = Path(os.environ["CANDIDATE_DIR"])',
            workflow,
        )
        self.assertIn(
            "shutil.copytree(source_root, candidate_root)",
            workflow,
        )
        self.assertIn(
            'cp -a "$CANDIDATE_DIR"/. '
            "apps/story-explorer/public/story-data/",
            workflow,
        )
        self.assertNotIn(
            '          root = Path("apps/story-explorer/public/story-data")\n',
            workflow,
        )
        self.assertLess(
            workflow.index("- name: Stage isolated non-publishable candidate"),
            workflow.index("- name: Validate the complete schema-v2 corpus"),
        )
        self.assertLess(
            workflow.index("- name: Validate the complete schema-v2 corpus"),
            workflow.index("- name: Build the production site once"),
        )


if __name__ == "__main__":
    unittest.main()
