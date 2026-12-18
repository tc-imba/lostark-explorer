"""Media-tool discovery and safe subprocess execution."""

from __future__ import annotations

import math
import os
import re
import shutil
import stat
import subprocess
import tempfile
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any


DEFAULT_MEDIA_TIMEOUT_SECONDS = 60.0
DEFAULT_STDOUT_LIMIT_BYTES = 4 * 1024 * 1024
DEFAULT_STDERR_LIMIT_BYTES = 64 * 1024
MAX_DIAGNOSTIC_CHARACTERS = 500

_SECRET_ASSIGNMENT_PATTERN = re.compile(
    r"(?i)\b(secret|api[\s_-]*key|token|password)\b"
    r"\s*[:=]\s*(?:bearer\s+)?"
    r"(?:\"[^\"]*\"|'[^']*'|[^\s;,]+)"
)
_AUTHORIZATION_HEADER_PATTERN = re.compile(
    r"(?im)\bauthorization\s*:\s*[^\r\n]*"
)
_AUTHORIZATION_ASSIGNMENT_PATTERN = re.compile(
    r"(?i)\bauthorization\b\s*=\s*[^\s;,]+"
)
_BEARER_PATTERN = re.compile(r"(?i)\bbearer\s+[^\s;,]+")
_URI_PATTERN = re.compile(
    r"""(?ix)
    \b[a-z][a-z0-9+.-]*://
    [^\s<>"']+
    """
)
_WINDOWS_PATH_TO_EOL_PATTERN = re.compile(
    r"""(?imx)
    (?<![a-z0-9+.-])
    ["']?
    (?:
        [a-z]:[\\/]
        |\\\\
    )
    [^\r\n]*
    """
)
_POSIX_PATH_PATTERN = re.compile(r"(?<!\w)/(?:[^\s;,]+)")
_SENSITIVE_FLAG_TERMS = frozenset(
    {
        "api-key",
        "apikey",
        "authorization",
        "bearer",
        "password",
        "secret",
        "token",
    }
)


class VideoToolError(RuntimeError):
    """Raised when required media tooling cannot be used safely."""


@dataclass(frozen=True)
class MediaTools:
    ffmpeg: Path
    ffprobe: Path


def _current_platform() -> str:
    return os.name


def _tool_names(platform: str) -> tuple[tuple[str, str], ...]:
    suffix = ".exe" if platform == "nt" else ""
    return (
        ("ffmpeg", f"ffmpeg{suffix}"),
        ("ffprobe", f"ffprobe{suffix}"),
    )


def _path_is_executable(path: Path) -> bool:
    return os.access(path, os.X_OK)


def _usable_tool_candidate(
    candidate: Path | None,
    *,
    platform: str,
) -> Path | None:
    if candidate is None:
        return None
    try:
        resolved = candidate.resolve(strict=True)
        file_stat = resolved.stat()
    except OSError:
        return None
    if not stat.S_ISREG(file_stat.st_mode):
        return None
    if platform != "nt" and not _path_is_executable(resolved):
        return None
    return resolved


def resolve_media_tools(directory: Path | None) -> MediaTools:
    """Resolve usable FFmpeg and FFprobe files from a directory or PATH."""
    platform = _current_platform()
    names = _tool_names(platform)
    resolved: dict[str, Path] = {}
    missing: list[str] = []

    for command_name, executable_name in names:
        if directory is None:
            value = shutil.which(command_name)
            candidate = Path(value) if value is not None else None
        else:
            candidate = Path(directory) / executable_name
        usable = _usable_tool_candidate(
            candidate,
            platform=platform,
        )
        if usable is None:
            missing.append(executable_name)
        else:
            resolved[command_name] = usable

    if missing:
        dependency_names = " and ".join(
            executable_name for _, executable_name in names
        )
        raise VideoToolError(
            f"video processing requires {dependency_names}; "
            "missing file(s): "
            + ", ".join(missing)
        )
    return MediaTools(
        ffmpeg=resolved["ffmpeg"],
        ffprobe=resolved["ffprobe"],
    )


def _safe_tool_name(value: str) -> str:
    name = Path(value).name
    if name.casefold() in {
        "ffmpeg",
        "ffmpeg.exe",
        "ffprobe",
        "ffprobe.exe",
    }:
        return name
    return "media tool"


def _safe_diagnostic(
    value: object,
    *,
    secret_values: tuple[str, ...],
    redact_paths: bool = False,
) -> str:
    if isinstance(value, bytes):
        text = value.decode("utf-8", errors="replace")
    elif isinstance(value, str):
        text = value
    else:
        return ""

    for secret in sorted(secret_values, key=len, reverse=True):
        if secret:
            text = text.replace(secret, "[REDACTED]")
    text = _AUTHORIZATION_HEADER_PATTERN.sub(
        "Authorization: [REDACTED]",
        text,
    )
    text = _URI_PATTERN.sub("[URL]", text)
    text = _AUTHORIZATION_ASSIGNMENT_PATTERN.sub(
        "authorization=[REDACTED]",
        text,
    )
    text = _SECRET_ASSIGNMENT_PATTERN.sub(
        lambda match: f"{match.group(1)}=[REDACTED]",
        text,
    )
    text = _BEARER_PATTERN.sub("Bearer [REDACTED]", text)
    text = _WINDOWS_PATH_TO_EOL_PATTERN.sub("[PATH]", text)
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", text)
    text = " ".join(text.split())
    if redact_paths:
        text = _POSIX_PATH_PATTERN.sub("[PATH]", text)
    if len(text) > MAX_DIAGNOSTIC_CHARACTERS:
        text = text[: MAX_DIAGNOSTIC_CHARACTERS - 1] + "…"
    return text


