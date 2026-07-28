import unittest
import json
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tools.story_generation import cli
from tools.story_generation.prompts import (
    ADAPTATION_POLICY_VERSION,
    editorial_source_digest,
)


def source_fixture():
    storyline = {
        "storylineId": "1",
        "groupIds": [1],
        "slug": "1",
        "questIds": [1],
        "orderBasis": "numeric",
        "orderNotes": [],
    }
    quests = [
        {
            "questId": 1,
            "title": "开始",
            "evidence": [
                {
                    "evidenceId": "Q1:summary:0001",
                    "questId": 1,
                    "kind": "summary",
                    "normalizedChinese": "村庄受到威胁。",
                }
            ],
        }
    ]
    return storyline, quests


def metadata_fixture(storyline, quests):
    return {
        "titleZh": "第一故事线",
        "synopsisFacts": [
            {
                "textZh": "村庄受到威胁",
                "evidenceIds": ["Q1:summary:0001"],
                "questIds": [1],
            }
        ],
        "sceneHeadings": {"1": "村庄"},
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


class CliIntegrationTests(unittest.TestCase):
    def test_cli_accepts_source_and_full_corpus_modes(self):
        source = cli._parser().parse_args(
            [
                "source",
                "--input",
                "quests.json",
                "--efgame",
                "EFGame",
                "--source-output",
                "story-sources.json",
            ]
        )
        generate = cli._parser().parse_args(["generate-full"])
        validate = cli._parser().parse_args(["validate-full"])
        auto = cli._parser().parse_args(
            [
                "auto-full",
                "--efgame",
                "EFGame",
                "--output",
                "public-story-data",
            ]
        )

        self.assertEqual("source", source.mode)
        self.assertEqual("quests.json", str(source.input))
        self.assertEqual("EFGame", str(source.efgame))
        self.assertEqual("story-sources.json", str(source.source_output))
        self.assertEqual("generate-full", generate.mode)
        self.assertEqual("validate-full", validate.mode)
        self.assertEqual("auto-full", auto.mode)

    def test_root_package_exposes_full_story_commands(self):
        package = json.loads(
            Path("package.json").read_text(encoding="utf-8")
        )
        scripts = package["scripts"]
        self.assertEqual(
            "npm run story:cli -- source",
            scripts["story:source"],
        )
        self.assertEqual(
            "npm run story:cli -- generate-full",
            scripts["story:full"],
        )
        self.assertEqual(
            "npm run story:cli -- validate-full",
            scripts["story:validate-full"],
        )
        self.assertEqual(
            "npm run story:cli -- auto-full",
            scripts["story:auto-full"],
        )

    def test_cli_accepts_main_generation_and_validation_sources(self):
        generate = cli._parser().parse_args(
            [
                "generate-main",
                "--source",
                "story-sources.json",
                "--storyline",
                "1",
                "--invalidate",
                "main:1",
            ]
        )
        validate = cli._parser().parse_args(
            [
                "validate-main",
                "--source",
                "story-sources.json",
            ]
        )

        self.assertEqual("generate-main", generate.mode)
        self.assertEqual("story-sources.json", str(generate.source))
        self.assertEqual("1", generate.storyline)
        self.assertEqual(["main:1"], generate.invalidate)
        self.assertEqual("validate-main", validate.mode)

    def test_cli_accepts_side_generation_validation_and_targeted_invalidation(self):
        generate = cli._parser().parse_args(
            [
                "generate-side",
                "--source",
                "story-sources.json",
                "--main-root",
                "main-candidate",
                "--invalidate",
                "side-quest:101",
                "--invalidate",
                "side-story:S100",
                "--invalidate",
                "side-match:S100",
            ]
        )
        validate = cli._parser().parse_args(
            [
                "validate-side",
                "--source",
                "story-sources.json",
                "--main-root",
                "main-candidate",
            ]
        )

        self.assertEqual("generate-side", generate.mode)
        self.assertEqual("story-sources.json", str(generate.source))
        self.assertEqual("main-candidate", str(generate.main_root))
        self.assertEqual(
            [
                "side-quest:101",
                "side-story:S100",
                "side-match:S100",
            ],
            generate.invalidate,
        )
        self.assertEqual("validate-side", validate.mode)

    def test_cli_repair_validator_binds_model_metadata_to_exact_source(self):
        storyline, quests = source_fixture()
        validator = cli._editorial_validator(storyline, quests)
        valid = metadata_fixture(storyline, quests)
        self.assertEqual([], validator(valid))

        invalid = metadata_fixture(storyline, quests)
        invalid["synopsisFacts"][0]["evidenceIds"] = ["Q1:missing:0001"]
        invalid["metadataAudit"]["sourceDigest"] = "wrong"
        errors = validator(invalid)
        self.assertTrue(
            any("citations" in error for error in errors),
            errors,
        )
        self.assertTrue(
            any("source digest" in error for error in errors),
            errors,
        )

    def test_cli_forwards_only_exact_secret_values_to_public_scans(self):
        config = SimpleNamespace(
            sensitive_values=(
                "provider-secret",
                "Sensitive Provider",
                "https://proxy.example/v1/responses",
            ),
            secret_values=("provider-secret",),
        )
        self.assertEqual(
            config.secret_values,
            cli._pipeline_secret_values(config),
        )

    def test_full_cli_applies_typed_targeted_invalidations(self):
        pipeline = mock.Mock()

        cli._apply_full_invalidations(
            pipeline,
            [
                "main:1",
                "side-quest:105103",
                "side-story:S105103",
                "side-match:S105103",
            ],
        )

        pipeline.invalidate_main_storyline_cache.assert_called_once_with("1")
        pipeline.invalidate_side_quest_cache.assert_called_once_with(105103)
        pipeline.invalidate_side_story_cache.assert_called_once_with(
            "S105103"
        )
        pipeline.invalidate_side_match_cache.assert_called_once_with(
            "S105103"
        )

    def test_full_cli_rejects_untyped_or_unknown_invalidations(self):
        pipeline = mock.Mock()

        for invalidation in ("1", "storyline:1", "side-quest:not-a-number"):
            with self.subTest(invalidation=invalidation):
                with self.assertRaisesRegex(
                    RuntimeError,
                    "full cache invalidation requires",
                ):
                    cli._apply_full_invalidations(
                        pipeline,
                        [invalidation],
                    )


if __name__ == "__main__":
    unittest.main()
