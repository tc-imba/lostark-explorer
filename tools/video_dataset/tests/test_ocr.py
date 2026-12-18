from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from PIL import Image


class FakeOcrEngine:
    def __call__(self, path: str):
        del path
        return (
            [
                (
                    [[12, 402], [121, 402], [121, 414], [12, 414]],
                    "尼尔：队长，好像白折腾一趟了……",
                    0.91,
                ),
                (
                    [[13, 414], [150, 414], [150, 428], [13, 428]],
                    "墨菲斯：哈哈，冷静点，我会支付报酬的。",
                    0.94,
                ),
                (
                    [[870, 16], [948, 16], [948, 53], [870, 53]],
                    "bilibili",
                    0.88,
                ),
                (
                    [[800, 209], [874, 209], [874, 222], [800, 222]],
                    "古老预言的召唤",
                    0.88,
                ),
            ],
            0.01,
        )


class LocalOcrObservationTests(unittest.TestCase):
    def test_extracts_attributed_dialogue_and_watermark_from_frames(self):
        from tools.video_dataset.ocr import build_local_ocr_observations

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            frame = (
                output
                / "frames"
                / "video-a"
                / "seg-video-a-0001"
                / "mid.jpg"
            )
            frame.parent.mkdir(parents=True)
            Image.new("RGB", (960, 540), color="black").save(frame)
            worksheet = {
                "schemaVersion": 1,
                "videoId": "video-a",
                "observations": [
                    {
                        "segmentId": "seg-video-a-0001",
                        "startMs": 0,
                        "endMs": 5_000,
                        "referenceFramePaths": [
                            "frames/video-a/seg-video-a-0001/mid.jpg"
                        ],
                        "subtitleZh": [],
                        "visibleCharacters": [],
                        "actionsZh": [],
                        "locationZh": None,
                        "lightingZh": None,
                        "cameraScaleZh": None,
                        "cameraMovementZh": None,
                        "hasHud": False,
                        "hasCommentary": False,
                        "hasWatermark": False,
                        "usage": "unresolved",
                        "reviewStatus": "unreviewed",
                        "confidence": 0,
                        "method": None,
                        "reviewer": None,
                        "reviewedAt": None,
                    }
                ],
            }

            document = build_local_ocr_observations(
                output,
                worksheet,
                engine=FakeOcrEngine(),
            )

        observation = document["observations"][0]
        self.assertEqual(
            [
                "队长，好像白折腾一趟了……",
                "哈哈，冷静点，我会支付报酬的。",
            ],
            observation["subtitleZh"],
        )
        self.assertEqual(
            ["尼尔", "墨菲斯"],
            observation["visibleCharacters"],
        )
        self.assertTrue(observation["hasWatermark"])
        self.assertTrue(observation["hasHud"])
        self.assertEqual("local-ocr", observation["method"])
        self.assertEqual("unreviewed", observation["reviewStatus"])
        self.assertEqual("unresolved", observation["usage"])

    def test_marks_ui_only_segment_gameplay_heavy(self):
        from tools.video_dataset.ocr import derive_segment_observation

        observation = derive_segment_observation(
            {
                "segmentId": "seg-video-a-0001",
                "startMs": 0,
                "endMs": 5_000,
                "referenceFramePaths": ["frames/a.jpg"],
            },
            [
                {
                    "textZh": "查看技能窗口",
                    "confidence": 0.99,
                    "box": [345, 409, 454, 421],
                    "frameWidth": 960,
                    "frameHeight": 540,
                },
                {
                    "textZh": "在这里可以升级技能和设置快捷键。",
                    "confidence": 0.95,
                    "box": [345, 421, 650, 440],
                    "frameWidth": 960,
                    "frameHeight": 540,
                },
            ],
        )

        self.assertEqual("gameplay-heavy", observation["usage"])
        self.assertEqual([], observation["subtitleZh"])
        self.assertTrue(observation["hasHud"])

    def test_exports_local_ocr_observation_document(self):
        from tools.video_dataset.ocr import export_local_ocr_observations

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            frame = (
                output
                / "frames"
                / "video-a"
                / "seg-video-a-0001"
                / "mid.jpg"
            )
            frame.parent.mkdir(parents=True)
            Image.new("RGB", (960, 540), color="black").save(frame)
            worksheet = {
                "schemaVersion": 1,
                "videoId": "video-a",
                "observations": [
                    {
                        "segmentId": "seg-video-a-0001",
                        "startMs": 0,
                        "endMs": 5_000,
                        "referenceFramePaths": [
                            "frames/video-a/seg-video-a-0001/mid.jpg"
                        ],
                    }
                ],
            }

            relative_path = export_local_ocr_observations(
                output,
                worksheet,
                engine=FakeOcrEngine(),
            )
            written = (
                output / relative_path
            ).read_text(encoding="utf-8")

        self.assertEqual(
            "observations/local-ocr/video-a.json",
            relative_path,
        )
        self.assertIn("队长，好像白折腾一趟了", written)


if __name__ == "__main__":
    unittest.main()
