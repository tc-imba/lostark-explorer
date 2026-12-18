import copy
import json
import math
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tools.story_generation.pipeline as pipeline_module
import tools.story_generation.tests.test_pipeline as test_pipeline_module
from tools.story_generation.cache import DigestCache
from tools.story_generation.chronology import KNOWN_DESTINATION_CHAPTER_IDS
from tools.story_generation.chronology_audit import audit_chronology
from tools.story_generation.corpus import storyline_sort_key
from tools.story_generation.export import (
    export_full_candidate,
    export_main_candidate,
)
from tools.story_generation.pipeline import FullStoryPipeline, StoryPipeline
from tools.story_generation.tests.test_pipeline import (
    RecordingGenerator,
    synthetic_main_corpus,
)


def _shot(evidence_id, *, character=None):
    characters = [] if character is None else [character]
    return {
        "shotId": f"shot-{evidence_id.replace(':', '-')}",
        "sequence": 1,
        "characterAssessment": "identified" if characters else "unknown",
        "characters": characters,
        "blocks": [
            {
                "blockId": f"block-{evidence_id.replace(':', '-')}",
                "type": "action",
                "textZh": "场景动作。",
                "provenance": {
                    "mode": "verbatim",
                    "evidenceIds": [evidence_id],
                },
            }
        ],
        "provenance": {
            "questEvidenceIds": [evidence_id],
            "cutsceneEvidenceIds": [],
        },
    }


def _scene(
    chapter_id,
    sequence,
    evidence_id,
    *,
    heading="外景 · 已知地点 · 日",
    transition=None,
    character=None,
):
    scene = {
        "sceneId": f"scene-{chapter_id.replace('+', '-')}-{sequence:03d}",
        "sequence": sequence,
        "headingZh": heading,
        "questIds": [sequence],
        "cutsceneIds": [],
        "shots": [_shot(evidence_id, character=character)],
    }
    if transition is not None:
        scene["transition"] = transition
    return scene


def _event(chapter_id, evidence_id, *, sequence=1, zone_id=101):
    return {
        "eventId": f"event:{chapter_id}:{evidence_id}",
        "sequence": sequence,
        "chapterId": chapter_id,
        "kind": "main",
        "wrapperQuestId": int(chapter_id.split("+")[0]) + 1,
        "questId": int(chapter_id.split("+")[0]) + 1,
        "zoneId": zone_id,
        "temporalRole": "present",
        "chronologyConfidence": "confirmed",
        "chronologyReasons": ["main-storyline-order"],
        "evidenceIds": [evidence_id],
        "visibleInScreenplay": True,
    }


