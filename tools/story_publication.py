"""Shared fail-closed publication primitives for the public story root."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import shutil
import tempfile
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path


_SYSTEM_EXCEPTIONS = (KeyboardInterrupt, MemoryError, SystemExit)


def _path_identity(path: Path) -> tuple[int, int] | None:
    try:
        metadata = path.stat(follow_symlinks=False)
    except (OSError, RuntimeError):
        return None
    return metadata.st_dev, metadata.st_ino


def _matches_identity(
    path: Path,
    expected: tuple[int, int] | None,
) -> bool:
    return expected is not None and _path_identity(path) == expected


def _add_rollback_notes(
    error: BaseException,
    rollback_errors: list[BaseException],
) -> None:
    for rollback_error in rollback_errors:
        try:
            error.add_note(
                "story publication rollback issue: "
                f"{type(rollback_error).__name__}: {rollback_error}"
            )
        except BaseException:
            pass


def _remove_empty_owned_backup_root(
    backup_root: Path | None,
    backup_root_identity: tuple[int, int] | None,
) -> None:
    if (
        backup_root is None
        or not _matches_identity(backup_root, backup_root_identity)
    ):
        return
    try:
        backup_root.rmdir()
    except OSError:
        pass


def atomic_promote_many(
    promotions: Iterable[tuple[str | Path, str | Path]],
    *,
    validate: Callable[[], None] | None = None,
    replace: Callable[[str | Path, str | Path], object] = os.replace,
    rmtree: Callable[..., object] = shutil.rmtree,
) -> None:
    resolved = [
        (Path(staging).resolve(), Path(target).resolve())
        for staging, target in promotions
    ]
    if not resolved:
        raise ValueError("at least one promotion is required")
    targets = [target for _, target in resolved]
    if len(set(targets)) != len(targets):
        raise ValueError("promotion targets must be unique")
    for staging, target in resolved:
        if staging == target or not staging.is_dir():
            raise ValueError(
                "staging must be an existing directory distinct from target"
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            if staging.stat().st_dev != target.parent.stat().st_dev:
                raise ValueError(
                    "staging and target must be on the same volume"
                )
        except OSError:
            raise ValueError(
                "promotion volume could not be verified"
            ) from None

    states: list[dict[str, object]] = []
    for index, (staging, target) in enumerate(resolved):
        staging_identity = _path_identity(staging)
        if staging_identity is None:
            raise ValueError("staging identity could not be verified")
        target_identity = _path_identity(target)
        backup_root: Path | None = None
        backup_root_identity: tuple[int, int] | None = None
        backup: Path | None = None
        if target_identity is not None:
            backup_root = Path(
                tempfile.mkdtemp(
                    prefix=f".{target.name}.backup-",
                    dir=target.parent,
                )
            )
            backup_root_identity = _path_identity(backup_root)
            if backup_root_identity is None:
                raise RuntimeError(
                    "promotion backup ownership could not be verified"
                )
            backup = backup_root / f"payload-{index}"
        states.append(
            {
                "staging": staging,
                "staging_identity": staging_identity,
                "target": target,
                "target_identity": target_identity,
                "backup_root": backup_root,
                "backup_root_identity": backup_root_identity,
                "backup": backup,
                "backed_up": False,
                "promoted": False,
            }
        )

    try:
        for state in states:
            target = state["target"]
            backup = state["backup"]
            target_identity = state["target_identity"]
            backup_root = state["backup_root"]
            backup_root_identity = state["backup_root_identity"]
            if target_identity is not None:
                if (
                    not isinstance(target, Path)
                    or not isinstance(backup, Path)
                    or not isinstance(backup_root, Path)
                    or not _matches_identity(
                        backup_root,
                        backup_root_identity,
                    )
                    or backup.exists()
                    or not _matches_identity(
                        target,
                        target_identity,
                    )
                ):
                    raise RuntimeError(
                        "promotion backup ownership changed"
                    )
                replace(target, backup)
                if not _matches_identity(backup, target_identity):
                    raise RuntimeError(
                        "promotion backup identity changed"
                    )
                state["backed_up"] = True
        for state in states:
            staging = state["staging"]
            target = state["target"]
            staging_identity = state["staging_identity"]
            if (
                not isinstance(staging, Path)
                or not isinstance(target, Path)
                or target.exists()
                or not _matches_identity(staging, staging_identity)
            ):
                raise RuntimeError("promotion target changed")
            replace(staging, target)
            if not _matches_identity(target, staging_identity):
                raise RuntimeError("promoted target identity changed")
            state["promoted"] = True
        if validate is not None:
            validate()
    except BaseException as publication_error:
        rollback_errors: list[BaseException] = []
        for state in reversed(states):
            if not state["promoted"]:
                continue
            staging = state["staging"]
            target = state["target"]
            staging_identity = state["staging_identity"]
            try:
                if (
                    not isinstance(staging, Path)
                    or not isinstance(target, Path)
                    or staging.exists()
                    or not _matches_identity(
                        target,
                        staging_identity,
                    )
                ):
                    raise RuntimeError(
                        "promoted target identity changed; "
                        "backup preserved"
                    )
                replace(target, staging)
                if not _matches_identity(
                    staging,
                    staging_identity,
                ):
                    raise RuntimeError(
                        "staging identity changed during rollback; "
                        "backup preserved"
                    )
                state["promoted"] = False
            except BaseException as error:
                rollback_errors.append(error)
        for state in reversed(states):
            if not state["backed_up"]:
                continue
            target = state["target"]
            backup = state["backup"]
            target_identity = state["target_identity"]
            try:
                if (
                    not isinstance(target, Path)
                    or not isinstance(backup, Path)
                    or target.exists()
                    or not _matches_identity(
                        backup,
                        target_identity,
                    )
                ):
                    raise RuntimeError(
                        "backup restore identity changed; "
                        "backup preserved"
                    )
                replace(backup, target)
                if not _matches_identity(target, target_identity):
                    raise RuntimeError(
                        "restored target identity changed; "
                        "backup preserved"
                    )
                state["backed_up"] = False
            except BaseException as error:
                rollback_errors.append(error)
        for state in states:
            _remove_empty_owned_backup_root(
                state["backup_root"]
                if isinstance(state["backup_root"], Path)
                else None,
                state["backup_root_identity"]
                if isinstance(
                    state["backup_root_identity"],
                    tuple,
                )
                else None,
            )
        if rollback_errors:
            _add_rollback_notes(publication_error, rollback_errors)
            if isinstance(publication_error, _SYSTEM_EXCEPTIONS):
                raise
            raise RuntimeError(
                "story publication rollback failed; backup preserved"
            ) from publication_error
        raise
    else:
        for state in states:
            backup = state["backup"]
            target_identity = state["target_identity"]
            if (
                isinstance(backup, Path)
                and _matches_identity(backup, target_identity)
            ):
                try:
                    rmtree(backup)
                except OSError:
                    pass
            _remove_empty_owned_backup_root(
                state["backup_root"]
                if isinstance(state["backup_root"], Path)
                else None,
                state["backup_root_identity"]
                if isinstance(
                    state["backup_root_identity"],
                    tuple,
                )
                else None,
            )


def atomic_promote(
    staging: str | Path,
    target: str | Path,
    *,
    replace: Callable[[str | Path, str | Path], object] = os.replace,
    rmtree: Callable[..., object] = shutil.rmtree,
) -> None:
    atomic_promote_many(
        ((staging, target),),
        replace=replace,
        rmtree=rmtree,
    )


def publication_release_lock_path(
    public_root: str | Path,
    dist_root: str | Path | None = None,
) -> Path:
    del dist_root
    identity = json.dumps(
        {
            "publicRoot": os.path.normcase(
                str(Path(public_root).resolve())
            ),
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    digest = hashlib.sha256(identity).hexdigest()
    return (
        Path(tempfile.gettempdir()).resolve()
        / "lostark-explorer-release-locks"
        / f"{digest}.lock"
    )


@contextmanager
def repository_release_lock(path: str | Path) -> Iterator[None]:
    lock_path = Path(path)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = lock_path.open("a+b")
    acquired = False
    try:
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write(b"\0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(
                    handle.fileno(),
                    fcntl.LOCK_EX | fcntl.LOCK_NB,
                )
        except OSError as error:
            raise RuntimeError(
                "story release lock is already held"
            ) from error
        acquired = True
        yield
    finally:
        if acquired:
            handle.seek(0)
            try:
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        handle.close()


def _atomic_replace_bytes(path: Path, payload: bytes) -> None:
    temporary = path.with_name(
        f".{path.name}.{secrets.token_hex(16)}.tmp"
    )
    try:
        with temporary.open("xb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def promote_video_tree_with_root_commit(
    *,
    candidate_video: str | Path,
    story_data: str | Path,
    original_root_payload: bytes,
    updated_root_payload: bytes,
    commit_root: Callable[[bytes], None] | None = None,
    validate_promoted: Callable[[], None] | None = None,
) -> None:
    candidate = Path(candidate_video).resolve()
    public_root = Path(story_data).resolve()
    target = public_root / "video"
    root_manifest = public_root / "manifest.json"
    if (
        not candidate.is_dir()
        or candidate == target
        or candidate.anchor != target.anchor
    ):
        raise ValueError("video candidate must be a distinct local directory")
    try:
        if candidate.stat().st_dev != public_root.stat().st_dev:
            raise ValueError(
                "video candidate and target must be on the same volume"
            )
    except OSError:
        raise ValueError(
            "video publication volume could not be verified"
        ) from None
    if root_manifest.read_bytes() != original_root_payload:
        raise RuntimeError("story root manifest changed during publication")

    def commit_and_verify() -> None:
        if commit_root is None:
            _atomic_replace_bytes(root_manifest, updated_root_payload)
        else:
            commit_root(updated_root_payload)
        if root_manifest.read_bytes() != updated_root_payload:
            raise RuntimeError("story root manifest commit was not exact")
        if validate_promoted is not None:
            validate_promoted()

    try:
        atomic_promote_many(
            ((candidate, target),),
            validate=commit_and_verify,
            replace=os.replace,
            rmtree=shutil.rmtree,
        )
    except BaseException as publication_error:
        rollback_errors: list[BaseException] = []
        try:
            if root_manifest.read_bytes() != original_root_payload:
                _atomic_replace_bytes(
                    root_manifest,
                    original_root_payload,
                )
        except BaseException as error:
            rollback_errors.append(error)
        if rollback_errors:
            _add_rollback_notes(publication_error, rollback_errors)
            if isinstance(publication_error, _SYSTEM_EXCEPTIONS):
                raise
            raise RuntimeError(
                "story video publication rollback failed; "
                "backup preserved"
            ) from publication_error
        raise