def _safe_os_error_diagnostic(
    error: OSError,
    *,
    secret_values: tuple[str, ...],
) -> str:
    parts: list[str] = []
    winerror = getattr(error, "winerror", None)
    if isinstance(winerror, int) and not isinstance(winerror, bool):
        parts.append(f"winerror {winerror}")
    errno = getattr(error, "errno", None)
    if isinstance(errno, int) and not isinstance(errno, bool):
        parts.append(f"errno {errno}")
    reason = _safe_diagnostic(
        getattr(error, "strerror", None),
        secret_values=secret_values,
        redact_paths=True,
    )
    if reason:
        parts.append(reason)
    return "; ".join(parts)


def _valid_timeout(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value) and value > 0
    except (OverflowError, TypeError, ValueError):
        return False


def _argv_redaction_values(command: list[str]) -> tuple[str, ...]:
    values: list[str] = []
    redact_next = False
    for argument in command[1:]:
        if not argument:
            continue
        if redact_next:
            values.append(argument)
            redact_next = False
            continue
        if argument.startswith("-"):
            flag, separator, inline_value = argument.partition("=")
            normalized_flag = (
                flag.lstrip("-").replace("_", "-").casefold()
            )
            if any(
                term in normalized_flag
                for term in _SENSITIVE_FLAG_TERMS
            ):
                if separator and inline_value:
                    values.append(inline_value)
                else:
                    redact_next = True
            continue
        values.append(argument)
    return tuple(values)


def _normalize_command_inputs(
    arguments: Sequence[str | os.PathLike[str]],
    secret_values: Sequence[str],
) -> tuple[list[str], tuple[str, ...]]:
    try:
        if (
            isinstance(arguments, (str, bytes))
            or not isinstance(arguments, Sequence)
            or len(arguments) == 0
        ):
            raise TypeError
        command = [os.fspath(argument) for argument in arguments]
        if (
            not command
            or not all(isinstance(argument, str) for argument in command)
            or not command[0]
        ):
            raise TypeError
        if (
            isinstance(secret_values, (str, bytes))
            or not isinstance(secret_values, Sequence)
            or not all(isinstance(value, str) for value in secret_values)
        ):
            raise TypeError
        normalized_secrets = tuple(
            dict.fromkeys(
                [
                    *(value for value in secret_values if value),
                    *_argv_redaction_values(command),
                ]
            )
        )
        return command, normalized_secrets
    except (MemoryError, KeyboardInterrupt, SystemExit):
        raise
    except Exception:
        raise VideoToolError("media command inputs are invalid") from None


def _valid_output_limit(value: object) -> bool:
    return (
        type(value) is int
        and value > 0
    )