def chronology_fixture():
    chapter_ids = sorted(
        KNOWN_DESTINATION_CHAPTER_IDS,
        key=storyline_sort_key,
    )
    documents = {}
    event_ledgers = {}
    for chapter_id in chapter_ids:
        evidence_id = f"Q{chapter_id.replace('+', '')}:summary:0001"
        documents[chapter_id] = {
            "schemaVersion": 2,
            "storyline": {
                "storylineId": chapter_id,
                "chapterType": (
                    "prologue" if chapter_id == "0" else "main"
                ),
                "groupIds": [],
                "slug": chapter_id.replace("+", "-"),
                "displayTitle": f"章节 {chapter_id}",
            },
            "titleZh": f"章节 {chapter_id}",
            "synopsisZh": "合成时间线审计章节。",
            "synopsisProvenance": [
                {
                    "textZh": "合成时间线审计章节。",
                    "evidenceIds": [evidence_id],
                }
            ],
            "questIds": [int(chapter_id.split("+")[0]) + 1],
            "supportingQuestIds": [],
            "cutsceneIds": [],
            "scenes": [_scene(chapter_id, 1, evidence_id)],
            "dispositions": [],
        }
        event_ledgers[chapter_id] = {
            "events": [_event(chapter_id, evidence_id)],
            "dispositions": {},
        }

    relocated_id = "Q201001:summary:0001"
    documents["0"]["scenes"][0] = _scene("0", 1, relocated_id)
    documents["0"]["synopsisProvenance"][0]["evidenceIds"] = [relocated_id]
    event_ledgers["0"]["events"] = [
        {
            **_event("0", relocated_id),
            "questId": 201001,
            "wrapperQuestId": 101901,
        },
    ]
    documents["1"]["dispositions"].append(
        {
            "evidenceId": relocated_id,
            "destination": "reference-only",
            "shotIds": [],
            "reasonZh": "该证据属于序幕。",
            "chronologyStatus": "redirected-to-chapter-0",
        }
    )
    event_ledgers["1"]["dispositions"][relocated_id] = {
        "destination": "reference-only",
        "reasonZh": "该证据属于序幕。",
        "chronologyStatus": "redirected-to-chapter-0",
    }

    chapter_one_first = "Q1:summary:0001"
    chapter_one_second = "Q1:summary:0002"
    documents["1"]["scenes"] = [
        _scene("1", 1, chapter_one_first),
        _scene(
            "1",
            2,
            chapter_one_second,
            transition={
                "status": "continuous",
                "textZh": "行动直接延续。",
                "reasons": ["quest-stage-order"],
                "evidenceIds": [
                    chapter_one_first,
                    chapter_one_second,
                ],
            },
        ),
    ]

    chapter_two_first = "Q2:summary:0001"
    chapter_two_second = "Q2:summary:0002"
    documents["2"]["scenes"] = [
        _scene("2", 1, chapter_two_first),
        _scene(
            "2",
            2,
            chapter_two_second,
            transition={
                "status": "inferred",
                "textZh": "任务分组暗示后续顺序。",
                "reasons": ["shared-wrapper", "shared-zone"],
                "evidenceIds": [
                    chapter_two_first,
                    chapter_two_second,
                ],
            },
        ),
    ]

    documents["3"]["scenes"][0]["headingZh"] = "外景 · 地点未详 · 日"
    conflict_id = "Q4:summary:conflict"
    documents["4"]["dispositions"].append(
        {
            "evidenceId": conflict_id,
            "destination": "reference-only",
            "shotIds": [],
            "reasonZh": "来源时序与更强证据冲突。",
            "chronologyStatus": "source-chronology-conflict",
        }
    )
    event_ledgers["4"]["dispositions"][conflict_id] = {
        "destination": "reference-only",
        "reasonZh": "来源时序与更强证据冲突。",
        "chronologyStatus": "source-chronology-conflict",
    }

    inferred_character = {
        "characterId": "CHR00010091",
        "displayName": "艾伦",
        "status": "inferred",
        "confidence": 0.82,
        "evidenceIds": ["Q5:summary:0001", "Q5:dialogue:0001"],
        "rationaleZh": "任务与对白信号一致。",
    }
    documents["5"]["scenes"][0]["shots"][0]["characterAssessment"] = (
        "identified"
    )
    documents["5"]["scenes"][0]["shots"][0]["characters"] = [
        inferred_character
    ]
    return documents, event_ledgers


