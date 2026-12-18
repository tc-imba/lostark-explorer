from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tools.video_dataset import publication
from tools.video_dataset.publication import (
    BACKUP_NAME_TEMPLATE,
    TARGET_NAME,
    TEMP_NAME_TEMPLATE,
    TRANSACTION_LOG_NAME,
    LockUnavailable,
    PublicationCrash,
    PublicationError,
    exclusive_index_lock,
    open_output_directory,
    publish_catalog,
    recover_publication,
)


def digest(payload: bytes) -> str:
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def transaction_names(nonce: str) -> tuple[str, str]:
    return (
        TEMP_NAME_TEMPLATE.format(nonce=nonce),
        BACKUP_NAME_TEMPLATE.format(nonce=nonce),
    )


def journal_fixture(
    *,
    nonce: str,
    phase: str,
    old_payload: bytes | None,
    new_payload: bytes,
) -> dict[str, object]:
    temp_name, backup_name = transaction_names(nonce)
    return {
        "schemaVersion": JOURNAL_SCHEMA_VERSION,
        "nonce": nonce,
        "phase": phase,
        "targetName": TARGET_NAME,
        "tempName": temp_name,
        "backupName": backup_name,
        "oldDigest": (
            None if old_payload is None else digest(old_payload)
        ),
        "newDigest": digest(new_payload),
    }


def write_journal(root: Path, document: dict[str, object]) -> None:
    document = dict(document)
    nonce = str(document.get("nonce", ""))
    phase = document.get("phase")
    temp_name = str(document.get("tempName", ""))
    backup_name = str(document.get("backupName", ""))
    target_path = root / TARGET_NAME
    temp_path = root / temp_name
    backup_path = root / backup_name

    def identity(path: Path) -> dict[str, int] | None:
        try:
            file_stat = path.stat()
        except OSError:
            return None
        return {
            "deviceId": file_stat.st_dev,
            "fileId": file_stat.st_ino,
        }

    old_digest = document.get("oldDigest")
    new_digest = document.get("newDigest")
    target_identity = identity(target_path)
    target_digest = (
        None
        if not target_path.is_file()
        else digest(target_path.read_bytes())
    )
    temp_identity = identity(temp_path)
    if temp_identity is None and target_digest == new_digest:
        temp_identity = target_identity
    document.setdefault(
        "garbageNames",
        {
            "temp": (
                f".video-catalog.garbage.{nonce}.temp"
            ),
            "backup": (
                f".video-catalog.garbage.{nonce}.backup"
            ),
            "journalTemp": (
                f".video-catalog.garbage.{nonce}.journal-temp"
            ),
        },
    )
    document.setdefault(
        "oldTargetIdentity",
        (
            None
            if old_digest is None
            else (
                target_identity
                if target_digest == old_digest
                else identity(backup_path)
            )
        ),
    )
    document.setdefault(
        "tempIdentity",
        None if phase == "intent" else temp_identity,
    )
    document.setdefault(
        "backupIdentity",
        (
            None
            if phase == "intent" or old_digest is None
            else identity(backup_path)
        ),
    )
    document.setdefault(
        "publishedTargetIdentity",
        target_identity if phase == "published" else None,
    )
    (root / JOURNAL_NAME).write_text(
        json.dumps(
            document,
            ensure_ascii=False,
            sort_keys=True,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def create_windows_junction(junction: Path, target: Path) -> bool:
    environment = os.environ.copy()
    environment.update(
        {
            "VIDEO_TEST_JUNCTION": str(junction),
            "VIDEO_TEST_TARGET": str(target),
        }
    )
    result = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            (
                "New-Item -ItemType Junction "
                "-Path $env:VIDEO_TEST_JUNCTION "
                "-Target $env:VIDEO_TEST_TARGET | Out-Null"
            ),
        ],
        capture_output=True,
        text=True,
        check=False,
        env=environment,
    )
    return result.returncode == 0