def run_media_command(
    arguments: Sequence[str | os.PathLike[str]],
    *,
    timeout: float = DEFAULT_MEDIA_TIMEOUT_SECONDS,
    text: bool = True,
    secret_values: Sequence[str] = (),
) -> subprocess.CompletedProcess[Any]:
    """Run a media command without a shell or sensitive diagnostic output."""
    if not _valid_timeout(timeout):
        raise VideoToolError(
            "media command timeout must be a finite positive number"
        )
    if not isinstance(text, bool):
        raise VideoToolError("media command text must be bool")

    command, normalized_secrets = _normalize_command_inputs(
        arguments,
        secret_values,
    )

    tool_name = _safe_tool_name(command[0])
    try:
        result = subprocess.run(
            command,
            shell=False,
            timeout=timeout,
            capture_output=True,
            text=False,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise VideoToolError(
            f"{tool_name} timed out after {timeout:g} seconds"
        ) from None
    except OSError as error:
        diagnostic = _safe_os_error_diagnostic(
            error,
            secret_values=normalized_secrets,
        )
        message = f"{tool_name} could not be started"
        if diagnostic:
            message += f": {diagnostic}"
        raise VideoToolError(message) from None

    if text:
        stdout = (
            result.stdout.decode("utf-8", errors="replace")
            if isinstance(result.stdout, bytes)
            else result.stdout
        )
        stderr = (
            result.stderr.decode("utf-8", errors="replace")
            if isinstance(result.stderr, bytes)
            else result.stderr
        )
        result = subprocess.CompletedProcess(
            args=result.args,
            returncode=result.returncode,
            stdout=stdout,
            stderr=stderr,
        )
    if result.returncode != 0:
        diagnostic = _safe_diagnostic(
            result.stderr,
            secret_values=normalized_secrets,
            redact_paths=True,
        )
        message = f"{tool_name} failed with exit code {result.returncode}"
        if diagnostic:
            message += f": {diagnostic}"
        raise VideoToolError(message)
    return result


def _stop_process(process: subprocess.Popen[Any]) -> None:
    try:
        process.kill()
    except BaseException:
        pass
    try:
        process.wait(timeout=5)
    except BaseException:
        pass


def run_media_command_limited(
    arguments: Sequence[str | os.PathLike[str]],
    *,
    timeout: float = DEFAULT_MEDIA_TIMEOUT_SECONDS,
    stdout_limit: int = DEFAULT_STDOUT_LIMIT_BYTES,
    stderr_limit: int = DEFAULT_STDERR_LIMIT_BYTES,
    secret_values: Sequence[str] = (),
    pass_fds: Sequence[int] = (),
) -> subprocess.CompletedProcess[bytes]:
    """Run a media command with bounded binary stdout and stderr."""
    if not _valid_timeout(timeout):
        raise VideoToolError(
            "media command timeout must be a finite positive number"
        )
    if not _valid_output_limit(stdout_limit):
        raise VideoToolError(
            "media command stdout limit must be a positive integer"
        )
    if not _valid_output_limit(stderr_limit):
        raise VideoToolError(
            "media command stderr limit must be a positive integer"
        )
    command, normalized_secrets = _normalize_command_inputs(
        arguments,
        secret_values,
    )
    if (
        isinstance(pass_fds, (str, bytes))
        or not isinstance(pass_fds, Sequence)
        or not all(type(value) is int and value >= 0 for value in pass_fds)
    ):
        raise VideoToolError(
            "media command pass_fds must contain file descriptors"
        )
    normalized_pass_fds = tuple(dict.fromkeys(pass_fds))
    if normalized_pass_fds and os.name == "nt":
        raise VideoToolError(
            "media command pass_fds are unsupported on Windows"
        )
    tool_name = _safe_tool_name(command[0])

    with (
        tempfile.TemporaryFile(mode="w+b") as stdout_file,
        tempfile.TemporaryFile(mode="w+b") as stderr_file,
    ):
        try:
            popen_options: dict[str, object] = {
                "shell": False,
                "stdout": stdout_file,
                "stderr": stderr_file,
            }
            if normalized_pass_fds:
                popen_options["pass_fds"] = normalized_pass_fds
            process = subprocess.Popen(command, **popen_options)
        except (MemoryError, KeyboardInterrupt, SystemExit):
            raise
        except OSError as error:
            diagnostic = _safe_os_error_diagnostic(
                error,
                secret_values=normalized_secrets,
            )
            message = f"{tool_name} could not be started"
            if diagnostic:
                message += f": {diagnostic}"
            raise VideoToolError(message) from None

        cleanup_required = True
        try:
            deadline = time.monotonic() + timeout
            while True:
                stdout_size = os.fstat(stdout_file.fileno()).st_size
                stderr_size = os.fstat(stderr_file.fileno()).st_size
                if stdout_size > stdout_limit:
                    raise VideoToolError(
                        f"{tool_name} stdout exceeded the safe limit"
                    )
                if stderr_size > stderr_limit:
                    raise VideoToolError(
                        f"{tool_name} stderr exceeded the safe limit"
                    )
                returncode = process.poll()
                if returncode is not None:
                    break
                if time.monotonic() >= deadline:
                    raise VideoToolError(
                        f"{tool_name} timed out after {timeout:g} seconds"
                    )
                time.sleep(0.01)

            stdout_file.flush()
            stderr_file.flush()
            stdout_size = os.fstat(stdout_file.fileno()).st_size
            stderr_size = os.fstat(stderr_file.fileno()).st_size
            if stdout_size > stdout_limit:
                raise VideoToolError(
                    f"{tool_name} stdout exceeded the safe limit"
                )
            if stderr_size > stderr_limit:
                raise VideoToolError(
                    f"{tool_name} stderr exceeded the safe limit"
                )
            stdout_file.seek(0)
            stderr_file.seek(0)
            stdout = stdout_file.read(stdout_limit + 1)
            stderr = stderr_file.read(stderr_limit + 1)

            result = subprocess.CompletedProcess(
                args=command,
                returncode=returncode,
                stdout=stdout,
                stderr=stderr,
            )
            if result.returncode != 0:
                diagnostic = _safe_diagnostic(
                    result.stderr,
                    secret_values=normalized_secrets,
                    redact_paths=True,
                )
                message = (
                    f"{tool_name} failed with exit code "
                    f"{result.returncode}"
                )
                if diagnostic:
                    message += f": {diagnostic}"
                raise VideoToolError(message)
            cleanup_required = False
            return result
        finally:
            if cleanup_required:
                _stop_process(process)


__all__ = [
    "DEFAULT_MEDIA_TIMEOUT_SECONDS",
    "DEFAULT_STDERR_LIMIT_BYTES",
    "DEFAULT_STDOUT_LIMIT_BYTES",
    "MediaTools",
    "VideoToolError",
    "resolve_media_tools",
    "run_media_command",
    "run_media_command_limited",
]
