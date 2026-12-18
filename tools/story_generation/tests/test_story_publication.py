from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tools import story_publication


def write_tree(path: Path, name: str, payload: str) -> None:
    path.mkdir(parents=True)
    (path / name).write_text(payload, encoding="utf-8")


def backup_payloads(root: Path) -> list[str]:
    payloads: list[str] = []
    for path in root.rglob("old.txt"):
        if "backup" in str(path.parent):
            payloads.append(path.read_text(encoding="utf-8"))
    return payloads


class StoryPublicationTests(unittest.TestCase):
    def test_atomic_promotion_never_deletes_foreign_predictable_backup(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "public"
            staging = root / "staging"
            foreign = root / f".public.backup-{os.getpid()}-0"
            write_tree(target, "old.txt", "old")
            write_tree(staging, "new.txt", "new")
            write_tree(foreign, "foreign.txt", "foreign")

            story_publication.atomic_promote_many(((staging, target),))

            self.assertEqual(
                "foreign",
                (foreign / "foreign.txt").read_text(encoding="utf-8"),
            )
            self.assertEqual(
                "new",
                (target / "new.txt").read_text(encoding="utf-8"),
            )

    def test_atomic_promotion_preflights_same_volume(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "public"
            staging = root / "staging"
            write_tree(target, "old.txt", "old")
            write_tree(staging, "new.txt", "new")
            real_stat = Path.stat
            staging_absolute = staging.absolute()
            target_parent_absolute = target.parent.absolute()

            def different_volume(path, *args, **kwargs):
                result = real_stat(path, *args, **kwargs)
                absolute = Path(path).absolute()
                device = result.st_dev
                if absolute == staging_absolute:
                    device = 101
                elif absolute == target_parent_absolute:
                    device = 202
                return SimpleNamespace(
                    st_mode=result.st_mode,
                    st_dev=device,
                    st_ino=result.st_ino,
                )

            with (
                patch.object(
                    Path,
                    "stat",
                    autospec=True,
                    side_effect=different_volume,
                ),
                self.assertRaisesRegex(
                    ValueError,
                    "same volume",
                ),
            ):
                story_publication.atomic_promote_many(
                    ((staging, target),)
                )

            self.assertEqual(
                "old",
                (target / "old.txt").read_text(encoding="utf-8"),
            )
            self.assertEqual(
                "new",
                (staging / "new.txt").read_text(encoding="utf-8"),
            )

    def test_atomic_rollback_never_removes_swapped_foreign_target(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "public"
            staging = root / "staging"
            displaced = root / "displaced-candidate"
            write_tree(target, "old.txt", "old")
            write_tree(staging, "new.txt", "new")

            def swap_target_then_fail():
                os.replace(target, displaced)
                write_tree(target, "foreign.txt", "foreign")
                raise ValueError("validation failed")

            with self.assertRaisesRegex(
                RuntimeError,
                "backup preserved",
            ):
                story_publication.atomic_promote_many(
                    ((staging, target),),
                    validate=swap_target_then_fail,
                )

            self.assertEqual(
                "foreign",
                (target / "foreign.txt").read_text(encoding="utf-8"),
            )
            self.assertIn("old", backup_payloads(root))

    def test_atomic_rollback_preserves_system_exception_objects(self):
        failures = (
            KeyboardInterrupt("stop"),
            MemoryError("memory"),
            SystemExit(23),
        )
        for original in failures:
            with (
                self.subTest(error=type(original).__name__),
                tempfile.TemporaryDirectory() as directory,
            ):
                root = Path(directory)
                target = root / "public"
                staging = root / "staging"
                write_tree(target, "old.txt", "old")
                write_tree(staging, "new.txt", "new")
                real_replace = os.replace

                def fail_rollback(source, destination):
                    if (
                        Path(source).absolute() == target.absolute()
                        and Path(destination).absolute()
                        == staging.absolute()
                    ):
                        raise OSError("rollback failed")
                    return real_replace(source, destination)

                with (
                    self.assertRaises(type(original)) as caught,
                ):
                    story_publication.atomic_promote_many(
                        ((staging, target),),
                        validate=lambda: (_ for _ in ()).throw(
                            original
                        ),
                        replace=fail_rollback,
                    )

                self.assertIs(original, caught.exception)
                self.assertTrue(
                    any(
                        "rollback" in note
                        for note in getattr(original, "__notes__", ())
                    )
                )
                self.assertIn("old", backup_payloads(root))

    def test_atomic_rollback_reports_controlled_backup_preserved_status(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "public"
            staging = root / "staging"
            write_tree(target, "old.txt", "old")
            write_tree(staging, "new.txt", "new")
            real_replace = os.replace

            def fail_rollback(source, destination):
                if (
                    Path(source).absolute() == target.absolute()
                    and Path(destination).absolute()
                    == staging.absolute()
                ):
                    raise OSError("rollback failed")
                return real_replace(source, destination)

            with self.assertRaisesRegex(
                RuntimeError,
                "backup preserved",
            ):
                story_publication.atomic_promote_many(
                    ((staging, target),),
                    validate=lambda: (_ for _ in ()).throw(
                        ValueError("validation failed")
                    ),
                    replace=fail_rollback,
                )

            self.assertIn("old", backup_payloads(root))

    def test_video_rollback_preserves_system_exception_objects(self):
        failures = (
            KeyboardInterrupt("stop"),
            MemoryError("memory"),
            SystemExit(23),
        )
        for original in failures:
            with (
                self.subTest(error=type(original).__name__),
                tempfile.TemporaryDirectory() as directory,
            ):
                root = Path(directory)
                story_data = root / "story-data"
                candidate = root / "candidate-video"
                write_tree(story_data / "video", "old.txt", "old")
                write_tree(candidate, "new.txt", "new")
                manifest = story_data / "manifest.json"
                original_payload = b'{"schemaVersion":2}\n'
                manifest.write_bytes(original_payload)
                real_rmtree = story_publication.shutil.rmtree
                real_replace = story_publication.os.replace

                def fail_video_rollback(path, *args, **kwargs):
                    if Path(path).absolute() == (
                        story_data / "video"
                    ).absolute():
                        raise OSError("rollback failed")
                    return real_rmtree(path, *args, **kwargs)

                def fail_video_rollback_move(source, destination):
                    if (
                        Path(source).absolute()
                        == (story_data / "video").absolute()
                        and Path(destination).absolute()
                        == candidate.absolute()
                    ):
                        raise OSError("rollback failed")
                    return real_replace(source, destination)

                with (
                    patch.object(
                        story_publication.shutil,
                        "rmtree",
                        side_effect=fail_video_rollback,
                    ),
                    patch.object(
                        story_publication.os,
                        "replace",
                        side_effect=fail_video_rollback_move,
                    ),
                    self.assertRaises(type(original)) as caught,
                ):
                    story_publication.promote_video_tree_with_root_commit(
                        candidate_video=candidate,
                        story_data=story_data,
                        original_root_payload=original_payload,
                        updated_root_payload=b'{"schemaVersion":2,"video":{}}\n',
                        commit_root=lambda _payload: (_ for _ in ()).throw(
                            original
                        ),
                    )

                self.assertIs(original, caught.exception)
                self.assertTrue(
                    any(
                        "rollback" in note
                        for note in getattr(original, "__notes__", ())
                    )
                )
                self.assertIn("old", backup_payloads(story_data))

    def test_video_rollback_never_removes_swapped_foreign_target(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            story_data = root / "story-data"
            candidate = root / "candidate-video"
            target = story_data / "video"
            displaced = root / "displaced-video"
            write_tree(target, "old.txt", "old")
            write_tree(candidate, "new.txt", "new")
            manifest = story_data / "manifest.json"
            original_payload = b'{"schemaVersion":2}\n'
            manifest.write_bytes(original_payload)

            def swap_target_then_fail(_payload):
                os.replace(target, displaced)
                write_tree(target, "foreign.txt", "foreign")
                raise ValueError("root commit failed")

            with self.assertRaisesRegex(
                RuntimeError,
                "backup preserved",
            ):
                story_publication.promote_video_tree_with_root_commit(
                    candidate_video=candidate,
                    story_data=story_data,
                    original_root_payload=original_payload,
                    updated_root_payload=b'{"schemaVersion":2,"video":{}}\n',
                    commit_root=swap_target_then_fail,
                )

            self.assertEqual(
                "foreign",
                (target / "foreign.txt").read_text(encoding="utf-8"),
            )
            self.assertIn("old", backup_payloads(story_data))


if __name__ == "__main__":
    unittest.main()