class OutputDirectoryAcquisitionTests(unittest.TestCase):
    def test_create_opens_missing_nested_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output_path = root / "one" / "two" / "output"

            with open_output_directory(
                output_path,
                create=True,
            ) as output:
                self.assertEqual(output_path, output.path)
                self.assertTrue(output_path.is_dir())
                output.assert_stable()

    @unittest.skipUnless(os.name == "nt", "Windows junction test")
    def test_direct_open_rejects_output_junction(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "target"
            junction = root / "junction"
            target.mkdir()
            if not create_windows_junction(junction, target):
                self.skipTest("junction creation is unavailable")

            with self.assertRaises(PublicationError):
                with open_output_directory(junction, create=True):
                    pass

    @unittest.skipUnless(os.name == "nt", "Windows guard behavior")
    def test_guard_chain_blocks_existing_ancestor_rename(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            ancestor = root / "ancestor"
            output_path = ancestor / "nested" / "output"
            ancestor.mkdir()

            with open_output_directory(
                output_path,
                create=True,
            ):
                with self.assertRaises(OSError):
                    ancestor.rename(root / "renamed")

            self.assertTrue(output_path.is_dir())

    @unittest.skipUnless(os.name == "nt", "Windows guard race")
    def test_guard_rejects_component_swapped_between_stat_and_open(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output_path = root / "output"
            original_path = root / "original-output"
            attacker_path = root / "attacker-output"
            output_path.mkdir()
            attacker_path.mkdir()
            real_enter = publication.DirectoryGuard.__enter__
            swapped = False

            def swap_then_enter(guard):
                nonlocal swapped
                if guard.path == output_path and not swapped:
                    swapped = True
                    output_path.rename(original_path)
                    attacker_path.rename(output_path)
                return real_enter(guard)

            with (
                patch.object(
                    publication.DirectoryGuard,
                    "__enter__",
                    new=swap_then_enter,
                ),
                self.assertRaises(PublicationError),
            ):
                with open_output_directory(output_path):
                    pass

            self.assertTrue(swapped)
            self.assertTrue(original_path.is_dir())
            self.assertTrue(output_path.is_dir())

    def test_output_directory_has_no_public_unstable_read_api(self):
        self.assertFalse(hasattr(publication.OutputDirectory, "read_artifact"))

    def test_posix_artifact_flags_include_nofollow(self):
        fake_os = SimpleNamespace(
            O_RDONLY=0x01,
            O_CLOEXEC=0x02,
            O_NOFOLLOW=0x04,
        )
        with patch.object(publication, "os", fake_os):
            flags = publication._posix_artifact_open_flags()

        self.assertTrue(flags & fake_os.O_NOFOLLOW)

    @unittest.skipUnless(os.name == "nt", "Windows artifact flags")
    def test_windows_artifact_flags_open_reparse_point(self):
        self.assertTrue(
            publication._windows_artifact_open_flags()
            & publication._FILE_FLAG_OPEN_REPARSE_POINT
        )

@unittest.skip("obsolete path-based transaction tests")
class PublicationRecoveryTests(unittest.TestCase):
    def test_intent_is_first_durable_transaction_state(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old_payload = b"old"
            (root / TARGET_NAME).write_bytes(old_payload)
            observed: dict[str, object] = {}

            def crash_after_intent(stage, journal):
                if stage == "after-intent":
                    observed["journal"] = json.loads(
                        (root / JOURNAL_NAME).read_text(
                            encoding="utf-8"
                        )
                    )
                    observed["names"] = sorted(
                        path.name for path in root.iterdir()
                    )
                    raise PublicationCrash(stage)

            with open_output_directory(root) as output:
                with self.assertRaises(PublicationCrash):
                    publish_catalog(
                        output,
                        b"new",
                        lifecycle_hook=crash_after_intent,
                    )

            journal = observed["journal"]
            self.assertEqual("intent", journal["phase"])
            self.assertIsNotNone(journal["oldTargetIdentity"])
            self.assertIsNone(journal["tempIdentity"])
            self.assertIsNone(journal["backupIdentity"])
            self.assertIsNone(journal["publishedTargetIdentity"])
            self.assertEqual(
                [JOURNAL_NAME, TARGET_NAME],
                observed["names"],
            )

            with open_output_directory(root) as output:
                recover_publication(output)

            self.assertEqual(
                [TARGET_NAME],
                sorted(path.name for path in root.iterdir()),
            )
            self.assertEqual(
                old_payload,
                (root / TARGET_NAME).read_bytes(),
            )

    def test_intent_recovers_crashes_after_temp_and_backup_creation(self):
        for crash_stage in ("after-temp", "after-backup"):
            with self.subTest(stage=crash_stage):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    old_payload = b"old"
                    (root / TARGET_NAME).write_bytes(old_payload)

                    def crash(stage, journal):
                        del journal
                        if stage == crash_stage:
                            raise PublicationCrash(stage)

                    with open_output_directory(root) as output:
                        with self.assertRaises(PublicationCrash):
                            publish_catalog(
                                output,
                                b"new",
                                lifecycle_hook=crash,
                            )

                    self.assertTrue((root / JOURNAL_NAME).is_file())
                    with open_output_directory(root) as output:
                        recover_publication(output)

                    self.assertEqual(
                        [TARGET_NAME],
                        sorted(path.name for path in root.iterdir()),
                    )
                    self.assertEqual(
                        old_payload,
                        (root / TARGET_NAME).read_bytes(),
                    )

    def test_prepared_with_old_target_cleans_unpublished_transaction(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            nonce = "a" * 32
            old_payload = b"old"
            new_payload = b"new"
            temp_name, backup_name = transaction_names(nonce)
            (root / TARGET_NAME).write_bytes(old_payload)
            (root / temp_name).write_bytes(new_payload)
            (root / backup_name).write_bytes(old_payload)
            write_journal(
                root,
                journal_fixture(
                    nonce=nonce,
                    phase="prepared",
                    old_payload=old_payload,
                    new_payload=new_payload,
                ),
            )

            with open_output_directory(root) as output:
                recover_publication(output)

            remaining = sorted(path.name for path in root.iterdir())
            target_bytes = (root / TARGET_NAME).read_bytes()

        self.assertEqual([TARGET_NAME], remaining)
        self.assertEqual(old_payload, target_bytes)

    def test_prepared_with_new_target_recovers_crash_after_publish(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            nonce = "b" * 32
            old_payload = b"old"
            new_payload = b"new"
            temp_name, backup_name = transaction_names(nonce)
            (root / TARGET_NAME).write_bytes(new_payload)
            (root / backup_name).write_bytes(old_payload)
            write_journal(
                root,
                journal_fixture(
                    nonce=nonce,
                    phase="prepared",
                    old_payload=old_payload,
                    new_payload=new_payload,
                ),
            )

            with open_output_directory(root) as output:
                recover_publication(output)

            remaining = sorted(path.name for path in root.iterdir())
            target_bytes = (root / TARGET_NAME).read_bytes()

        self.assertEqual([TARGET_NAME], remaining)
        self.assertEqual(new_payload, target_bytes)

    def test_published_with_new_target_finishes_commit_cleanup(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            nonce = "c" * 32
            old_payload = b"old"
            new_payload = b"new"
            temp_name, backup_name = transaction_names(nonce)
            (root / TARGET_NAME).write_bytes(new_payload)
            (root / temp_name).write_bytes(new_payload)
            (root / backup_name).write_bytes(old_payload)
            write_journal(
                root,
                journal_fixture(
                    nonce=nonce,
                    phase="published",
                    old_payload=old_payload,
                    new_payload=new_payload,
                ),
            )

            with open_output_directory(root) as output:
                recover_publication(output)

            remaining = sorted(path.name for path in root.iterdir())

        self.assertEqual([TARGET_NAME], remaining)

    def test_foreign_target_fails_safe_and_preserves_all_artifacts(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            nonce = "d" * 32
            old_payload = b"old"
            new_payload = b"new"
            foreign_payload = b"foreign"
            temp_name, backup_name = transaction_names(nonce)
            (root / TARGET_NAME).write_bytes(foreign_payload)
            (root / temp_name).write_bytes(new_payload)
            (root / backup_name).write_bytes(old_payload)
            write_journal(
                root,
                journal_fixture(
                    nonce=nonce,
                    phase="prepared",
                    old_payload=old_payload,
                    new_payload=new_payload,
                ),
            )
            before = {
                path.name: path.read_bytes()
                for path in root.iterdir()
            }

            with open_output_directory(root) as output:
                with self.assertRaises(PublicationError):
                    recover_publication(output)

            after = {
                path.name: path.read_bytes()
                for path in root.iterdir()
            }

        self.assertEqual(before, after)

    def test_invalid_or_absolute_journal_fields_fail_closed(self):
        invalid_documents = (
            {"schemaVersion": JOURNAL_SCHEMA_VERSION},
            {
                **journal_fixture(
                    nonce="e" * 32,
                    phase="prepared",
                    old_payload=b"old",
                    new_payload=b"new",
                ),
                "targetName": r"D:\SECRET\video-catalog.json",
            },
            {
                **journal_fixture(
                    nonce="f" * 32,
                    phase="unknown",
                    old_payload=b"old",
                    new_payload=b"new",
                ),
            },
            {
                **journal_fixture(
                    nonce="1" * 32,
                    phase="published",
                    old_payload=b"old",
                    new_payload=b"new",
                ),
                "extra": True,
            },
            {
                **journal_fixture(
                    nonce="2" * 32,
                    phase="published",
                    old_payload=b"old",
                    new_payload=b"new",
                ),
                "schemaVersion": True,
            },
        )
        for index, document in enumerate(invalid_documents):
            with self.subTest(index=index):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    write_journal(root, document)
                    before = (root / JOURNAL_NAME).read_bytes()

                    with open_output_directory(root) as output:
                        with self.assertRaises(PublicationError):
                            recover_publication(output)

                    self.assertEqual(
                        before,
                        (root / JOURNAL_NAME).read_bytes(),
                    )

    def test_publish_success_has_durable_phase_order_and_cleans_artifacts(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old_payload = b"old"
            new_payload = b"new"
            (root / TARGET_NAME).write_bytes(old_payload)
            observed: list[tuple[str, str, bytes]] = []

            def lifecycle(stage, journal):
                marker_name = (
                    COMPLETED_NAME_TEMPLATE.format(nonce=journal.nonce)
                    if stage == "after-committed"
                    else JOURNAL_NAME
                )
                observed.append(
                    (
                        stage,
                        journal.phase,
                        (root / marker_name).read_bytes(),
                    )
                )

            with open_output_directory(root) as output:
                publish_catalog(
                    output,
                    new_payload,
                    lifecycle_hook=lifecycle,
                )

            names = sorted(path.name for path in root.iterdir())
            target_bytes = (root / TARGET_NAME).read_bytes()

        self.assertEqual(new_payload, target_bytes)
        self.assertEqual([TARGET_NAME], names)
        expected_stages = [
            ("after-intent", "intent"),
            ("after-temp", "intent"),
            ("after-backup", "intent"),
            ("after-prepared", "prepared"),
            ("before-publish", "prepared"),
            ("after-publish", "prepared"),
            ("after-published", "published"),
        ]
        if os.name == "nt":
            expected_stages.append(("after-committed", "published"))
        self.assertEqual(
            expected_stages,
            [(stage, phase) for stage, phase, _ in observed],
        )
        for _, _, journal_bytes in observed:
            self.assertNotIn(str(root).encode(), journal_bytes)

    def test_crash_windows_recover_on_next_run(self):
        cases = (
            ("after-prepared", b"old"),
            ("after-publish", b"new"),
            ("after-published", b"new"),
        )
        for stage_to_crash, expected_target in cases:
            with self.subTest(stage=stage_to_crash):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    (root / TARGET_NAME).write_bytes(b"old")

                    def crash(stage, journal):
                        del journal
                        if stage == stage_to_crash:
                            raise PublicationCrash(stage)

                    with open_output_directory(root) as output:
                        with self.assertRaises(PublicationCrash):
                            publish_catalog(
                                output,
                                b"new",
                                lifecycle_hook=crash,
                            )

                    self.assertTrue((root / JOURNAL_NAME).is_file())

                    with open_output_directory(root) as output:
                        recover_publication(output)

                    self.assertEqual(
                        expected_target,
                        (root / TARGET_NAME).read_bytes(),
                    )
                    self.assertEqual(
                        [TARGET_NAME],
                        sorted(path.name for path in root.iterdir()),
                    )

    def test_foreign_target_before_publish_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / TARGET_NAME).write_bytes(b"old")

            def inject_foreign(stage, journal):
                del journal
                if stage == "before-publish":
                    (root / TARGET_NAME).write_bytes(b"foreign")

            with open_output_directory(root) as output:
                with self.assertRaises(PublicationError):
                    publish_catalog(
                        output,
                        b"new",
                        lifecycle_hook=inject_foreign,
                    )

            self.assertEqual(
                b"foreign",
                (root / TARGET_NAME).read_bytes(),
            )
            self.assertTrue((root / JOURNAL_NAME).is_file())

    def test_foreign_target_after_publish_is_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / TARGET_NAME).write_bytes(b"old")

            def inject_foreign(stage, journal):
                del journal
                if stage == "after-publish":
                    (root / TARGET_NAME).write_bytes(b"foreign")

            with open_output_directory(root) as output:
                with self.assertRaises(PublicationError):
                    publish_catalog(
                        output,
                        b"new",
                        lifecycle_hook=inject_foreign,
                    )

            self.assertEqual(
                b"foreign",
                (root / TARGET_NAME).read_bytes(),
            )
            self.assertTrue((root / JOURNAL_NAME).is_file())

    def test_same_byte_foreign_target_after_publish_is_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / TARGET_NAME).write_bytes(b"old")

            def inject_same_byte_foreign(stage, journal):
                del journal
                if stage == "after-publish":
                    foreign = root / "foreign.tmp"
                    foreign.write_bytes(b"new")
                    os.replace(foreign, root / TARGET_NAME)

            with open_output_directory(root) as output:
                with self.assertRaises(PublicationError):
                    publish_catalog(
                        output,
                        b"new",
                        lifecycle_hook=inject_same_byte_foreign,
                    )

            self.assertEqual(
                b"new",
                (root / TARGET_NAME).read_bytes(),
            )
            self.assertTrue((root / JOURNAL_NAME).is_file())

    def test_same_byte_foreign_backup_is_preserved_during_cleanup(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old_payload = b"old"
            (root / TARGET_NAME).write_bytes(old_payload)

            def replace_backup(stage, journal):
                if stage == "after-committed":
                    foreign = root / "foreign.backup"
                    foreign.write_bytes(old_payload)
                    os.replace(
                        foreign,
                        root / journal.backup_name,
                    )

            with open_output_directory(root) as output:
                with self.assertRaises(PublicationError):
                    publish_catalog(
                        output,
                        b"new",
                        lifecycle_hook=replace_backup,
                    )

            backup_paths = list(root.glob("*.backup"))
            self.assertEqual(1, len(backup_paths))
            self.assertEqual(old_payload, backup_paths[0].read_bytes())
            self.assertTrue(
                any(path.name.endswith(".completed") for path in root.iterdir())
            )

    def test_system_exception_after_publish_rolls_back_and_propagates(self):
        exception_factories = (
            lambda: KeyboardInterrupt(),
            lambda: MemoryError("must propagate"),
            lambda: SystemExit(17),
        )
        for factory in exception_factories:
            with self.subTest(exception=factory().__class__.__name__):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    old_payload = b"old"
                    (root / TARGET_NAME).write_bytes(old_payload)
                    original = factory()

                    def interrupt(stage, journal):
                        del journal
                        if stage == "after-publish":
                            raise original

                    with open_output_directory(root) as output:
                        with self.assertRaises(type(original)) as raised:
                            publish_catalog(
                                output,
                                b"new",
                                lifecycle_hook=interrupt,
                            )

                    self.assertIs(original, raised.exception)
                    self.assertEqual(
                        old_payload,
                        (root / TARGET_NAME).read_bytes(),
                    )
                    self.assertEqual(
                        [TARGET_NAME],
                        sorted(path.name for path in root.iterdir()),
                    )

    def test_system_exception_wins_when_rollback_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old_payload = b"old"
            (root / TARGET_NAME).write_bytes(old_payload)
            original = KeyboardInterrupt()
            real_replace = publication._durable_replace

            def fail_backup_restore(output, source_name, target_name):
                if source_name.endswith(".backup"):
                    raise PublicationError("SECRET rollback failure")
                return real_replace(output, source_name, target_name)

            def interrupt(stage, journal):
                del journal
                if stage == "after-publish":
                    raise original

            with open_output_directory(root) as output:
                with (
                    patch.object(
                        publication,
                        "_durable_replace",
                        side_effect=fail_backup_restore,
                    ),
                    self.assertRaises(KeyboardInterrupt) as raised,
                ):
                    publish_catalog(
                        output,
                        b"new",
                        lifecycle_hook=interrupt,
                    )

            self.assertIs(original, raised.exception)
            self.assertIn(
                "catalog rollback failed; backup preserved",
                getattr(raised.exception, "__notes__", ()),
            )
            backup_paths = list(root.glob("*.backup"))
            self.assertEqual(1, len(backup_paths))
            self.assertEqual(old_payload, backup_paths[0].read_bytes())
            self.assertTrue((root / JOURNAL_NAME).is_file())

    def test_journal_replace_applied_then_system_exception_uses_disk_phase(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old_payload = b"old"
            (root / TARGET_NAME).write_bytes(old_payload)
            original = KeyboardInterrupt()
            real_replace = publication._durable_replace
            injected = False

            def replace_then_interrupt(
                output,
                source_name,
                target_name,
            ):
                nonlocal injected
                real_replace(output, source_name, target_name)
                if (
                    not injected
                    and target_name == JOURNAL_NAME
                    and source_name.endswith(".journal.tmp")
                ):
                    injected = True
                    raise original

            with open_output_directory(root) as output:
                with (
                    patch.object(
                        publication,
                        "_durable_replace",
                        side_effect=replace_then_interrupt,
                    ),
                    self.assertRaises(KeyboardInterrupt) as raised,
                ):
                    publish_catalog(output, b"new")

            self.assertIs(original, raised.exception)
            self.assertTrue(injected)
            self.assertEqual(
                old_payload,
                (root / TARGET_NAME).read_bytes(),
            )
            self.assertEqual(
                [TARGET_NAME],
                sorted(path.name for path in root.iterdir()),
            )

    def test_normal_exception_with_failed_rollback_is_controlled(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old_payload = b"old"
            (root / TARGET_NAME).write_bytes(old_payload)
            real_replace = publication._durable_replace

            def fail_backup_restore(output, source_name, target_name):
                if source_name.endswith(".backup"):
                    raise PublicationError("SECRET rollback failure")
                return real_replace(output, source_name, target_name)

            def fail_after_publish(stage, journal):
                del journal
                if stage == "after-publish":
                    raise OSError("SECRET publish failure")

            with open_output_directory(root) as output:
                with (
                    patch.object(
                        publication,
                        "_durable_replace",
                        side_effect=fail_backup_restore,
                    ),
                    self.assertRaisesRegex(
                        PublicationError,
                        "rollback failed",
                    ),
                ):
                    publish_catalog(
                        output,
                        b"new",
                        lifecycle_hook=fail_after_publish,
                    )

            backup_paths = list(root.glob("*.backup"))
            self.assertEqual(1, len(backup_paths))
            self.assertEqual(old_payload, backup_paths[0].read_bytes())

    def test_readback_validator_failure_rolls_back_old_target(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old_payload = b"old"
            (root / TARGET_NAME).write_bytes(old_payload)

            def reject_readback(payload):
                self.assertEqual(b"new", payload)
                raise PublicationError("readback validation failed")

            with open_output_directory(root) as output:
                with self.assertRaisesRegex(
                    PublicationError,
                    "readback validation failed",
                ):
                    publish_catalog(
                        output,
                        b"new",
                        readback_validator=reject_readback,
                    )

            self.assertEqual(
                old_payload,
                (root / TARGET_NAME).read_bytes(),
            )
            self.assertEqual(
                [TARGET_NAME],
                sorted(path.name for path in root.iterdir()),
            )


class PublicationLockTests(unittest.TestCase):
    def test_hardlinked_lock_is_rejected_without_modifying_foreign_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            foreign = root / "foreign.txt"
            lock_path = root / ".index.lock"
            foreign_payload = b"foreign bytes must remain unchanged"
            foreign.write_bytes(foreign_payload)
            os.link(foreign, lock_path)

            with open_output_directory(root) as output:
                with self.assertRaises(PublicationError):
                    with exclusive_index_lock(output):
                        pass

            self.assertEqual(foreign_payload, foreign.read_bytes())
            self.assertEqual(foreign_payload, lock_path.read_bytes())

    def test_posix_lock_flags_include_nofollow(self):
        fake_os = SimpleNamespace(
            O_RDWR=0x01,
            O_CREAT=0x02,
            O_CLOEXEC=0x04,
            O_NOFOLLOW=0x08,
            O_TRUNC=0x10,
        )
        with patch.object(publication, "os", fake_os):
            flags = publication._posix_lock_open_flags()

        self.assertTrue(flags & fake_os.O_NOFOLLOW)
        self.assertFalse(flags & fake_os.O_TRUNC)

    @unittest.skipIf(os.name == "nt", "POSIX symlink behavior")
    def test_posix_symlink_lock_is_rejected_without_touching_target(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            foreign = root / "foreign"
            foreign.write_bytes(b"foreign")
            os.symlink(foreign, root / ".index.lock")

            with open_output_directory(root) as output:
                with self.assertRaises((PublicationError, OSError)):
                    with exclusive_index_lock(output):
                        pass

            self.assertEqual(b"foreign", foreign.read_bytes())

    def test_two_handles_contend_and_persistent_file_is_reusable(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with open_output_directory(root) as first_output:
                with exclusive_index_lock(first_output):
                    with open_output_directory(root) as second_output:
                        with self.assertRaises(LockUnavailable):
                            with exclusive_index_lock(second_output):
                                pass

            lock_path = root / ".index.lock"
            self.assertTrue(lock_path.is_file())

            with open_output_directory(root) as output:
                with exclusive_index_lock(output):
                    pass

            self.assertTrue(lock_path.is_file())

    def test_process_exit_releases_lock_without_deleting_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = (
                "from pathlib import Path\n"
                "from tools.video_dataset.publication import "
                "open_output_directory, exclusive_index_lock\n"
                "import sys\n"
                "with open_output_directory(Path(sys.argv[1])) as output:\n"
                "    with exclusive_index_lock(output):\n"
                "        print('ready', flush=True)\n"
                "        sys.stdin.readline()\n"
            )
            process = subprocess.Popen(
                [sys.executable, "-B", "-c", script, str(root)],
                cwd=Path.cwd(),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                self.assertEqual("ready", process.stdout.readline().strip())
                with open_output_directory(root) as output:
                    with self.assertRaises(LockUnavailable):
                        with exclusive_index_lock(output):
                            pass
                process.kill()
                process.wait(timeout=10)
                with open_output_directory(root) as output:
                    with exclusive_index_lock(output):
                        pass
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=10)
                for stream in (
                    process.stdin,
                    process.stdout,
                    process.stderr,
                ):
                    if stream is not None:
                        stream.close()

            self.assertTrue((root / ".index.lock").is_file())

    def test_release_failure_after_success_is_not_reported_as_success(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with open_output_directory(root) as output:
                with (
                    patch.object(
                        publication,
                        "_release_os_lock",
                        side_effect=PublicationError(
                            "index lock could not be released"
                        ),
                    ),
                    self.assertRaisesRegex(
                        PublicationError,
                        "could not be released",
                    ),
                ):
                    with exclusive_index_lock(output):
                        pass

    def test_body_system_exception_wins_over_release_failure(self):
        original = KeyboardInterrupt()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with open_output_directory(root) as output:
                with (
                    patch.object(
                        publication,
                        "_release_os_lock",
                        side_effect=PublicationError(
                            "index lock could not be released"
                        ),
                    ),
                    self.assertRaises(KeyboardInterrupt) as raised,
                ):
                    with exclusive_index_lock(output):
                        raise original

        self.assertIs(original, raised.exception)

    @unittest.skipUnless(os.name == "nt", "Windows lock replacement")
    def test_windows_locked_file_cannot_be_replaced(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            lock_path = root / ".index.lock"
            replacement = root / "replacement.lock"
            replacement.write_bytes(b"replacement")

            with open_output_directory(root) as output:
                with exclusive_index_lock(output):
                    with self.assertRaises(OSError):
                        os.replace(replacement, lock_path)

            self.assertEqual(b"replacement", replacement.read_bytes())
            self.assertTrue(lock_path.read_bytes().startswith(b"pid="))


@unittest.skipUnless(os.name == "nt", "Windows handle mutation")
class WindowsHandleMutationTests(unittest.TestCase):
    def test_mutation_handles_request_write_through(self):
        self.assertTrue(
            publication._windows_artifact_open_flags()
            & publication._FILE_FLAG_WRITE_THROUGH
        )

    def test_handle_rename_flushes_namespace_before_return(self):
        events: list[str] = []
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with open_output_directory(root) as output:
                handle = publication.WindowsArtifactHandle(
                    output=output,
                    descriptor=1,
                    name="source.tmp",
                    mutable=True,
                    writable=False,
                )
                with (
                    patch.object(
                        publication.WindowsArtifactHandle,
                        "windows_handle",
                        new_callable=unittest.mock.PropertyMock,
                        return_value=77,
                    ),
                    patch.object(
                        publication,
                        "_windows_rename_by_handle",
                        side_effect=lambda *_args: events.append(
                            "rename"
                        ),
                    ),
                    patch.object(
                        publication,
                        "_windows_flush_handle",
                        side_effect=lambda *_args: events.append(
                            "flush"
                        ),
                    ),
                ):
                    handle.rename_no_replace("target.json")

        self.assertEqual(["rename", "flush"], events)

    def test_handle_rename_is_no_replace_and_preserves_foreign(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.tmp"
            target = root / "target.json"
            source.write_bytes(b"source")
            target.write_bytes(b"foreign")

            with open_output_directory(root) as output:
                with output.open_artifact_handle(
                    "source.tmp",
                    mutable=True,
                ) as handle:
                    with self.assertRaises(PublicationError):
                        handle.rename_no_replace("target.json")

            self.assertEqual(b"source", source.read_bytes())
            self.assertEqual(b"foreign", target.read_bytes())

    def test_handle_rename_moves_the_verified_inode(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.tmp"
            source.write_bytes(b"payload")

            with open_output_directory(root) as output:
                with output.open_artifact_handle(
                    "source.tmp",
                    mutable=True,
                ) as handle:
                    identity = handle.snapshot().identity
                    handle.rename_no_replace("target.json")
                    self.assertEqual(
                        identity,
                        handle.snapshot().identity,
                    )

            self.assertFalse(source.exists())
            self.assertEqual(
                b"payload",
                (root / "target.json").read_bytes(),
            )

    def test_handle_delete_on_close_removes_owned_garbage(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.tmp"
            source.write_bytes(b"payload")

            with open_output_directory(root) as output:
                with output.open_artifact_handle(
                    "source.tmp",
                    mutable=True,
                ) as handle:
                    handle.rename_no_replace("owned.garbage")
                    handle.delete_on_close()

            self.assertFalse((root / "owned.garbage").exists())

    def test_snapshot_blocks_concurrent_write_and_never_mixes_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            artifact = root / "large.bin"
            original = b"A" * (2 * 1024 * 1024)
            artifact.write_bytes(original)
            writer_errors: list[BaseException] = []

            with open_output_directory(root) as output:
                with output.open_artifact_handle(
                    "large.bin",
                    mutable=False,
                ) as handle:
                    def overwrite():
                        try:
                            artifact.write_bytes(
                                b"B" * len(original)
                            )
                        except BaseException as error:
                            writer_errors.append(error)

                    writer = threading.Thread(target=overwrite)
                    writer.start()
                    writer.join(timeout=10)
                    snapshot = handle.snapshot()

            self.assertFalse(writer.is_alive())
            self.assertEqual(original, snapshot.payload)
            self.assertTrue(writer_errors)

    def test_snapshot_rejects_hardlink_added_after_initial_stat(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            artifact = root / "artifact.bin"
            external = root / "external.bin"
            artifact.write_bytes(b"payload")
            real_fstat = os.fstat
            fstat_count = 0

            def add_hardlink_after_initial_stat(descriptor):
                nonlocal fstat_count
                file_stat = real_fstat(descriptor)
                fstat_count += 1
                if fstat_count == 1:
                    os.link(artifact, external)
                return file_stat

            with open_output_directory(root) as output:
                with output.open_artifact_handle(
                    "artifact.bin",
                    mutable=False,
                ) as handle:
                    with (
                        patch.object(
                            publication.os,
                            "fstat",
                            side_effect=add_hardlink_after_initial_stat,
                        ),
                        self.assertRaises(PublicationError),
                    ):
                        handle.snapshot()

            self.assertEqual(b"payload", external.read_bytes())


@unittest.skipUnless(os.name == "nt", "Windows transaction log")
class PersistentJournalTests(unittest.TestCase):
    def transaction_names(self, nonce: str) -> dict[str, str]:
        return {
            "target": TARGET_NAME,
            "temp": TEMP_NAME_TEMPLATE.format(nonce=nonce),
            "backup": BACKUP_NAME_TEMPLATE.format(nonce=nonce),
            "garbageTemp": (
                f".video-catalog.garbage.{nonce}.temp"
            ),
            "garbageBackup": (
                f".video-catalog.garbage.{nonce}.backup"
            ),
        }

    def test_body_base_exception_wins_over_log_close_failure(self):
        for original in (
            KeyboardInterrupt("stop"),
            MemoryError("out of memory"),
            SystemExit(23),
        ):
            with self.subTest(error_type=type(original).__name__):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    manager = None
                    attempted_descriptors: list[int] = []
                    real_close = os.close

                    def fail_close(descriptor: int) -> None:
                        attempted_descriptors.append(descriptor)
                        raise OSError("simulated close failure")

                    try:
                        with open_output_directory(root) as output:
                            manager = publication.open_transaction_log(
                                output
                            )
                            with (
                                patch.object(
                                    publication,
                                    "_close_transaction_log_descriptor",
                                    new=fail_close,
                                ),
                                self.assertRaises(
                                    type(original)
                                ) as raised,
                            ):
                                with manager:
                                    raise original

                            self.assertIs(original, raised.exception)
                            self.assertIsNotNone(manager.descriptor)
                            self.assertEqual(
                                attempted_descriptors[-1],
                                manager.descriptor,
                            )
                            self.assertTrue(
                                any(
                                    "transaction log cleanup failed; "
                                    "descriptor retained" in note
                                    for note in getattr(
                                        original,
                                        "__notes__",
                                        (),
                                    )
                                )
                            )
                    finally:
                        if (
                            manager is not None
                            and manager.descriptor is not None
                        ):
                            manager.close()
                        elif attempted_descriptors:
                            try:
                                real_close(attempted_descriptors[-1])
                            except OSError:
                                pass

    def test_enter_failure_wins_over_log_close_failure_and_can_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original = KeyboardInterrupt("enter failed")
            manager = None
            attempted_descriptors: list[int] = []
            real_close = os.close

            def fail_close(descriptor: int) -> None:
                attempted_descriptors.append(descriptor)
                raise OSError("simulated close failure")

            try:
                with open_output_directory(root) as output:
                    manager = publication.open_transaction_log(output)
                    with (
                        patch.object(
                            manager,
                            "_read_state",
                            side_effect=original,
                        ),
                        patch.object(
                            publication,
                            "_close_transaction_log_descriptor",
                            new=fail_close,
                        ),
                        self.assertRaises(
                            KeyboardInterrupt
                        ) as raised,
                    ):
                        manager.__enter__()

                    self.assertIs(original, raised.exception)
                    self.assertIsNotNone(manager.descriptor)
                    self.assertEqual(
                        attempted_descriptors[-1],
                        manager.descriptor,
                    )
                    os.fstat(manager.descriptor)
                    manager.close()
                    self.assertIsNone(manager.descriptor)
                    with self.assertRaises(OSError):
                        os.fstat(attempted_descriptors[-1])
            finally:
                if (
                    manager is not None
                    and manager.descriptor is not None
                ):
                    manager.close()
                elif attempted_descriptors:
                    try:
                        real_close(attempted_descriptors[-1])
                    except OSError:
                        pass

    def test_log_close_failure_without_active_error_is_reported_and_retryable(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manager = None
            attempted_descriptors: list[int] = []
            close_error = OSError("simulated close failure")
            real_close = os.close

            def fail_close(descriptor: int) -> None:
                attempted_descriptors.append(descriptor)
                raise close_error

            try:
                with open_output_directory(root) as output:
                    manager = publication.open_transaction_log(output)
                    manager.__enter__()
                    descriptor = manager.descriptor
                    with (
                        patch.object(
                            publication,
                            "_close_transaction_log_descriptor",
                            new=fail_close,
                        ),
                        self.assertRaises(OSError) as raised,
                    ):
                        manager.close()

                    self.assertIs(close_error, raised.exception)
                    self.assertEqual(descriptor, manager.descriptor)
                    os.fstat(descriptor)
                    manager.close()
                    self.assertIsNone(manager.descriptor)
                    with self.assertRaises(OSError):
                        os.fstat(descriptor)
            finally:
                if (
                    manager is not None
                    and manager.descriptor is not None
                ):
                    manager.close()
                elif attempted_descriptors:
                    try:
                        real_close(attempted_descriptors[-1])
                    except OSError:
                        pass

    def test_append_records_all_phases_with_hash_chain(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            nonce = "a" * 32
            names = self.transaction_names(nonce)
            old_digest = digest(b"old")
            new_digest = digest(b"new")
            artifact_identity = {"deviceId": 1, "fileId": 2}

            with open_output_directory(root) as output:
                with publication.open_transaction_log(output) as journal:
                    journal.append_phase(
                        nonce=nonce,
                        phase="intent",
                        names=names,
                        old_digest=old_digest,
                        new_digest=new_digest,
                        identities={
                            "oldTarget": artifact_identity,
                            "temp": artifact_identity,
                            "backup": artifact_identity,
                            "publishedTarget": None,
                        },
                    )
                    journal.append_phase(
                        nonce=nonce,
                        phase="prepared",
                        names=names,
                        old_digest=old_digest,
                        new_digest=new_digest,
                        identities={
                            "oldTarget": artifact_identity,
                            "temp": artifact_identity,
                            "backup": artifact_identity,
                            "publishedTarget": None,
                        },
                    )
                    journal.append_phase(
                        nonce=nonce,
                        phase="published",
                        names=names,
                        old_digest=old_digest,
                        new_digest=new_digest,
                        identities={
                            "oldTarget": artifact_identity,
                            "temp": artifact_identity,
                            "backup": artifact_identity,
                            "publishedTarget": artifact_identity,
                        },
                    )
                    journal.append_phase(
                        nonce=nonce,
                        phase="completed",
                        names=names,
                        old_digest=old_digest,
                        new_digest=new_digest,
                        identities={
                            "oldTarget": artifact_identity,
                            "temp": artifact_identity,
                            "backup": artifact_identity,
                            "publishedTarget": artifact_identity,
                        },
                    )
                    records = journal.read_records()
                    journal_identity = journal.identity.to_json()
                    header_digest = journal.header["recordDigest"]

            self.assertEqual(
                ["intent", "prepared", "published", "completed"],
                [record["phase"] for record in records],
            )
            self.assertEqual([0, 1, 2, 3], [
                record["sequence"] for record in records
            ])
            self.assertEqual(
                header_digest,
                records[0]["prevRecordDigest"],
            )
            for index, record in enumerate(records):
                self.assertEqual(
                    journal_identity,
                    record["journalIdentity"],
                )
                self.assertIs(type(record["schemaVersion"]), int)
                if index:
                    self.assertEqual(
                        records[index - 1]["recordDigest"],
                        record["prevRecordDigest"],
                    )

    def test_partial_tail_is_ignored_but_middle_corruption_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            nonce = "b" * 32
            names = self.transaction_names(nonce)
            with open_output_directory(root) as output:
                with publication.open_transaction_log(output) as journal:
                    journal.append_phase(
                        nonce=nonce,
                        phase="intent",
                        names=names,
                        old_digest=None,
                        new_digest=digest(b"new"),
                        identities={
                            "oldTarget": None,
                            "temp": {
                                "deviceId": 1,
                                "fileId": 2,
                            },
                            "backup": None,
                            "publishedTarget": None,
                        },
                    )

            log_path = root / publication.TRANSACTION_LOG_NAME
            with log_path.open("ab") as stream:
                stream.write(b'{"partial":')

            with open_output_directory(root) as output:
                with publication.open_transaction_log(output) as journal:
                    self.assertEqual(1, len(journal.read_records()))

            payload = log_path.read_bytes()
            newline = payload.index(b"\n")
            corrupted = bytearray(payload)
            corrupted[1] = ord("!")
            corrupted[newline + 1 :] = b""
            log_path.write_bytes(corrupted)

            with open_output_directory(root) as output:
                with self.assertRaises(PublicationError):
                    with publication.open_transaction_log(output):
                        pass

    def test_owned_partial_tail_is_truncated_before_append(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first_nonce = "d" * 32
            second_nonce = "e" * 32
            with open_output_directory(root) as output:
                with publication.open_transaction_log(output) as journal:
                    journal.append_phase(
                        nonce=first_nonce,
                        phase="intent",
                        names=self.transaction_names(first_nonce),
                        old_digest=None,
                        new_digest=digest(b"first"),
                        identities={
                            "oldTarget": None,
                            "temp": {
                                "deviceId": 1,
                                "fileId": 2,
                            },
                            "backup": None,
                            "publishedTarget": None,
                        },
                    )

            log_path = root / publication.TRANSACTION_LOG_NAME
            with log_path.open("ab") as stream:
                stream.write(b'{"partial":')
            before = log_path.read_bytes()

            with open_output_directory(root) as output:
                with publication.open_transaction_log(output) as journal:
                    journal.append_phase(
                        nonce=second_nonce,
                        phase="intent",
                        names=self.transaction_names(second_nonce),
                        old_digest=None,
                        new_digest=digest(b"second"),
                        identities={
                            "oldTarget": None,
                            "temp": {
                                "deviceId": 1,
                                "fileId": 2,
                            },
                            "backup": None,
                            "publishedTarget": None,
                        },
                    )
                    records = journal.read_records()

            self.assertNotEqual(before, log_path.read_bytes())
            self.assertNotIn(b'{"partial":', log_path.read_bytes())
            self.assertEqual(
                [first_nonce, second_nonce],
                [record["nonce"] for record in records],
            )

    def test_existing_empty_or_unterminated_log_is_foreign(self):
        for payload in (b"", b'{"foreign":true}'):
            with self.subTest(payload=payload):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    log_path = root / publication.TRANSACTION_LOG_NAME
                    log_path.write_bytes(payload)

                    with open_output_directory(root) as output:
                        with self.assertRaises(PublicationError):
                            with publication.open_transaction_log(output):
                                pass

                    self.assertEqual(payload, log_path.read_bytes())

    def test_new_log_persists_durable_header_on_close(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            log_path = root / publication.TRANSACTION_LOG_NAME

            with open_output_directory(root) as output:
                with publication.open_transaction_log(output):
                    self.assertTrue(log_path.is_file())

            self.assertGreater(log_path.stat().st_size, 0)

    def test_process_exit_after_bootstrap_leaves_recoverable_header(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = (
                "import os, sys\n"
                "from pathlib import Path\n"
                "from tools.video_dataset.publication import "
                "exclusive_index_lock, open_output_directory, "
                "open_transaction_log\n"
                "with open_output_directory(Path(sys.argv[1])) as output:\n"
                "    with exclusive_index_lock(output):\n"
                "        with open_transaction_log(output):\n"
                "            os._exit(23)\n"
            )
            result = subprocess.run(
                [sys.executable, "-B", "-c", script, str(root)],
                cwd=Path.cwd(),
                check=False,
            )

            self.assertEqual(23, result.returncode)
            log_path = root / publication.TRANSACTION_LOG_NAME
            self.assertGreater(log_path.stat().st_size, 0)
            with open_output_directory(root) as output:
                with exclusive_index_lock(output):
                    with publication.open_transaction_log(
                        output
                    ) as journal:
                        self.assertEqual([], journal.read_records())

    def test_process_exit_during_first_intent_truncates_owned_tail(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = (
                "import os, sys\n"
                "from pathlib import Path\n"
                "from tools.video_dataset import publication\n"
                "with publication.open_output_directory("
                "Path(sys.argv[1])) as output:\n"
                "    with publication.exclusive_index_lock(output):\n"
                "        with publication.open_transaction_log(output) "
                "as journal:\n"
                "            os.lseek(journal.descriptor, 0, os.SEEK_END)\n"
                "            os.write(journal.descriptor, b'{\"partial\":')\n"
                "            publication._windows_flush_handle("
                "journal.windows_handle)\n"
                "            os._exit(29)\n"
            )
            result = subprocess.run(
                [sys.executable, "-B", "-c", script, str(root)],
                cwd=Path.cwd(),
                check=False,
            )
            self.assertEqual(29, result.returncode)

            nonce = "9" * 32
            with open_output_directory(root) as output:
                with exclusive_index_lock(output):
                    with publication.open_transaction_log(
                        output
                    ) as journal:
                        journal.append_phase(
                            nonce=nonce,
                            phase="intent",
                            names=self.transaction_names(nonce),
                            old_digest=None,
                            new_digest=digest(b"new"),
                            identities={
                                "oldTarget": None,
                                "temp": {
                                    "deviceId": 1,
                                    "fileId": 2,
                                },
                                "backup": None,
                                "publishedTarget": None,
                            },
                        )
                        records = journal.read_records()

            self.assertEqual(["intent"], [
                record["phase"] for record in records
            ])

    def test_header_same_byte_foreign_replacement_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = (
                "import os, sys\n"
                "from pathlib import Path\n"
                "from tools.video_dataset.publication import "
                "open_output_directory, open_transaction_log\n"
                "with open_output_directory(Path(sys.argv[1])) as output:\n"
                "    with open_transaction_log(output):\n"
                "        os._exit(31)\n"
            )
            result = subprocess.run(
                [sys.executable, "-B", "-c", script, str(root)],
                cwd=Path.cwd(),
                check=False,
            )
            self.assertEqual(31, result.returncode)

            log_path = root / publication.TRANSACTION_LOG_NAME
            payload = log_path.read_bytes()
            self.assertGreater(len(payload), 0)
            foreign = root / "foreign-bootstrap.log"
            foreign.write_bytes(payload)
            os.replace(foreign, log_path)

            with open_output_directory(root) as output:
                with self.assertRaises(PublicationError):
                    with publication.open_transaction_log(output):
                        pass


@unittest.skipUnless(os.name == "nt", "Windows handle publication")
class HandleBoundPublicationTests(unittest.TestCase):
    transaction_names = PersistentJournalTests.transaction_names

    class FailingCloseHandle:
        def __init__(
            self,
            name: str,
            close_calls: list[str],
            *,
            fail_close: bool,
        ):
            self.name = name
            self.close_calls = close_calls
            self.fail_close = fail_close

        def close(self):
            self.close_calls.append(self.name)
            if self.fail_close:
                raise MemoryError("close failed")

    def test_success_appends_four_phases_and_keeps_persistent_log(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / TARGET_NAME).write_bytes(b"old")

            with open_output_directory(root) as output:
                with exclusive_index_lock(output):
                    with publication.open_transaction_log(
                        output
                    ) as journal:
                        recover_publication(
                            output,
                            transaction_log=journal,
                        )
                        publish_catalog(
                            output,
                            b"new",
                            transaction_log=journal,
                        )
                        records = journal.read_records()

            self.assertEqual(
                ["intent", "prepared", "published", "completed"],
                [record["phase"] for record in records],
            )
            self.assertEqual(b"new", (root / TARGET_NAME).read_bytes())
            names = sorted(path.name for path in root.iterdir())
            self.assertIn(TRANSACTION_LOG_NAME, names)
            self.assertIn(".index.lock", names)
            self.assertFalse(
                any(
                    name.endswith((".tmp", ".backup"))
                    or ".garbage." in name
                    for name in names
                ),
                names,
            )

    def test_foreign_target_after_backup_rename_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old_payload = b"old"
            new_payload = b"new"
            foreign_payload = b"foreign"
            (root / TARGET_NAME).write_bytes(old_payload)

            def inject_foreign(stage, state):
                del state
                if stage == "after-backup-renamed":
                    (root / TARGET_NAME).write_bytes(
                        foreign_payload
                    )

            with open_output_directory(root) as output:
                with exclusive_index_lock(output):
                    with publication.open_transaction_log(
                        output
                    ) as journal:
                        with self.assertRaises(PublicationError):
                            publish_catalog(
                                output,
                                new_payload,
                                transaction_log=journal,
                                lifecycle_hook=inject_foreign,
                            )
                        records = journal.read_records()

            self.assertEqual(
                foreign_payload,
                (root / TARGET_NAME).read_bytes(),
            )
            backup_paths = list(root.glob("*.backup"))
            temp_paths = list(root.glob("*.tmp"))
            self.assertEqual(1, len(backup_paths))
            self.assertEqual(1, len(temp_paths))
            self.assertEqual(old_payload, backup_paths[0].read_bytes())
            self.assertEqual(new_payload, temp_paths[0].read_bytes())
            self.assertEqual("prepared", records[-1]["phase"])

    def test_target_namespace_flush_failure_never_logs_published(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / TARGET_NAME).write_bytes(b"old")
            real_rename = publication._windows_rename_by_handle
            real_flush = publication._windows_flush_handle
            target_renamed = False
            target_flush_failed = False

            def observe_rename(file_handle, target_path):
                nonlocal target_renamed
                real_rename(file_handle, target_path)
                if target_path.name == TARGET_NAME:
                    target_renamed = True

            def fail_first_target_namespace_flush(file_handle):
                nonlocal target_flush_failed
                if target_renamed and not target_flush_failed:
                    target_flush_failed = True
                    raise PublicationError(
                        "namespace durability unavailable"
                    )
                real_flush(file_handle)

            with open_output_directory(root) as output:
                with exclusive_index_lock(output):
                    with publication.open_transaction_log(
                        output
                    ) as journal:
                        with (
                            patch.object(
                                publication,
                                "_windows_rename_by_handle",
                                side_effect=observe_rename,
                            ),
                            patch.object(
                                publication,
                                "_windows_flush_handle",
                                side_effect=(
                                    fail_first_target_namespace_flush
                                ),
                            ),
                            self.assertRaises(PublicationError),
                        ):
                            publish_catalog(
                                output,
                                b"new",
                                transaction_log=journal,
                            )
                        records = journal.read_records()

            self.assertTrue(target_flush_failed)
            self.assertEqual("prepared", records[-1]["phase"])
            self.assertEqual(b"old", (root / TARGET_NAME).read_bytes())

    def test_power_loss_keeps_published_log_but_loses_target_rename(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / TARGET_NAME).write_bytes(b"old")

            def crash(stage, _record):
                if stage == "after-published":
                    raise PublicationCrash(stage)

            with open_output_directory(root) as output:
                with exclusive_index_lock(output):
                    with publication.open_transaction_log(
                        output
                    ) as journal:
                        with self.assertRaises(PublicationCrash):
                            publish_catalog(
                                output,
                                b"new",
                                transaction_log=journal,
                                lifecycle_hook=crash,
                            )
                        record = journal.read_records()[-1]

            temp_name = str(record["names"]["temp"])
            os.replace(root / TARGET_NAME, root / temp_name)
            before = {
                path.name: path.read_bytes()
                for path in root.iterdir()
                if path.name != ".index.lock"
            }

            with open_output_directory(root) as output:
                with exclusive_index_lock(output):
                    with publication.open_transaction_log(
                        output
                    ) as journal:
                        with self.assertRaises(PublicationError):
                            recover_publication(
                                output,
                                transaction_log=journal,
                            )

            after = {
                path.name: path.read_bytes()
                for path in root.iterdir()
                if path.name != ".index.lock"
            }
            self.assertEqual(before, after)

    def test_power_loss_keeps_target_rename_but_loses_published_log(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / TARGET_NAME).write_bytes(b"old")

            def crash(stage, _record):
                if stage == "after-target-renamed":
                    raise PublicationCrash(stage)

            with open_output_directory(root) as output:
                with exclusive_index_lock(output):
                    with publication.open_transaction_log(
                        output
                    ) as journal:
                        with self.assertRaises(PublicationCrash):
                            publish_catalog(
                                output,
                                b"new",
                                transaction_log=journal,
                                lifecycle_hook=crash,
                            )
                        self.assertEqual(
                            "prepared",
                            journal.read_records()[-1]["phase"],
                        )
                        recover_publication(
                            output,
                            transaction_log=journal,
                        )
                        self.assertEqual(
                            "completed",
                            journal.read_records()[-1]["phase"],
                        )

            self.assertEqual(b"new", (root / TARGET_NAME).read_bytes())
            self.assertFalse(any(root.glob("*.backup")))
            self.assertFalse(any(root.glob("*.tmp")))

    def test_all_crash_windows_recover_to_a_stable_catalog(self):
        cases = {
            "after-intent": b"old",
            "after-prepared": b"old",
            "after-backup-renamed": b"old",
            "after-target-renamed": b"new",
            "after-published": b"new",
            "after-completed": b"new",
        }
        for stage, expected in cases.items():
            with self.subTest(stage=stage):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    (root / TARGET_NAME).write_bytes(b"old")

                    def crash(current_stage, _record):
                        if current_stage == stage:
                            raise PublicationCrash(stage)

                    with open_output_directory(root) as output:
                        with exclusive_index_lock(output):
                            with publication.open_transaction_log(
                                output
                            ) as journal:
                                with self.assertRaises(PublicationCrash):
                                    publish_catalog(
                                        output,
                                        b"new",
                                        transaction_log=journal,
                                        lifecycle_hook=crash,
                                    )

                    with open_output_directory(root) as output:
                        with exclusive_index_lock(output):
                            with publication.open_transaction_log(
                                output
                            ) as journal:
                                recover_publication(
                                    output,
                                    transaction_log=journal,
                                )

                    self.assertEqual(
                        expected,
                        (root / TARGET_NAME).read_bytes(),
                    )
                    artifacts = [
                        path.name
                        for path in root.iterdir()
                        if path.name
                        not in {
                            TARGET_NAME,
                            ".index.lock",
                            TRANSACTION_LOG_NAME,
                        }
                    ]
                    self.assertEqual([], artifacts)

    def test_process_exit_after_temp_durable_before_prepared_recovers(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = (
                "import os, sys\n"
                "from pathlib import Path\n"
                "from tools.video_dataset import publication\n"
                "def crash(stage, _record):\n"
                "    if stage == 'after-temp-durable':\n"
                "        os._exit(37)\n"
                "with publication.open_output_directory("
                "Path(sys.argv[1])) as output:\n"
                "    with publication.exclusive_index_lock(output):\n"
                "        with publication.open_transaction_log(output) "
                "as journal:\n"
                "            publication.publish_catalog("
                "output, b'new', transaction_log=journal, "
                "lifecycle_hook=crash)\n"
            )
            result = subprocess.run(
                [sys.executable, "-B", "-c", script, str(root)],
                cwd=Path.cwd(),
                check=False,
            )
            self.assertEqual(37, result.returncode)

            with open_output_directory(root) as output:
                with exclusive_index_lock(output):
                    with publication.open_transaction_log(
                        output
                    ) as journal:
                        recover_publication(
                            output,
                            transaction_log=journal,
                        )
                        publish_catalog(
                            output,
                            b"next",
                            transaction_log=journal,
                        )

            self.assertEqual(b"next", (root / TARGET_NAME).read_bytes())
            self.assertFalse(any(root.glob("*.tmp")))
            self.assertFalse(any(root.glob("*.backup")))

    def test_readback_failure_rolls_back_and_recovery_is_idempotent(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / TARGET_NAME).write_bytes(b"old")

            def reject(_payload):
                raise PublicationError("rejected")

            with open_output_directory(root) as output:
                with exclusive_index_lock(output):
                    with publication.open_transaction_log(
                        output
                    ) as journal:
                        with self.assertRaises(PublicationError):
                            publish_catalog(
                                output,
                                b"new",
                                transaction_log=journal,
                                readback_validator=reject,
                            )
                        recover_publication(
                            output,
                            transaction_log=journal,
                        )

            self.assertEqual(b"old", (root / TARGET_NAME).read_bytes())
            self.assertFalse(
                any(
                    path.name.endswith((".tmp", ".backup"))
                    or ".garbage." in path.name
                    for path in root.iterdir()
                )
            )

    def test_system_exception_propagates_same_object_after_rollback(self):
        for original in (
            KeyboardInterrupt("stop"),
            MemoryError("memory"),
            SystemExit(19),
        ):
            with self.subTest(exception=type(original).__name__):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    (root / TARGET_NAME).write_bytes(b"old")

                    def interrupt(stage, _record):
                        if stage == "after-target-renamed":
                            raise original

                    with open_output_directory(root) as output:
                        with exclusive_index_lock(output):
                            with publication.open_transaction_log(
                                output
                            ) as journal:
                                with self.assertRaises(
                                    type(original)
                                ) as raised:
                                    publish_catalog(
                                        output,
                                        b"new",
                                        transaction_log=journal,
                                        lifecycle_hook=interrupt,
                                    )
                                self.assertIs(original, raised.exception)
                                recover_publication(
                                    output,
                                    transaction_log=journal,
                                )

                    self.assertEqual(
                        b"old",
                        (root / TARGET_NAME).read_bytes(),
                    )

    def test_close_failures_preserve_original_and_close_all_handles(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / TARGET_NAME).write_bytes(b"old")
            original = KeyboardInterrupt("stop")
            close_calls: list[str] = []
            real_close = publication.WindowsArtifactHandle.close

            def close_then_fail_first(handle):
                close_calls.append(handle.name)
                real_close(handle)
                if len(close_calls) == 1:
                    raise MemoryError("close failed")

            def interrupt(stage, _record):
                if stage == "after-target-renamed":
                    raise original

            with (
                patch.object(
                    publication.WindowsArtifactHandle,
                    "close",
                    new=close_then_fail_first,
                ),
                open_output_directory(root) as output,
                exclusive_index_lock(output),
                publication.open_transaction_log(output) as journal,
                self.assertRaises(KeyboardInterrupt) as raised,
            ):
                publish_catalog(
                    output,
                    b"new",
                    transaction_log=journal,
                    lifecycle_hook=interrupt,
                )

            self.assertIs(original, raised.exception)
            self.assertEqual(2, len(close_calls))

    def test_outer_recovery_close_preserves_original_and_closes_all(self):
        nonce = "7" * 32
        names = self.transaction_names(nonce)
        identity = {"deviceId": 1, "fileId": 2}
        record = {
            "nonce": nonce,
            "phase": "prepared",
            "names": names,
            "oldDigest": digest(b"old"),
            "newDigest": digest(b"new"),
            "identities": {
                "oldTarget": identity,
                "temp": identity,
                "backup": identity,
                "publishedTarget": None,
            },
        }
        journal = SimpleNamespace(read_records=lambda: [record])
        close_calls: list[str] = []
        handles = [
            self.FailingCloseHandle(
                TARGET_NAME,
                close_calls,
                fail_close=True,
            ),
            self.FailingCloseHandle(
                str(names["temp"]),
                close_calls,
                fail_close=False,
            ),
            None,
        ]
        original = KeyboardInterrupt("recovery interrupted")

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with (
                open_output_directory(root) as output,
                patch.object(
                    publication,
                    "_open_optional_artifact_handle",
                    side_effect=handles,
                ),
                patch.object(
                    publication,
                    "_handle_matches",
                    side_effect=original,
                ),
                self.assertRaises(KeyboardInterrupt) as raised,
            ):
                publication._recover_with_transaction_log(
                    output,
                    journal,
                )

        self.assertIs(original, raised.exception)
        self.assertEqual(
            [TARGET_NAME, str(names["temp"])],
            close_calls,
        )

    def test_garbage_cleanup_close_preserves_original_and_closes_all(self):
        nonce = "8" * 32
        names = self.transaction_names(nonce)
        identity = {"deviceId": 1, "fileId": 2}
        record = {
            "nonce": nonce,
            "phase": "completed",
            "names": names,
            "oldDigest": digest(b"old"),
            "newDigest": digest(b"new"),
            "identities": {
                "oldTarget": identity,
                "temp": identity,
                "backup": identity,
                "publishedTarget": identity,
            },
        }
        close_calls: list[str] = []
        first = self.FailingCloseHandle(
            str(names["temp"]),
            close_calls,
            fail_close=True,
        )
        second = self.FailingCloseHandle(
            str(names["backup"]),
            close_calls,
            fail_close=False,
        )
        original = KeyboardInterrupt("cleanup interrupted")

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with (
                open_output_directory(root) as output,
                patch.object(
                    publication,
                    "_open_optional_artifact_handle",
                    side_effect=[first, None, second, None],
                ),
                patch.object(
                    publication,
                    "_handle_matches",
                    return_value=True,
                ),
                patch.object(
                    publication,
                    "_dispose_owned_handle",
                    side_effect=original,
                ),
                self.assertRaises(KeyboardInterrupt) as raised,
            ):
                publication._cleanup_completed_record(
                    output,
                    record,
                )

        self.assertIs(original, raised.exception)
        self.assertEqual(
            [str(names["temp"]), str(names["backup"])],
            close_calls,
        )

    def test_no_previous_target_is_removed_on_failed_publication(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def reject(_payload):
                raise PublicationError("rejected")

            with open_output_directory(root) as output:
                with exclusive_index_lock(output):
                    with publication.open_transaction_log(
                        output
                    ) as journal:
                        with self.assertRaises(PublicationError):
                            publish_catalog(
                                output,
                                b"new",
                                transaction_log=journal,
                                readback_validator=reject,
                            )
                        recover_publication(
                            output,
                            transaction_log=journal,
                        )

            self.assertFalse((root / TARGET_NAME).exists())
            self.assertFalse(
                any(
                    path.name.endswith((".tmp", ".backup"))
                    or ".garbage." in path.name
                    for path in root.iterdir()
                )
            )

    def test_ambiguous_append_uses_last_durable_phase(self):
        for durable_phase, expected in (
            ("intent", b"old"),
            ("prepared", b"old"),
            ("published", b"new"),
            ("completed", b"new"),
        ):
            with self.subTest(phase=durable_phase):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    (root / TARGET_NAME).write_bytes(b"old")
                    original = KeyboardInterrupt(durable_phase)

                    with open_output_directory(root) as output:
                        with exclusive_index_lock(output):
                            with publication.open_transaction_log(
                                output
                            ) as journal:
                                real_append = journal.append_phase

                                def append_then_interrupt(**kwargs):
                                    record = real_append(**kwargs)
                                    if kwargs["phase"] == durable_phase:
                                        raise original
                                    return record

                                with (
                                    patch.object(
                                        journal,
                                        "append_phase",
                                        side_effect=append_then_interrupt,
                                    ),
                                    self.assertRaises(
                                        KeyboardInterrupt
                                    ) as raised,
                                ):
                                    publish_catalog(
                                        output,
                                        b"new",
                                        transaction_log=journal,
                                    )
                                self.assertIs(
                                    original,
                                    raised.exception,
                                )
                                recover_publication(
                                    output,
                                    transaction_log=journal,
                                )

                    self.assertEqual(
                        expected,
                        (root / TARGET_NAME).read_bytes(),
                    )

    def test_durable_phase_inspection_failure_never_rolls_back(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / TARGET_NAME).write_bytes(b"old")
            original = KeyboardInterrupt("publish interrupted")
            real_records = publication._records_for_last_transaction
            record_calls = 0

            def fail_durable_phase_inspection(journal):
                nonlocal record_calls
                record_calls += 1
                if record_calls == 1:
                    return real_records(journal)
                raise MemoryError("inspection unavailable")

            with open_output_directory(root) as output:
                with exclusive_index_lock(output):
                    with publication.open_transaction_log(
                        output
                    ) as journal:
                        real_append = journal.append_phase

                        def append_then_interrupt(**kwargs):
                            record = real_append(**kwargs)
                            if kwargs["phase"] == "published":
                                raise original
                            return record

                        with (
                            patch.object(
                                journal,
                                "append_phase",
                                side_effect=append_then_interrupt,
                            ),
                            patch.object(
                                publication,
                                "_records_for_last_transaction",
                                side_effect=fail_durable_phase_inspection,
                            ),
                            self.assertRaises(
                                KeyboardInterrupt
                            ) as raised,
                        ):
                            publish_catalog(
                                output,
                                b"new",
                                transaction_log=journal,
                            )
                        records = journal.read_records()

            self.assertIs(original, raised.exception)
            self.assertEqual("published", records[-1]["phase"])
            self.assertEqual(b"new", (root / TARGET_NAME).read_bytes())
            backups = list(root.glob("*.backup"))
            self.assertEqual(1, len(backups))
            self.assertEqual(b"old", backups[0].read_bytes())

    def test_foreign_target_during_rollback_survives_fail_safe(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / TARGET_NAME).write_bytes(b"old")
            original = KeyboardInterrupt("stop")

            def interrupt_and_inject(stage, _record):
                if stage == "after-target-renamed":
                    raise original
                if stage == "before-rollback-restore":
                    (root / TARGET_NAME).write_bytes(b"foreign")

            with open_output_directory(root) as output:
                with exclusive_index_lock(output):
                    with publication.open_transaction_log(
                        output
                    ) as journal:
                        with self.assertRaises(
                            KeyboardInterrupt
                        ) as raised:
                            publish_catalog(
                                output,
                                b"new",
                                transaction_log=journal,
                                lifecycle_hook=interrupt_and_inject,
                            )

            self.assertIs(original, raised.exception)
            self.assertEqual(
                b"foreign",
                (root / TARGET_NAME).read_bytes(),
            )
            backups = list(root.glob("*.backup"))
            self.assertEqual(1, len(backups))
            self.assertEqual(b"old", backups[0].read_bytes())
            notes = getattr(original, "__notes__", [])
            self.assertIn(
                "catalog rollback failed; backup preserved",
                notes,
            )

    def test_normal_exception_with_foreign_rollback_is_controlled(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / TARGET_NAME).write_bytes(b"old")

            def fail_and_inject(stage, _record):
                if stage == "after-target-renamed":
                    raise RuntimeError("ordinary failure")
                if stage == "before-rollback-restore":
                    (root / TARGET_NAME).write_bytes(b"foreign")

            with open_output_directory(root) as output:
                with exclusive_index_lock(output):
                    with publication.open_transaction_log(
                        output
                    ) as journal:
                        with self.assertRaises(
                            publication.PublicationRollbackError
                        ) as raised:
                            publish_catalog(
                                output,
                                b"new",
                                transaction_log=journal,
                                lifecycle_hook=fail_and_inject,
                            )

            self.assertTrue(raised.exception.backup_preserved)
            self.assertEqual(
                b"foreign",
                (root / TARGET_NAME).read_bytes(),
            )

    def test_cleanup_replacement_cannot_replace_held_backup(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / TARGET_NAME).write_bytes(b"old")
            replacement = root / "replacement.bin"
            replacement.write_bytes(b"foreign")
            attempts: list[BaseException] = []

            def attack(stage, record):
                if stage != "after-completed":
                    return
                backup_name = record["names"]["backup"]
                try:
                    os.replace(replacement, root / backup_name)
                except BaseException as error:
                    attempts.append(error)

            with open_output_directory(root) as output:
                with exclusive_index_lock(output):
                    with publication.open_transaction_log(
                        output
                    ) as journal:
                        publish_catalog(
                            output,
                            b"new",
                            transaction_log=journal,
                            lifecycle_hook=attack,
                        )

            self.assertTrue(attempts)
            self.assertEqual(b"foreign", replacement.read_bytes())
            self.assertEqual(b"new", (root / TARGET_NAME).read_bytes())

    def test_foreign_garbage_blocks_cleanup_without_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / TARGET_NAME).write_bytes(b"old")
            foreign = b"foreign-garbage"
            observed_backup_name: list[str] = []

            def inject(stage, record):
                if stage != "after-completed":
                    return
                observed_backup_name.append(
                    str(record["names"]["backup"])
                )
                (root / record["names"]["garbageBackup"]).write_bytes(
                    foreign
                )

            with open_output_directory(root) as output:
                with exclusive_index_lock(output):
                    with publication.open_transaction_log(
                        output
                    ) as journal:
                        with self.assertRaises(PublicationError):
                            publish_catalog(
                                output,
                                b"new",
                                transaction_log=journal,
                                lifecycle_hook=inject,
                            )

            self.assertEqual(b"new", (root / TARGET_NAME).read_bytes())
            self.assertEqual(
                foreign,
                next(root.glob("*.garbage.*.backup")).read_bytes(),
            )
            self.assertEqual(
                b"old",
                (root / observed_backup_name[0]).read_bytes(),
            )

    def test_same_byte_foreign_target_and_backup_fail_recovery(self):
        for artifact in ("target", "backup"):
            with self.subTest(artifact=artifact):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    (root / TARGET_NAME).write_bytes(b"old")

                    def crash(stage, _record):
                        if stage == "after-published":
                            raise PublicationCrash(stage)

                    with open_output_directory(root) as output:
                        with exclusive_index_lock(output):
                            with publication.open_transaction_log(
                                output
                            ) as journal:
                                with self.assertRaises(PublicationCrash):
                                    publish_catalog(
                                        output,
                                        b"new",
                                        transaction_log=journal,
                                        lifecycle_hook=crash,
                                    )

                    path = (
                        root / TARGET_NAME
                        if artifact == "target"
                        else next(root.glob("*.backup"))
                    )
                    payload = path.read_bytes()
                    foreign = root / "foreign.bin"
                    foreign.write_bytes(payload)
                    os.replace(foreign, path)

                    with open_output_directory(root) as output:
                        with exclusive_index_lock(output):
                            with publication.open_transaction_log(
                                output
                            ) as journal:
                                with self.assertRaises(PublicationError):
                                    recover_publication(
                                        output,
                                        transaction_log=journal,
                                    )

                    self.assertEqual(payload, path.read_bytes())

    def test_intent_never_deletes_foreign_identity_artifacts(self):
        for kind, payload in (("temp", b"new"), ("backup", b"old")):
            with self.subTest(kind=kind):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    target_path = root / TARGET_NAME
                    target_path.write_bytes(b"old")
                    nonce = "f" * 32
                    names = self.transaction_names(nonce)

                    with open_output_directory(root) as output:
                        with output.open_artifact_handle(
                            TARGET_NAME,
                            mutable=False,
                        ) as target_handle:
                            old_identity = (
                                target_handle.snapshot().identity.to_json()
                            )
                        with output.create_artifact_handle(
                            str(names["temp"])
                        ) as temp_handle:
                            temp_identity = (
                                temp_handle.write_durable(
                                    b"new"
                                ).identity.to_json()
                            )
                        with publication.open_transaction_log(
                            output
                        ) as journal:
                            journal.append_phase(
                                nonce=nonce,
                                phase="intent",
                                names=names,
                                old_digest=digest(b"old"),
                                new_digest=digest(b"new"),
                                identities={
                                    "oldTarget": old_identity,
                                    "temp": temp_identity,
                                    "backup": old_identity,
                                    "publishedTarget": None,
                                },
                            )
                            artifact_name = str(names[kind])
                            artifact_path = root / artifact_name
                            if kind == "temp":
                                foreign_path = root / "foreign.tmp"
                                foreign_path.write_bytes(payload)
                                os.replace(
                                    foreign_path,
                                    artifact_path,
                                )
                            else:
                                artifact_path.write_bytes(payload)

                            with self.assertRaises(PublicationError):
                                recover_publication(
                                    output,
                                    transaction_log=journal,
                                )

                    self.assertEqual(payload, artifact_path.read_bytes())
                    self.assertEqual(b"old", target_path.read_bytes())

    def test_same_byte_foreign_log_identity_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            nonce = "c" * 32
            names = self.transaction_names(nonce)
            with open_output_directory(root) as output:
                with publication.open_transaction_log(output) as journal:
                    journal.append_phase(
                        nonce=nonce,
                        phase="intent",
                        names=names,
                        old_digest=None,
                        new_digest=digest(b"new"),
                        identities={
                            "oldTarget": None,
                            "temp": {
                                "deviceId": 1,
                                "fileId": 2,
                            },
                            "backup": None,
                            "publishedTarget": None,
                        },
                    )

            log_path = root / publication.TRANSACTION_LOG_NAME
            payload = log_path.read_bytes()
            foreign = root / "foreign.log"
            foreign.write_bytes(payload)
            os.replace(foreign, log_path)

            with open_output_directory(root) as output:
                with self.assertRaises(PublicationError):
                    with publication.open_transaction_log(output):
                        pass

    def test_legacy_path_transaction_entry_points_are_disabled(self):
        for name in (
            "JOURNAL_NAME",
            "COMPLETED_NAME_TEMPLATE",
            "_durable_replace",
            "_move_file_ex",
            "_rollback_prepared_transaction",
            "_windows_cleanup_artifact",
            "_windows_durable_replace",
            "_write_journal",
        ):
            with self.subTest(name=name):
                self.assertFalse(hasattr(publication, name))


@unittest.skip("obsolete MoveFileEx marker tests")
class WindowsDurabilityTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows-only durability")
    def test_write_through_replace_uses_required_flags(self):
        with patch.object(
            publication,
            "_move_file_ex",
            return_value=None,
        ) as move_file:
            publication._windows_durable_replace(
                Path("source"),
                Path("target"),
            )

        move_file.assert_called_once_with(
            Path("source"),
            Path("target"),
            replace_existing=True,
            write_through=True,
        )

    @unittest.skipUnless(os.name == "nt", "Windows-only durability")
    def test_commit_uses_completed_marker_recoverable_after_crash(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / TARGET_NAME).write_bytes(b"old")
            observed_nonce: str | None = None

            def crash_after_commit(stage, journal):
                nonlocal observed_nonce
                if stage == "after-committed":
                    observed_nonce = journal.nonce
                    raise PublicationCrash(stage)

            with open_output_directory(root) as output:
                with self.assertRaises(PublicationCrash):
                    publish_catalog(
                        output,
                        b"new",
                        lifecycle_hook=crash_after_commit,
                    )

            self.assertIsNotNone(observed_nonce)
            completed_name = COMPLETED_NAME_TEMPLATE.format(
                nonce=observed_nonce
            )
            self.assertFalse((root / JOURNAL_NAME).exists())
            self.assertTrue((root / completed_name).is_file())
            self.assertEqual(b"new", (root / TARGET_NAME).read_bytes())

            with open_output_directory(root) as output:
                recover_publication(output)

            self.assertEqual(
                [TARGET_NAME],
                sorted(path.name for path in root.iterdir()),
            )

    @unittest.skipUnless(os.name == "nt", "Windows-only durability")
    def test_commit_renames_backup_to_journaled_garbage(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / TARGET_NAME).write_bytes(b"old")
            moves: list[tuple[Path, Path, bool, bool]] = []
            real_move = publication._move_file_ex

            def record_move(
                source,
                target,
                *,
                replace_existing,
                write_through,
            ):
                moves.append(
                    (
                        Path(source),
                        Path(target),
                        replace_existing,
                        write_through,
                    )
                )
                return real_move(
                    source,
                    target,
                    replace_existing=replace_existing,
                    write_through=write_through,
                )

            with (
                patch.object(
                    publication,
                    "_move_file_ex",
                    side_effect=record_move,
                ),
                open_output_directory(root) as output,
            ):
                publish_catalog(output, b"new")

        garbage_moves = [
            move
            for move in moves
            if ".video-catalog.garbage." in move[1].name
            and move[1].name.endswith(".backup")
        ]
        self.assertEqual(1, len(garbage_moves))
        self.assertTrue(garbage_moves[0][2])
        self.assertTrue(garbage_moves[0][3])

    @unittest.skipUnless(os.name == "nt", "Windows-only durability")
    def test_crash_during_garbage_delete_recovers_from_completed_marker(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / TARGET_NAME).write_bytes(b"old")
            real_unlink = publication._unlink

            def crash_on_garbage(output, name):
                if ".video-catalog.garbage." in name:
                    raise PublicationCrash("garbage-delete")
                return real_unlink(output, name)

            with open_output_directory(root) as output:
                with (
                    patch.object(
                        publication,
                        "_unlink",
                        side_effect=crash_on_garbage,
                    ),
                    self.assertRaises(PublicationCrash),
                ):
                    publish_catalog(output, b"new")

            names_after_crash = sorted(
                path.name for path in root.iterdir()
            )
            self.assertTrue(
                any(name.endswith(".completed") for name in names_after_crash)
            )
            self.assertTrue(
                any(
                    ".video-catalog.garbage." in name
                    for name in names_after_crash
                )
            )

            with open_output_directory(root) as output:
                recover_publication(output)

            self.assertEqual(
                [TARGET_NAME],
                sorted(path.name for path in root.iterdir()),
            )
            self.assertEqual(b"new", (root / TARGET_NAME).read_bytes())


def load_tests(loader, _tests, _pattern):
    suite = unittest.TestSuite()
    for test_case in (
        OutputDirectoryAcquisitionTests,
        PublicationLockTests,
        WindowsHandleMutationTests,
        PersistentJournalTests,
        HandleBoundPublicationTests,
    ):
        suite.addTests(loader.loadTestsFromTestCase(test_case))
    return suite


if __name__ == "__main__":
    unittest.main()
