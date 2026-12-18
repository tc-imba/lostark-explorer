from __future__ import annotations

import tracemalloc
import unittest
from unittest.mock import patch


def shot(
    shot_id: str,
    dialogue: list[str],
    *,
    characters: list[str] | None = None,
) -> dict[str, object]:
    return {
        "shotId": shot_id,
        "dialogueZh": dialogue,
        "characters": characters or [],
        "locationZh": None,
    }


def segment(
    segment_id: str,
    dialogue: list[str],
    start_ms: int,
    end_ms: int,
    *,
    characters: list[str] | None = None,
) -> dict[str, object]:
    return {
        "videoId": "video-a",
        "segmentId": segment_id,
        "subtitleZh": dialogue,
        "visibleCharacters": characters or [],
        "locationZh": None,
        "startMs": start_ms,
        "endMs": end_ms,
        "usage": "usable",
        "reviewStatus": "unreviewed",
    }


def alignment(
    video_id: str,
    segment_id: str,
    shot_id: str,
    *,
    confidence: float = 0.95,
    review_status: str = "unreviewed",
) -> dict[str, object]:
    status = "high-confidence" if confidence >= 0.9 else "candidate"
    return {
        "alignmentId": f"align-{video_id}-{segment_id}-{shot_id}",
        "videoId": video_id,
        "segmentId": segment_id,
        "shotId": shot_id,
        "startMs": 1_000,
        "endMs": 2_000,
        "confidence": confidence,
        "status": status,
        "reviewStatus": review_status,
        "usage": "usable",
        "reasons": ["fixture"],
        "referenceFramePaths": [
            f"frames/{video_id}/{segment_id}/first.jpg"
        ],
    }


