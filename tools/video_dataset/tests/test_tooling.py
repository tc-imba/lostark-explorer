from __future__ import annotations

import math
import os
import subprocess
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools.video_dataset import tooling
from tools.video_dataset.tooling import (
    VideoToolError,
    resolve_media_tools,
    run_media_command,
    run_media_command_limited,
)


def touch_exe(path: Path) -> None:
    path.touch()


@contextmanager
def working_directory(path: Path):
    previous = Path.cwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(previous)


class ExplodingPathLike:
    def __fspath__(self):
        raise RuntimeError("PATHLIKE_SECRET")


class MemoryExplodingPathLike:
    def __fspath__(self):
        raise MemoryError("must propagate")


class FakePopenProcess:
    def __init__(self, *, returncode: int = 0):
        self.returncode = returncode
        self.killed = False
        self.waited = False

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        self.waited = True
        return self.returncode

    def kill(self):
        self.killed = True
        self.returncode = -9


class MediaToolResolutionTests(unittest.TestCase):
    def assert_complete_dependency_names(self, error: VideoToolError) -> None:
        message = str(error)
        self.assertIn("ffmpeg.exe", message)
        self.assertIn("ffprobe.exe", message)

    def test_resolves_ffmpeg_and_ffprobe_from_explicit_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            touch_exe(root / "ffmpeg.exe")
            touch_exe(root / "ffprobe.exe")

            tools = resolve_media_tools(root)

            self.assertEqual(root / "ffmpeg.exe", tools.ffmpeg)
            self.assertEqual(root / "ffprobe.exe", tools.ffprobe)

    def test_explicit_relative_directory_resolves_absolute_paths_before_cwd_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bin_directory = root / "bin"
            other_directory = root / "other"
            bin_directory.mkdir()
            other_directory.mkdir()
            touch_exe(bin_directory / "ffmpeg.exe")
            touch_exe(bin_directory / "ffprobe.exe")

            with working_directory(root):
                tools = resolve_media_tools(Path("bin"))
                os.chdir(other_directory)

                self.assertTrue(tools.ffmpeg.is_absolute())
                self.assertTrue(tools.ffprobe.is_absolute())
                self.assertEqual(
                    bin_directory.resolve() / "ffmpeg.exe",
                    tools.ffmpeg,
                )
                self.assertEqual(
                    bin_directory.resolve() / "ffprobe.exe",
                    tools.ffprobe,
                )
                self.assertTrue(tools.ffmpeg.is_file())
                self.assertTrue(tools.ffprobe.is_file())

    def test_missing_tools_reports_both_names(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(VideoToolError) as error:
                resolve_media_tools(Path(directory))

        self.assertIn("ffmpeg.exe", str(error.exception))
        self.assertIn("ffprobe.exe", str(error.exception))

    def test_explicit_directory_requires_files_not_directories(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "ffmpeg.exe").mkdir()
            touch_exe(root / "ffprobe.exe")

            with self.assertRaises(VideoToolError) as error:
                resolve_media_tools(root)

        self.assertIn("ffmpeg.exe", str(error.exception))
        self.assertIn("ffprobe.exe", str(error.exception))

    def test_only_missing_ffmpeg_reports_complete_dependencies(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            ffprobe = root / "ffprobe.exe"
            touch_exe(ffprobe)

            with self.assertRaises(VideoToolError) as explicit_error:
                resolve_media_tools(root)
            self.assert_complete_dependency_names(explicit_error.exception)

            with patch(
                "tools.video_dataset.tooling.shutil.which",
                side_effect={
                    "ffmpeg": None,
                    "ffprobe": str(ffprobe),
                }.get,
            ):
                with self.assertRaises(VideoToolError) as path_error:
                    resolve_media_tools(None)
            self.assert_complete_dependency_names(path_error.exception)

    def test_only_missing_ffprobe_reports_complete_dependencies(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            ffmpeg = root / "ffmpeg.exe"
            touch_exe(ffmpeg)

            with self.assertRaises(VideoToolError) as explicit_error:
                resolve_media_tools(root)
            self.assert_complete_dependency_names(explicit_error.exception)

            with patch(
                "tools.video_dataset.tooling.shutil.which",
                side_effect={
                    "ffmpeg": str(ffmpeg),
                    "ffprobe": None,
                }.get,
            ):
                with self.assertRaises(VideoToolError) as path_error:
                    resolve_media_tools(None)
            self.assert_complete_dependency_names(path_error.exception)

    def test_missing_both_tools_reports_complete_dependencies(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(VideoToolError) as explicit_error:
                resolve_media_tools(Path(directory))
            self.assert_complete_dependency_names(explicit_error.exception)

        with patch(
            "tools.video_dataset.tooling.shutil.which",
            return_value=None,
        ):
            with self.assertRaises(VideoToolError) as path_error:
                resolve_media_tools(None)
        self.assert_complete_dependency_names(path_error.exception)

    @patch("tools.video_dataset.tooling.shutil.which")
    def test_resolves_each_tool_independently_from_path(self, which):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            ffmpeg = root / "ffmpeg.exe"
            ffprobe = root / "ffprobe.exe"
            touch_exe(ffmpeg)
            touch_exe(ffprobe)
            which.side_effect = {
                "ffmpeg": str(ffmpeg),
                "ffprobe": str(ffprobe),
            }.get

            tools = resolve_media_tools(None)

        self.assertEqual(ffmpeg, tools.ffmpeg)
        self.assertEqual(ffprobe, tools.ffprobe)
        self.assertEqual(
            [unittest.mock.call("ffmpeg"), unittest.mock.call("ffprobe")],
            which.call_args_list,
        )

    @patch("tools.video_dataset.tooling.shutil.which")
    def test_relative_path_results_resolve_before_cwd_changes(self, which):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bin_directory = root / "bin"
            other_directory = root / "other"
            bin_directory.mkdir()
            other_directory.mkdir()
            ffmpeg = bin_directory / "ffmpeg.exe"
            ffprobe = bin_directory / "ffprobe.exe"
            touch_exe(ffmpeg)
            touch_exe(ffprobe)
            which.side_effect = {
                "ffmpeg": str(Path("bin") / "ffmpeg.exe"),
                "ffprobe": str(Path("bin") / "ffprobe.exe"),
            }.get

            with working_directory(root):
                tools = resolve_media_tools(None)
                os.chdir(other_directory)

                self.assertEqual(ffmpeg.resolve(), tools.ffmpeg)
                self.assertEqual(ffprobe.resolve(), tools.ffprobe)
                self.assertTrue(tools.ffmpeg.is_file())
                self.assertTrue(tools.ffprobe.is_file())

    def test_platform_tool_names_are_native(self):
        self.assertEqual(
            (("ffmpeg", "ffmpeg.exe"), ("ffprobe", "ffprobe.exe")),
            tooling._tool_names("nt"),
        )
        self.assertEqual(
            (("ffmpeg", "ffmpeg"), ("ffprobe", "ffprobe")),
            tooling._tool_names("posix"),
        )

    def test_posix_explicit_directory_requires_executable_regular_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            ffmpeg = root / "ffmpeg"
            ffprobe = root / "ffprobe"
            touch_exe(ffmpeg)
            touch_exe(ffprobe)

            with (
                patch(
                    "tools.video_dataset.tooling._current_platform",
                    return_value="posix",
                ),
                patch(
                    "tools.video_dataset.tooling._path_is_executable",
                    return_value=True,
                ) as is_executable,
            ):
                tools = resolve_media_tools(root)

            self.assertEqual(ffmpeg.resolve(), tools.ffmpeg)
            self.assertEqual(ffprobe.resolve(), tools.ffprobe)
            self.assertEqual(2, is_executable.call_count)

            with (
                patch(
                    "tools.video_dataset.tooling._current_platform",
                    return_value="posix",
                ),
                patch(
                    "tools.video_dataset.tooling._path_is_executable",
                    return_value=False,
                ),
            ):
                with self.assertRaises(VideoToolError) as error:
                    resolve_media_tools(root)

            message = str(error.exception)
            self.assertIn("ffmpeg", message)
            self.assertIn("ffprobe", message)
            self.assertNotIn(".exe", message)

    def test_posix_path_results_are_checked_for_executability(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            ffmpeg = root / "ffmpeg"
            ffprobe = root / "ffprobe"
            touch_exe(ffmpeg)
            touch_exe(ffprobe)

            with (
                patch(
                    "tools.video_dataset.tooling._current_platform",
                    return_value="posix",
                ),
                patch(
                    "tools.video_dataset.tooling.shutil.which",
                    side_effect={
                        "ffmpeg": str(ffmpeg),
                        "ffprobe": str(ffprobe),
                    }.get,
                ),
                patch(
                    "tools.video_dataset.tooling._path_is_executable",
                    side_effect=lambda path: path.name == "ffprobe",
                ),
            ):
                with self.assertRaises(VideoToolError) as error:
                    resolve_media_tools(None)

            self.assertIn("ffmpeg", str(error.exception))
            self.assertIn("ffprobe", str(error.exception))

    def test_windows_resolution_does_not_require_posix_execute_bit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            touch_exe(root / "ffmpeg.exe")
            touch_exe(root / "ffprobe.exe")

            with (
                patch(
                    "tools.video_dataset.tooling._current_platform",
                    return_value="nt",
                ),
                patch(
                    "tools.video_dataset.tooling._path_is_executable",
                    side_effect=AssertionError(
                        "Windows must not check POSIX execute bits"
                    ),
                ),
            ):
                tools = resolve_media_tools(root)

        self.assertEqual("ffmpeg.exe", tools.ffmpeg.name)
        self.assertEqual("ffprobe.exe", tools.ffprobe.name)


class MediaCommandTests(unittest.TestCase):
    @patch("tools.video_dataset.tooling.subprocess.run")
    def test_runs_argument_list_without_shell_and_captures_text(self, run):
        run.return_value = subprocess.CompletedProcess(
            args=["ffprobe", "-version"],
            returncode=0,
            stdout=b"ok",
            stderr=b"",
        )

        result = run_media_command(
            [Path("ffprobe.exe"), "-version"],
            timeout=12,
            text=True,
        )

        self.assertEqual("ok", result.stdout)
        run.assert_called_once_with(
            ["ffprobe.exe", "-version"],
            shell=False,
            timeout=12,
            capture_output=True,
            text=False,
            check=False,
        )

    @patch("tools.video_dataset.tooling.subprocess.run")
    def test_text_mode_decodes_binary_output_with_replacement(self, run):
        run.return_value = subprocess.CompletedProcess(
            args=["ffprobe"],
            returncode=0,
            stdout=b"ok\xff",
            stderr=b"warning\xfe",
        )

        result = run_media_command(["ffprobe.exe"], text=True)

        self.assertEqual("ok\ufffd", result.stdout)
        self.assertEqual("warning\ufffd", result.stderr)

    @patch("tools.video_dataset.tooling.subprocess.run")
    def test_supports_binary_capture(self, run):
        run.return_value = subprocess.CompletedProcess(
            args=["ffmpeg"],
            returncode=0,
            stdout=b"\x00\x01",
            stderr=b"",
        )

        result = run_media_command(["ffmpeg.exe"], text=False)

        self.assertEqual(b"\x00\x01", result.stdout)
        self.assertFalse(run.call_args.kwargs["text"])

    @patch("tools.video_dataset.tooling.subprocess.run")
    def test_failure_does_not_expose_command_output_or_environment(self, run):
        secret = "SUPER_SECRET_TOKEN"
        run.return_value = subprocess.CompletedProcess(
            args=["ffprobe"],
            returncode=2,
            stdout="",
            stderr=f"token={secret}",
        )

        with patch.dict("os.environ", {"VIDEO_API_TOKEN": secret}):
            with self.assertRaises(VideoToolError) as error:
                run_media_command(["ffprobe.exe", "--token", secret])

        message = str(error.exception)
        self.assertNotIn(secret, message)
        self.assertNotIn("VIDEO_API_TOKEN", message)
        self.assertIn("ffprobe.exe", message)
        self.assertIn("exit code 2", message)

    @patch("tools.video_dataset.tooling.subprocess.run")
    def test_timeout_does_not_retain_sensitive_subprocess_exception(self, run):
        secret = "TIMEOUT_SECRET"
        run.side_effect = subprocess.TimeoutExpired(
            cmd=["ffprobe.exe", "--token", secret],
            timeout=2,
            output=secret,
            stderr=secret,
        )

        with self.assertRaises(VideoToolError) as error:
            run_media_command(["ffprobe.exe", "--token", secret], timeout=2)

        self.assertNotIn(secret, str(error.exception))
        self.assertIsNone(error.exception.__cause__)

    @patch("tools.video_dataset.tooling.subprocess.run")
    def test_timeout_rejects_non_finite_non_positive_and_bool_values(self, run):
        run.return_value = subprocess.CompletedProcess(
            args=["ffmpeg.exe"],
            returncode=0,
        )
        invalid_values = (
            0,
            -1,
            True,
            False,
            math.nan,
            math.inf,
            -math.inf,
        )

        for value in invalid_values:
            with self.subTest(value=value):
                with self.assertRaises(VideoToolError):
                    run_media_command(["ffmpeg.exe"], timeout=value)

    @patch("tools.video_dataset.tooling.subprocess.run")
    def test_rejects_non_bool_text_and_non_sequence_or_empty_argv(self, run):
        invalid_text_values = (0, 1, "true", None)
        for value in invalid_text_values:
            with self.subTest(text=value):
                with self.assertRaises(VideoToolError):
                    run_media_command(["ffmpeg.exe"], text=value)

        invalid_argv_values = (
            "",
            "ffmpeg.exe",
            b"ffmpeg.exe",
            [],
            (),
            {},
            7,
        )
        for value in invalid_argv_values:
            with self.subTest(argv_type=type(value).__name__):
                with self.assertRaises(VideoToolError):
                    run_media_command(value)

        run.assert_not_called()

    @patch("tools.video_dataset.tooling.subprocess.run")
    def test_pathlike_conversion_failure_is_sanitized(self, run):
        with self.assertRaises(VideoToolError) as error:
            run_media_command([ExplodingPathLike()])

        self.assertNotIn("PATHLIKE_SECRET", str(error.exception))
        self.assertIsNone(error.exception.__cause__)
        run.assert_not_called()

    @patch("tools.video_dataset.tooling.subprocess.run")
    def test_nonzero_exit_preserves_safe_stderr_and_redacts_secrets(self, run):
        run.return_value = subprocess.CompletedProcess(
            args=["ffmpeg.exe"],
            returncode=13,
            stdout="",
            stderr=(
                "permission denied; token=TOKEN_VALUE; "
                "Authorization: Bearer BEARER_VALUE; "
                "API_KEY=API_VALUE; password=PASSWORD_VALUE; "
                "secret=SECRET_VALUE; marker EXPLICIT_VALUE"
            ),
        )

        with self.assertRaises(VideoToolError) as error:
            run_media_command(
                ["ffmpeg.exe", "--api-key", "ARGV_SECRET"],
                secret_values=["ARGV_SECRET", "EXPLICIT_VALUE"],
            )

        message = str(error.exception)
        self.assertIn("exit code 13", message)
        self.assertIn("permission denied", message)
        for secret in (
            "TOKEN_VALUE",
            "BEARER_VALUE",
            "API_VALUE",
            "PASSWORD_VALUE",
            "SECRET_VALUE",
            "ARGV_SECRET",
            "EXPLICIT_VALUE",
        ):
            self.assertNotIn(secret, message)
        self.assertNotIn("--api-key", message)

    @patch("tools.video_dataset.tooling.subprocess.run")
    def test_stderr_redacts_auth_url_argv_and_windows_paths(self, run):
        run.return_value = subprocess.CompletedProcess(
            args=["ffmpeg.exe"],
            returncode=22,
            stdout="",
            stderr=(
                "permission denied\n"
                "codec error: invalid NAL unit\n"
                "Authorization: Basic BASIC_CREDENTIAL\n"
                'Authorization: Digest username="digest-user", '
                'response="DIGEST_RESPONSE"\n'
                "Authorization: Bearer BEARER_CREDENTIAL\n"
                "remote=https://url-user:url-pass@example.com/video\n"
                "argument=AUTO_ARG_SECRET\n"
                "path=E:\\private\\capture.mp4\n"
            ),
        )

        with self.assertRaises(VideoToolError) as error:
            run_media_command(
                [
                    "ffmpeg.exe",
                    "--token",
                    "AUTO_ARG_SECRET",
                    r"C:\private\input.mp4",
                    "https://argv-user:argv-pass@example.com/source",
                ]
            )

        message = str(error.exception)
        self.assertIn("permission denied", message)
        self.assertIn("codec error: invalid NAL unit", message)
        self.assertIn("Authorization: [REDACTED]", message)
        for secret in (
            "BASIC_CREDENTIAL",
            "digest-user",
            "DIGEST_RESPONSE",
            "BEARER_CREDENTIAL",
            "url-user",
            "url-pass",
            "AUTO_ARG_SECRET",
            "argv-user",
            "argv-pass",
            r"E:\private\capture.mp4",
            r"C:\private\input.mp4",
        ):
            self.assertNotIn(secret, message)

    @patch("tools.video_dataset.tooling.subprocess.run")
    def test_stderr_replaces_signed_and_access_token_urls_entirely(self, run):
        signed_url = (
            "https://bucket.example/video.mp4?"
            "X-Amz-Algorithm=AWS4-HMAC-SHA256&"
            "X-Amz-Credential=SIGNED_CREDENTIAL&"
            "X-Amz-Signature=SIGNED_SIGNATURE#download"
        )
        access_token_url = (
            "http://media.example/clip?"
            "access_token=ACCESS_TOKEN_VALUE&sig=SIG_VALUE#preview"
        )
        run.return_value = subprocess.CompletedProcess(
            args=["ffmpeg.exe"],
            returncode=23,
            stdout="",
            stderr=(
                f"permission denied fetching {signed_url}\n"
                f"retry failed for {access_token_url}\n"
                "codec error: invalid data"
            ),
        )

        with self.assertRaises(VideoToolError) as error:
            run_media_command(["ffmpeg.exe", "-version"])

        message = str(error.exception)
        self.assertEqual(2, message.count("[URL]"))
        self.assertIn("permission denied", message)
        self.assertIn("codec error: invalid data", message)
        for secret in (
            signed_url,
            access_token_url,
            "bucket.example",
            "media.example",
            "SIGNED_CREDENTIAL",
            "SIGNED_SIGNATURE",
            "ACCESS_TOKEN_VALUE",
            "SIG_VALUE",
            "X-Amz-Signature",
            "access_token",
        ):
            self.assertNotIn(secret, message)

    @patch("tools.video_dataset.tooling.subprocess.run")
    def test_stderr_replaces_unquoted_drive_and_unc_paths_to_line_end(self, run):
        drive_path = r"C:\Users\John Doe\Private Media\capture.mp4"
        unc_path = r"\\server\share name\Private Folder\clip.mkv"
        run.return_value = subprocess.CompletedProcess(
            args=["ffmpeg.exe"],
            returncode=24,
            stdout="",
            stderr=(
                "permission denied\n"
                f"input failed at {drive_path} DRIVE_SECRET_TAIL\n"
                f"codec error at {unc_path} UNC_SECRET_TAIL"
            ),
        )

        with self.assertRaises(VideoToolError) as error:
            run_media_command(["ffmpeg.exe", "-version"])

        message = str(error.exception)
        self.assertEqual(2, message.count("[PATH]"))
        self.assertIn("permission denied", message)
        for secret in (
            drive_path,
            unc_path,
            r"Doe\Private Media",
            "share name",
            "Private Folder",
            "DRIVE_SECRET_TAIL",
            "UNC_SECRET_TAIL",
        ):
            self.assertNotIn(secret, message)

    @patch("tools.video_dataset.tooling.subprocess.run")
    def test_start_failure_preserves_safe_os_diagnostic_without_path(self, run):
        sensitive_path = r"C:\Users\private\ffmpeg.exe"
        run.side_effect = OSError(
            13,
            f"permission denied for {sensitive_path}",
            sensitive_path,
        )

        with self.assertRaises(VideoToolError) as error:
            run_media_command([sensitive_path])

        message = str(error.exception)
        self.assertIn("errno 13", message)
        self.assertIn("permission denied", message)
        self.assertNotIn(sensitive_path, message)
        self.assertNotIn(r"C:\Users\private", message)
        self.assertIsNone(error.exception.__cause__)


class LimitedMediaCommandTests(unittest.TestCase):
    @patch("tools.video_dataset.tooling.subprocess.Popen")
    def test_returns_binary_output_without_unbounded_capture(self, popen):
        process = FakePopenProcess()
        bounded_files: dict[str, bool] = {}

        def start(command, **kwargs):
            bounded_files["stdout"] = (
                kwargs["stdout"] is not subprocess.PIPE
            )
            bounded_files["stderr"] = (
                kwargs["stderr"] is not subprocess.PIPE
            )
            kwargs["stdout"].write(b'{"ok":true}')
            kwargs["stderr"].write(b"warning")
            kwargs["stdout"].flush()
            kwargs["stderr"].flush()
            return process

        popen.side_effect = start

        result = run_media_command_limited(
            ["ffprobe.exe", "-version"],
            stdout_limit=100,
            stderr_limit=100,
        )

        self.assertEqual(b'{"ok":true}', result.stdout)
        self.assertEqual(b"warning", result.stderr)
        self.assertNotIn("capture_output", popen.call_args.kwargs)
        self.assertEqual(
            {"stdout": True, "stderr": True},
            bounded_files,
        )

    @patch("tools.video_dataset.tooling.subprocess.Popen")
    def test_passes_posix_file_descriptors_to_child(self, popen):
        process = FakePopenProcess()
        popen.return_value = process

        with (
            patch("tools.video_dataset.tooling.os.name", "posix"),
            patch(
                "tools.video_dataset.tooling._safe_tool_name",
                return_value="ffprobe",
            ),
        ):
            run_media_command_limited(
                ["ffprobe", "-version"],
                pass_fds=(7, 11),
            )

        self.assertEqual((7, 11), popen.call_args.kwargs["pass_fds"])

    @unittest.skipUnless(os.name == "nt", "Windows pass_fds contract")
    @patch("tools.video_dataset.tooling.subprocess.Popen")
    def test_windows_pass_fds_fails_before_popen(self, popen):
        popen.side_effect = AssertionError("must not call Popen")

        with self.assertRaises(VideoToolError) as error:
            run_media_command_limited(
                ["ffprobe.exe", "-version"],
                pass_fds=(7,),
            )

        popen.assert_not_called()
        self.assertIn("pass_fds", str(error.exception))

    @patch("tools.video_dataset.tooling.subprocess.Popen")
    def test_kills_process_when_stdout_or_stderr_exceeds_limit(self, popen):
        for stream_name in ("stdout", "stderr"):
            with self.subTest(stream=stream_name):
                process = FakePopenProcess()

                def start(command, **kwargs):
                    kwargs[stream_name].write(b"x" * 11)
                    kwargs[stream_name].flush()
                    return process

                popen.reset_mock()
                popen.side_effect = start
                with self.assertRaises(VideoToolError) as error:
                    run_media_command_limited(
                        ["ffprobe.exe", "-version"],
                        stdout_limit=10,
                        stderr_limit=10,
                    )

                self.assertTrue(process.killed)
                self.assertIn(stream_name, str(error.exception))
                self.assertIn("safe limit", str(error.exception))

    @patch("tools.video_dataset.tooling.subprocess.Popen")
    def test_base_exceptions_after_start_kill_wait_and_propagate(self, popen):
        for exception_type in (
            MemoryError,
            KeyboardInterrupt,
            SystemExit,
        ):
            with self.subTest(exception=exception_type.__name__):
                process = FakePopenProcess(returncode=None)
                process.poll = unittest.mock.Mock(
                    side_effect=exception_type("propagate")
                )
                popen.reset_mock()
                popen.return_value = process

                with self.assertRaises(exception_type):
                    run_media_command_limited(
                        ["ffprobe.exe", "-version"]
                    )

                self.assertTrue(process.killed)
                self.assertTrue(process.waited)

    def test_memory_error_is_never_converted_to_video_tool_error(self):
        for runner in (run_media_command, run_media_command_limited):
            with self.subTest(runner=runner.__name__):
                with self.assertRaises(MemoryError):
                    runner([MemoryExplodingPathLike()])

    @patch("tools.video_dataset.tooling.subprocess.run")
    def test_sanitizer_redacts_arbitrary_uri_and_posix_path(self, run):
        run.return_value = subprocess.CompletedProcess(
            args=["ffprobe.exe"],
            returncode=2,
            stdout="",
            stderr=(
                "read failed s3://private-bucket/TOP_SECRET/object "
                "at /var/lib/private/TOP_SECRET/video.mp4"
            ),
        )

        with self.assertRaises(VideoToolError) as error:
            run_media_command(["ffprobe.exe", "-version"])

        message = str(error.exception)
        self.assertNotIn("private-bucket", message)
        self.assertNotIn("TOP_SECRET", message)
        self.assertNotIn("/var/lib/private", message)


if __name__ == "__main__":
    unittest.main()