class ChronologyAuditTests(unittest.TestCase):
    def test_reports_full_chronology_review_with_stable_review_records(self):
        documents, event_ledgers = chronology_fixture()

        report = audit_chronology(documents, event_ledgers)

        self.assertEqual("23 / 23", report["coverage"]["chapters"])
        self.assertEqual(0, report["totals"]["weakContinuityTransitions"])
        self.assertEqual(0, report["totals"]["unexplainedTransitions"])
        self.assertIn(
            "Q201001:summary:0001",
            report["relocatedEvidenceIds"],
        )
        relocation = next(
            item
            for item in report["relocatedEvidence"]
            if item["evidenceId"] == "Q201001:summary:0001"
        )
        self.assertEqual(
            ["event:0:Q201001:summary:0001"],
            relocation["destinationEventIds"],
        )
        self.assertEqual(2, len(report["transitions"]))
        self.assertEqual(
            {
                "fromSceneId": "scene-1-001",
                "toSceneId": "scene-1-002",
                "status": "continuous",
                "reasons": ["quest-stage-order"],
                "evidenceIds": [
                    "Q1:summary:0001",
                    "Q1:summary:0002",
                ],
            },
            {
                key: report["transitions"][0][key]
                for key in (
                    "fromSceneId",
                    "toSceneId",
                    "status",
                    "reasons",
                    "evidenceIds",
                )
            },
        )
        self.assertEqual(1, report["totals"]["weakOnlyTransitionAttempts"])
        self.assertEqual(1, report["totals"]["sourceChronologyConflicts"])
        self.assertEqual(1, report["totals"]["unresolvedLocations"])
        self.assertEqual(
            1,
            report["inferredCharacters"]["attributionCount"],
        )
        self.assertEqual(
            1,
            report["inferredCharacters"]["uniqueCharacterCount"],
        )
        self.assertEqual(
            [
                "source-chronology-conflict",
                "unresolved-location",
                "weak-only-transition",
            ],
            sorted(
                {
                    item["reasonCode"]
                    for item in report["reviewRequired"]
                }
            ),
        )
        for record in report["reviewRequired"]:
            self.assertRegex(
                record["id"],
                r"^review:[a-z0-9-]+:[0-9a-f]{64}$",
            )
            self.assertTrue(record["chapterId"])
            self.assertTrue(record["reasonCode"])
            self.assertTrue(record["messageZh"])
            self.assertIn("evidenceIds", record)

        repeated = audit_chronology(
            dict(reversed(list(copy.deepcopy(documents).items()))),
            {
                chapter_id: {
                    **ledger,
                    "events": list(
                        reversed(ledger.get("events") or [])
                    ),
                }
                for chapter_id, ledger in reversed(
                    list(copy.deepcopy(event_ledgers).items())
                )
            },
        )
        self.assertEqual(
            json.dumps(report, ensure_ascii=False, sort_keys=True),
            json.dumps(repeated, ensure_ascii=False, sort_keys=True),
        )

    def test_flags_transition_evidence_outside_adjacent_scene_union(self):
        documents, event_ledgers = chronology_fixture()
        documents["1"]["scenes"][1]["transition"]["evidenceIds"].append(
            "Q9:summary:0001"
        )

        report = audit_chronology(documents, event_ledgers)

        evidence_reviews = [
            item
            for item in report["reviewRequired"]
            if item["reasonCode"]
            == "transition-evidence-outside-adjacent-scenes"
        ]
        self.assertEqual(1, len(evidence_reviews))
        self.assertEqual("1", evidence_reviews[0]["chapterId"])
        self.assertEqual("scene-1-002", evidence_reviews[0]["sceneId"])
        self.assertEqual(
            ["Q9:summary:0001"],
            evidence_reviews[0]["offendingEvidenceIds"],
        )
        transition = next(
            item
            for item in report["transitions"]
            if item["chapterId"] == "1"
        )
        self.assertEqual(
            ["Q1:summary:0001", "Q1:summary:0002"],
            transition["evidenceIds"],
        )
        self.assertNotIn("Q9:summary:0001", transition["evidenceIds"])

    def test_incomplete_transition_is_unexplained(self):
        mutations = {
            "missing-status": lambda transition: transition.pop(
                "status"
            ),
            "unknown-status": lambda transition: transition.update(
                {"status": "unknown"}
            ),
            "missing-reasons": lambda transition: transition.update(
                {"reasons": []}
            ),
            "missing-evidence": lambda transition: transition.update(
                {"evidenceIds": []}
            ),
            "unlocatable-evidence": lambda transition: transition.update(
                {"evidenceIds": ["Q9:summary:0001"]}
            ),
        }
        for name, mutate in mutations.items():
            with self.subTest(name=name):
                documents, event_ledgers = chronology_fixture()
                mutate(documents["1"]["scenes"][1]["transition"])

                report = audit_chronology(documents, event_ledgers)

                self.assertEqual(
                    1,
                    report["totals"]["unexplainedTransitions"],
                )
                reviews = [
                    item
                    for item in report["reviewRequired"]
                    if item["reasonCode"] == "unexplained-transition"
                    and item["chapterId"] == "1"
                ]
                self.assertEqual(1, len(reviews))

    def test_missing_event_zone_is_unresolved_without_fake_event_fields(self):
        documents, event_ledgers = chronology_fixture()
        event_ledgers["6"]["events"].append(
            _event(
                "6",
                "Q6:summary:unlocated",
                sequence=2,
                zone_id=None,
            )
        )

        report = audit_chronology(documents, event_ledgers)

        unresolved = [
            item
            for item in report["unresolvedLocations"]
            if item.get("eventId")
            == "event:6:Q6:summary:unlocated"
        ]
        self.assertEqual(1, len(unresolved))
        self.assertEqual("missing-zone", unresolved[0]["reasonCode"])
        self.assertNotIn("locationStatus", unresolved[0])

    def test_missing_event_zone_ignores_reference_only_evidence(self):
        documents, event_ledgers = chronology_fixture()
        evidence_id = "Q6:title:0001"
        documents["6"]["dispositions"].append(
            {
                "evidenceId": evidence_id,
                "destination": "reference-only",
                "shotIds": [],
                "reasonZh": "标题证据不进入可见剧本。",
            }
        )
        event_ledgers["6"]["events"].append(
            _event(
                "6",
                evidence_id,
                sequence=2,
                zone_id=None,
            )
        )

        report = audit_chronology(documents, event_ledgers)

        self.assertFalse(
            any(
                item.get("eventId") == f"event:6:{evidence_id}"
                for item in report["unresolvedLocations"]
            )
        )

    def test_scene_location_record_owns_event_with_missing_zone(self):
        documents, event_ledgers = chronology_fixture()
        event_ledgers["3"]["events"][0]["zoneId"] = None

        report = audit_chronology(documents, event_ledgers)

        chapter_three = [
            item
            for item in report["unresolvedLocations"]
            if item["chapterId"] == "3"
        ]
        self.assertEqual(1, len(chapter_three))
        self.assertEqual("scene-3-001", chapter_three[0]["sceneId"])
        self.assertNotIn("eventId", chapter_three[0])

    def test_full_stage_export_preserves_run_main_chronology_audit(self):
        corpus = synthetic_main_corpus()
        corpus["supportingQuests"] = [
            {
                "questId": 201001,
                "title": "奇怪的袭击",
                "inferredMainStory": False,
                "supportingStorylineIds": ["1"],
                "referencedQuestIds": [],
                "relationships": [],
                "zones": [],
                "zoneEvidence": [],
                "cutsceneIds": [],
                "cutsceneCandidateIds": [],
                "characterIds": [],
                "evidence": [
                    {
                        "evidenceId": "Q201001:summary:0001",
                        "questId": 201001,
                        "kind": "summary",
                        "normalizedChinese": (
                            "冒险家从光晕抵达古老圣疗殿堂。"
                        ),
                        "sourceOrder": 0,
                    }
                ],
            }
        ]
        corpus["storylines"][0]["supportingQuestIds"] = [201001]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            main_result = StoryPipeline(
                corpus=corpus,
                metadata_generator=RecordingGenerator(),
                cache=DigestCache(root / "cache"),
                work_root=root / "main-work",
                public_root=root / "main-candidate",
            ).run_main()
            expected_report = main_result["chronologyAudit"]
            conflict = next(
                item
                for item in expected_report["reviewRequired"]
                if item["reasonCode"] == "source-chronology-conflict"
                and item["evidenceIds"] == ["Q201001:summary:0001"]
            )
            self.assertEqual("1", conflict["chapterId"])
            self.assertFalse(
                any(
                    item["evidenceId"] == "Q201001:summary:0001"
                    for item in expected_report["relocatedEvidence"]
                )
            )

            full_fixture = (
                test_pipeline_module.FullExportTests().fixture()
            )
            full_pipeline = FullStoryPipeline(
                source=full_fixture[0],
                cache=DigestCache(root / "full-cache"),
                work_root=root / "full-work",
                public_root=root / "public",
            )
            context = {
                "main": main_result,
                "side-classification": {},
                "side-summaries": full_fixture[3],
                "side-screenplays": {
                    "documents": full_fixture[2],
                    "matches": full_fixture[5],
                    "audit": {
                        "coverage": {},
                        "integrity": {
                            "mainDocumentDigestsUnchanged": True,
                        },
                    },
                },
                "cutscenes": {
                    "confirmed": full_fixture[4],
                    "candidateContentPassed": True,
                },
            }
            with mock.patch.object(
                pipeline_module,
                "build_full_audit",
                return_value=full_fixture[6],
            ):
                exported = full_pipeline._stage_export(context)

            full_report = json.loads(
                (
                    Path(exported["stagingPath"])
                    / "main"
                    / "chronology-audit.json"
                ).read_text(encoding="utf-8")
            )
            self.assertEqual(expected_report, full_report)
            full_conflict = next(
                item
                for item in full_report["reviewRequired"]
                if item["reasonCode"] == "source-chronology-conflict"
                and item["evidenceIds"] == ["Q201001:summary:0001"]
            )
            self.assertEqual(conflict, full_conflict)

            missing_report_context = copy.deepcopy(context)
            missing_report_context["main"].pop("chronologyAudit")
            with self.assertRaisesRegex(KeyError, "chronologyAudit"):
                full_pipeline._stage_export(missing_report_context)

    def test_direct_export_marks_missing_event_ledgers_incomplete(self):
        documents, _ = chronology_fixture()
        corpus = {
            "schemaVersion": 2,
            "sourceDigest": "sha256:chronology-fallback",
            "prologues": [
                {
                    **documents["0"]["storyline"],
                    "questIds": list(documents["0"]["questIds"]),
                }
            ],
            "storylines": [
                {
                    **document["storyline"],
                    "questIds": list(document["questIds"]),
                }
                for chapter_id, document in documents.items()
                if chapter_id != "0"
            ],
        }
        audit = {
            "coverage": {
                "prologueChapters": "1 / 1",
                "mainQuests": "631 / 631",
                "mainStorylines": "22 / 22",
            }
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            export_main_candidate(
                root,
                corpus,
                documents,
                audit,
            )

            report = json.loads(
                (
                    root / "main" / "chronology-audit.json"
                ).read_text(encoding="utf-8")
            )
            self.assertFalse(report["complete"])
            self.assertEqual(
                "0 / 23",
                report["coverage"]["eventLedgers"],
            )
            missing = [
                item
                for item in report["reviewRequired"]
                if item["reasonCode"] == "missing-event-ledgers"
            ]
            self.assertEqual(1, len(missing))
            self.assertEqual(
                sorted(documents, key=storyline_sort_key),
                missing[0]["missingChapterIds"],
            )

    def test_legacy_full_export_round_trip_omits_strict_prologue_metadata(self):
        fixture = test_pipeline_module.FullExportTests().fixture()
        legacy_source = copy.deepcopy(fixture[0])
        legacy_source.pop("prologues", None)
        legacy_source.pop("prologueQuests", None)
        legacy_documents = {}
        for chapter_id, document in copy.deepcopy(fixture[1]).items():
            if chapter_id == "0":
                continue
            document["storyline"].pop("chapterType", None)
            legacy_documents[chapter_id] = document
        legacy_audit = copy.deepcopy(fixture[6])
        legacy_audit["coverage"].pop("prologueChapters", None)

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = export_full_candidate(
                root,
                source=legacy_source,
                main_documents=legacy_documents,
                side_documents=fixture[2],
                quest_summaries=fixture[3],
                cutscenes=fixture[4],
                matches=fixture[5],
                audit=legacy_audit,
            )
            main_manifest = json.loads(
                (root / "main" / "manifest.json").read_text(
                    encoding="utf-8"
                )
            )

            self.assertNotIn("prologueChapters", manifest["counts"])
            self.assertNotIn("mainChapters", manifest["counts"])
            self.assertNotIn("prologueCount", manifest["main"])
            self.assertNotIn("chapterCount", manifest["main"])
            self.assertNotIn(
                "prologueChapters",
                main_manifest["totals"],
            )
            self.assertTrue(
                all(
                    "chapterType" not in entry
                    for entry in main_manifest["storylines"]
                )
            )
            report = FullStoryPipeline(
                source=legacy_source,
                cache=DigestCache(root / "cache"),
                work_root=root / "work",
                public_root=root,
            ).validate_full()
            self.assertTrue(report["candidateContentPassed"], report)

    def test_review_ids_include_event_identity_and_all_evidence(self):
        cases = (
            (
                "same-evidence",
                [
                    ("event:6:first", ["Q6:summary:shared"]),
                    ("event:6:second", ["Q6:summary:shared"]),
                ],
            ),
            (
                "same-first-evidence",
                [
                    (
                        "event:6:first",
                        ["Q6:summary:shared", "Q6:summary:first"],
                    ),
                    (
                        "event:6:second",
                        ["Q6:summary:shared", "Q6:summary:second"],
                    ),
                ],
            ),
        )
        for name, values in cases:
            with self.subTest(name=name):
                documents, event_ledgers = chronology_fixture()
                for sequence, (event_id, evidence_ids) in enumerate(
                    values,
                    2,
                ):
                    event = _event(
                        "6",
                        evidence_ids[0],
                        sequence=sequence,
                        zone_id=None,
                    )
                    event["eventId"] = event_id
                    event["evidenceIds"] = evidence_ids
                    event_ledgers["6"]["events"].append(event)

                report = audit_chronology(documents, event_ledgers)

                reviews = [
                    item
                    for item in report["reviewRequired"]
                    if item["reasonCode"] == "unresolved-location"
                    and item["chapterId"] == "6"
                ]
                self.assertEqual(2, len(reviews))
                self.assertEqual(
                    {event_id for event_id, _ in values},
                    {item["eventId"] for item in reviews},
                )
                self.assertEqual(
                    2,
                    len({item["id"] for item in reviews}),
                )

    def test_rejects_malformed_consumed_schema_values_with_paths(self):
        cases = (
            (
                "storyline-string",
                lambda documents, _: documents["1"].update(
                    {"storyline": "invalid"}
                ),
                "documents[1].storyline",
            ),
            (
                "provenance-string",
                lambda documents, _: documents["1"]["scenes"][0][
                    "shots"
                ][0].update({"provenance": "invalid"}),
                "documents[1].scenes[0].shots[0].provenance",
            ),
            (
                "characters-integer",
                lambda documents, _: documents["1"]["scenes"][0][
                    "shots"
                ][0].update({"characters": 7}),
                "documents[1].scenes[0].shots[0].characters",
            ),
            (
                "reasons-string",
                lambda documents, _: documents["1"]["scenes"][1][
                    "transition"
                ].update({"reasons": "quest-stage-order"}),
                "documents[1].scenes[1].transition.reasons",
            ),
            (
                "reasons-integer",
                lambda documents, _: documents["1"]["scenes"][1][
                    "transition"
                ].update({"reasons": 7}),
                "documents[1].scenes[1].transition.reasons",
            ),
            (
                "evidence-string",
                lambda documents, _: documents["1"]["scenes"][1][
                    "transition"
                ].update({"evidenceIds": "Q1:summary:0001"}),
                "documents[1].scenes[1].transition.evidenceIds",
            ),
            (
                "event-evidence-string",
                lambda _, ledgers: ledgers["1"]["events"][0].update(
                    {"evidenceIds": "Q1:summary:0001"}
                ),
                "eventLedgers[1].events[0].evidenceIds",
            ),
            (
                "event-reasons-integer",
                lambda _, ledgers: ledgers["1"]["events"][0].update(
                    {"chronologyReasons": 7}
                ),
                "eventLedgers[1].events[0].chronologyReasons",
            ),
        )
        for name, mutate, path in cases:
            with self.subTest(name=name):
                documents, event_ledgers = chronology_fixture()
                mutate(documents, event_ledgers)

                with self.assertRaisesRegex(
                    ValueError,
                    re.escape(path),
                ):
                    audit_chronology(documents, event_ledgers)

    def test_rejects_invalid_inferred_character_confidence(self):
        for confidence in (
            True,
            "0.82",
            math.nan,
            math.inf,
            0,
            0.74,
            0.749999,
            -0.01,
            1.01,
        ):
            with self.subTest(confidence=confidence):
                documents, event_ledgers = chronology_fixture()
                documents["5"]["scenes"][0]["shots"][0][
                    "characters"
                ][0]["confidence"] = confidence

                with self.assertRaisesRegex(
                    ValueError,
                    re.escape(
                        "documents[5].scenes[0].shots[0]."
                        "characters[0].confidence"
                    ),
                ):
                    audit_chronology(documents, event_ledgers)

    def test_accepts_minimum_inferred_character_confidence(self):
        documents, event_ledgers = chronology_fixture()
        documents["5"]["scenes"][0]["shots"][0][
            "characters"
        ][0]["confidence"] = 0.75

        report = audit_chronology(documents, event_ledgers)

        self.assertEqual(
            {
                "0.75-0.84": 1,
                "0.85-0.94": 0,
                "0.95-1.00": 0,
            },
            report["inferredCharacters"]["confidenceBuckets"],
        )

    def test_non_inferred_character_confidence_is_not_consumed(self):
        documents, event_ledgers = chronology_fixture()
        character = documents["5"]["scenes"][0]["shots"][0][
            "characters"
        ][0]
        character["status"] = "identified"
        character["confidence"] = "not-used-by-chronology-audit"

        report = audit_chronology(documents, event_ledgers)

        self.assertEqual(
            0,
            report["inferredCharacters"]["attributionCount"],
        )

    def test_complete_requires_full_default_chapter_scope(self):
        empty = audit_chronology({}, {})
        self.assertFalse(empty["complete"])
        self.assertEqual("0 / 23", empty["coverage"]["chapters"])

        documents, event_ledgers = chronology_fixture()
        targeted = audit_chronology(
            {"1": documents["1"]},
            {"1": event_ledgers["1"]},
        )
        self.assertFalse(targeted["complete"])
        self.assertEqual("1 / 23", targeted["coverage"]["chapters"])
        self.assertEqual(
            "1 / 1",
            targeted["coverage"]["eventLedgers"],
        )

    def test_targeted_run_main_chronology_audit_is_incomplete(self):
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

            report = pipeline.run_main(
                storyline_id="1",
            )["chronologyAudit"]

        self.assertFalse(report["complete"])
        self.assertEqual("1 / 23", report["coverage"]["chapters"])
        self.assertEqual("1 / 1", report["coverage"]["eventLedgers"])

    def test_rejects_duplicate_chapter_ledgers_in_list_input(self):
        _, event_ledgers = chronology_fixture()
        ledger = {
            **copy.deepcopy(event_ledgers["1"]),
            "chapterId": "1",
        }

        with self.assertRaisesRegex(
            ValueError,
            re.escape("eventLedgers[1].chapterId"),
        ):
            audit_chronology({}, [ledger, copy.deepcopy(ledger)])

    def test_rejects_duplicate_event_ids_with_field_path(self):
        documents, event_ledgers = chronology_fixture()
        duplicate = copy.deepcopy(event_ledgers["1"]["events"][0])
        event_ledgers["1"]["events"].append(duplicate)

        with self.assertRaisesRegex(
            ValueError,
            re.escape("eventLedgers[1].events[1].eventId"),
        ):
            audit_chronology(documents, event_ledgers)

    def test_duplicate_valid_transition_values_are_stably_deduplicated(self):
        documents, event_ledgers = chronology_fixture()
        transition = documents["1"]["scenes"][1]["transition"]
        transition["reasons"] = [
            "quest-stage-order",
            "quest-stage-order",
        ]
        transition["evidenceIds"] = [
            "Q1:summary:0001",
            "Q1:summary:0001",
            "Q1:summary:0002",
            "Q1:summary:0002",
        ]

        report = audit_chronology(documents, event_ledgers)
        value = next(
            item
            for item in report["transitions"]
            if item["chapterId"] == "1"
        )

        self.assertEqual(["quest-stage-order"], value["reasons"])
        self.assertEqual(
            ["Q1:summary:0001", "Q1:summary:0002"],
            value["evidenceIds"],
        )

    def test_location_ignores_non_contract_scene_fields(self):
        documents, event_ledgers = chronology_fixture()
        scene = documents["3"]["scenes"][0]
        scene["headingZh"] = "外景 · 已知地点 · 日"
        scene["location"] = {"status": "unresolved", "place": "地点未详"}
        scene["locationStatus"] = "unresolved"
        scene["place"] = "地点未详"

        report = audit_chronology(documents, event_ledgers)

        self.assertFalse(
            any(
                item["chapterId"] == "3"
                for item in report["unresolvedLocations"]
            )
        )
        scene["headingZh"] = "外景 · 地点未详 · 日"
        report = audit_chronology(documents, event_ledgers)
        self.assertTrue(
            any(
                item["chapterId"] == "3"
                and item.get("sceneId") == "scene-3-001"
                for item in report["unresolvedLocations"]
            )
        )

    def test_rejects_unknown_chapter_ids(self):
        documents, event_ledgers = chronology_fixture()
        unknown = copy.deepcopy(documents["1"])
        unknown["storyline"]["storylineId"] = "unknown"
        documents["unknown"] = unknown

        with self.assertRaisesRegex(
            ValueError,
            re.escape(
                "documents[unknown].storyline.storylineId"
            ),
        ):
            audit_chronology(documents, event_ledgers)

    def test_run_main_returns_and_exports_chronology_audit(self):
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

            report_path = root / "public" / "main" / "chronology-audit.json"
            manifest = json.loads(
                (
                    root
                    / "public"
                    / "main"
                    / "manifest.json"
                ).read_text(encoding="utf-8")
            )
            exported_report = json.loads(
                report_path.read_text(encoding="utf-8")
            )
            self.assertEqual(
                result["chronologyAudit"],
                exported_report,
            )
            self.assertEqual(
                "23 / 23",
                exported_report["coverage"]["chapters"],
            )
            self.assertEqual(
                "main/chronology-audit.json",
                manifest["artifacts"]["chronologyAuditPath"],
            )


if __name__ == "__main__":
    unittest.main()