class VideoAlignmentTests(unittest.TestCase):
    def test_alignment_scale_precomputes_features_and_uses_compact_state(self):
        from tools.video_dataset import alignment as video_alignment

        shots = [
            shot(f"shot-{index:04d}", [])
            for index in range(1_559)
        ]
        segments = [
            segment(
                f"segment-{index:04d}",
                [],
                index * 2 + 1,
                index * 2 + 2,
            )
            for index in range(198)
        ]
        normalize_calls = 0
        real_normalize = video_alignment.normalize_dialogue

        def counted_normalize(value):
            nonlocal normalize_calls
            normalize_calls += 1
            return real_normalize(value)

        tracemalloc.start()
        try:
            with patch.object(
                video_alignment,
                "normalize_dialogue",
                side_effect=counted_normalize,
            ):
                result = video_alignment.align_segments(
                    shots=shots,
                    segments=segments,
                    filename_hints=[],
                )
            _, peak_bytes = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()

        self.assertEqual([], result)
        self.assertLess(normalize_calls, 10_000)
        self.assertLess(peak_bytes, 20_000_000)

    def test_alignment_predecessors_support_more_than_65535_shots(self):
        from tools.video_dataset.alignment import align_segments

        shots = [
            shot(
                f"shot-{index:05d}",
                (
                    ["第一处匹配"]
                    if index == 70_000
                    else ["第二处匹配"]
                    if index == 70_001
                    else []
                ),
            )
            for index in range(1, 70_002)
        ]
        segments = [
            segment(
                "segment-first",
                ["第一处匹配"],
                1_000,
                2_000,
            ),
            segment(
                "segment-second",
                ["第二处匹配"],
                2_000,
                3_000,
            ),
        ]

        result = align_segments(
            shots=shots,
            segments=segments,
            filename_hints=[],
        )

        self.assertEqual(
            ["shot-70000", "shot-70001"],
            [row["shotId"] for row in result],
        )

    def test_exact_dialogue_aligns_segment_to_prologue_shot(self):
        from tools.video_dataset.alignment import align_segments

        result = align_segments(
            shots=[shot("shot-0-001", ["我是贝拉……"])],
            segments=[
                segment(
                    "seg-video-a-0001",
                    ["我是贝拉……"],
                    1_000,
                    5_000,
                )
            ],
            filename_hints=["遗忘之地"],
        )

        self.assertEqual("shot-0-001", result[0]["shotId"])
        self.assertGreaterEqual(result[0]["confidence"], 0.9)
        self.assertIn("exact-dialogue", result[0]["reasons"])

    def test_alignment_does_not_reverse_segment_order(self):
        from tools.video_dataset.alignment import align_segments

        result = align_segments(
            shots=[
                shot("shot-a", ["第一句"]),
                shot("shot-b", ["第二句"]),
            ],
            segments=[
                segment("seg-video-a-0001", ["第一句"], 1_000, 2_000),
                segment("seg-video-a-0002", ["第二句"], 3_000, 4_000),
            ],
            filename_hints=[],
        )

        self.assertEqual(
            ["seg-video-a-0001", "seg-video-a-0002"],
            [item["segmentId"] for item in result],
        )
        self.assertEqual(
            ["shot-a", "shot-b"],
            [item["shotId"] for item in result],
        )

    def test_alignment_uses_earliest_history_across_equal_score_plateau(self):
        from tools.video_dataset.alignment import align_segments

        first_shot = shot(
            "shot-a",
            ["甲"],
            characters=["共同角色"],
        )
        first_shot["titleZh"] = "共同提示"
        second_shot = shot(
            "shot-b",
            ["乙"],
            characters=["共同角色"],
        )
        second_shot["titleZh"] = "共同提示"
        first_segment = segment(
            "seg-video-a-0001",
            [],
            1_000,
            2_000,
            characters=["共同角色"],
        )
        second_segment = segment(
            "seg-video-a-0002",
            ["乙"],
            2_000,
            3_000,
        )

        result = align_segments(
            shots=[first_shot, second_shot],
            segments=[first_segment, second_segment],
            filename_hints=["共同提示"],
        )

        self.assertEqual(
            ["shot-a", "shot-b"],
            [item["shotId"] for item in result],
        )

    def test_alignment_skips_similarity_for_nonexact_pairs_without_support(
        self,
    ):
        from tools.video_dataset import alignment as video_alignment

        real_matcher = video_alignment.SequenceMatcher
        matcher_calls = 0

        def counted_matcher(*args, **kwargs):
            nonlocal matcher_calls
            matcher_calls += 1
            return real_matcher(*args, **kwargs)

        with patch.object(
            video_alignment,
            "SequenceMatcher",
            side_effect=counted_matcher,
        ):
            result = video_alignment.align_segments(
                shots=[shot("shot-a", ["完全不同的甲"])],
                segments=[
                    segment(
                        "segment-a",
                        ["另一个无关的乙"],
                        1_000,
                        2_000,
                    )
                ],
                filename_hints=[],
            )

        self.assertEqual([], result)
        self.assertEqual(0, matcher_calls)

    def test_normalization_maps_aman_to_ailun(self):
        from tools.video_dataset.alignment import align_segments

        result = align_segments(
            shots=[shot("shot-1", ["艾伦，小心！"])],
            segments=[
                segment(
                    "seg-video-a-0001",
                    ["阿曼，小心!"],
                    1_000,
                    2_000,
                )
            ],
            filename_hints=[],
        )

        self.assertEqual("shot-1", result[0]["shotId"])
        self.assertIn("exact-dialogue", result[0]["reasons"])

    def test_overlay_preserves_historical_conflicts_and_appends_automatic_rows(
        self,
    ):
        from tools.video_dataset.alignment import overlay_alignments

        historical = alignment(
            "video-a",
            "segment-a",
            "shot-a",
            confidence=0.72,
            review_status="reviewed",
        )
        automatic_conflict = alignment(
            "video-a",
            "segment-a",
            "shot-a",
        )
        automatic_later = alignment(
            "video-b",
            "segment-c",
            "shot-c",
        )
        automatic_earlier = alignment(
            "video-a",
            "segment-b",
            "shot-b",
        )

        result = overlay_alignments(
            historical=[historical],
            automatic=[
                automatic_later,
                automatic_conflict,
                automatic_earlier,
            ],
        )

        self.assertEqual(historical, result[0])
        self.assertEqual(
            [
                ("video-a", "segment-a", "shot-a"),
                ("video-a", "segment-b", "shot-b"),
                ("video-b", "segment-c", "shot-c"),
            ],
            [
                (
                    row["videoId"],
                    row["segmentId"],
                    row["shotId"],
                )
                for row in result
            ],
        )

    def test_overlay_collapses_exact_duplicates_and_is_idempotent(self):
        from tools.video_dataset.alignment import overlay_alignments

        historical = alignment("video-a", "segment-a", "shot-a")
        automatic = alignment("video-a", "segment-b", "shot-b")

        first = overlay_alignments(
            historical=[historical, dict(historical)],
            automatic=[
                automatic,
                dict(automatic),
                dict(historical),
            ],
        )
        second = overlay_alignments(
            historical=first,
            automatic=[dict(automatic), dict(historical)],
        )

        self.assertEqual([historical, automatic], first)
        self.assertEqual(first, second)

    def test_overlay_rejects_conflicting_duplicates_within_each_source(self):
        from tools.video_dataset.alignment import (
            VideoAlignmentError,
            overlay_alignments,
        )

        for source_name in ("historical", "automatic"):
            with self.subTest(source=source_name):
                first = alignment("video-a", "segment-a", "shot-a")
                conflicting = alignment(
                    "video-a",
                    "segment-a",
                    "shot-a",
                    confidence=0.72,
                )
                arguments = {
                    "historical": [],
                    "automatic": [],
                }
                arguments[source_name] = [first, conflicting]

                with self.assertRaises(VideoAlignmentError):
                    overlay_alignments(**arguments)

    def test_overlay_deep_copies_nested_mutable_fields(self):
        from tools.video_dataset.alignment import overlay_alignments

        historical = alignment("video-a", "segment-a", "shot-a")
        automatic = alignment("video-a", "segment-b", "shot-b")

        result = overlay_alignments(
            historical=[historical],
            automatic=[automatic],
        )
        historical["reasons"].append("input-mutated")
        automatic["referenceFramePaths"].append("input-mutated.jpg")
        result[0]["referenceFramePaths"].append("result-mutated.jpg")
        result[1]["reasons"].append("result-mutated")

        self.assertEqual(["fixture"], result[0]["reasons"])
        self.assertEqual(
            [
                "frames/video-a/segment-b/first.jpg",
            ],
            result[1]["referenceFramePaths"],
        )
        self.assertEqual(
            [
                "frames/video-a/segment-a/first.jpg",
            ],
            historical["referenceFramePaths"],
        )
        self.assertEqual(["fixture"], automatic["reasons"])

    def test_overlay_rejects_rows_without_a_complete_canonical_key(self):
        from tools.video_dataset.alignment import (
            VideoAlignmentError,
            overlay_alignments,
        )

        invalid = alignment("video-a", "segment-a", "shot-a")
        del invalid["segmentId"]

        with self.assertRaises(VideoAlignmentError):
            overlay_alignments(
                historical=[invalid],
                automatic=[],
            )


if __name__ == "__main__":
    unittest.main()
