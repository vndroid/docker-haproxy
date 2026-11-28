import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from docker_haproxy import (
    UpdateError,
    USER_AGENT,
    build_parser,
    discover_branches,
    fetch_resource,
    main,
    parse_current_version,
    parse_latest_version,
    parse_sha256,
    render_dockerfile,
)


class UpdaterTests(unittest.TestCase):
    @patch("docker_haproxy.subprocess.run")
    @patch("docker_haproxy.shutil.which", return_value="/usr/bin/curl")
    def test_fetch_resource_prefers_curl(self, which: MagicMock, run: MagicMock) -> None:
        run.return_value = CompletedProcess([], 0, stdout=b"checksum", stderr=b"")

        self.assertEqual(fetch_resource("https://example.test/file"), "checksum")
        command = run.call_args.args[0]
        self.assertEqual(command[0], "/usr/bin/curl")
        self.assertEqual(command[command.index("--user-agent") + 1], USER_AGENT)
        which.assert_called_once_with("curl")

    @patch("docker_haproxy.urlopen")
    @patch("docker_haproxy.shutil.which", return_value=None)
    def test_fetch_resource_falls_back_to_urllib(
        self, which: MagicMock, urlopen: MagicMock
    ) -> None:
        response = urlopen.return_value.__enter__.return_value
        response.read.return_value = b"checksum"

        stderr = StringIO()
        with redirect_stderr(stderr):
            self.assertEqual(fetch_resource("https://example.test/file"), "checksum")
        request = urlopen.call_args.args[0]
        self.assertEqual(request.get_header("User-agent"), USER_AGENT)
        self.assertEqual(
            stderr.getvalue(),
            "The curl command was not found; falling back to the standard library.\n",
        )
        which.assert_called_once_with("curl")

    def test_discovers_and_numerically_sorts_branch_directories(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for branch in ("3.10", "3.2", "3.4", "not-a-branch"):
                (root / branch).mkdir()
            for branch in ("3.10", "3.2"):
                (root / branch / "Dockerfile").touch()

            self.assertEqual(discover_branches(root), ["3.2", "3.10"])

    def test_update_command_defaults_to_all_branches(self) -> None:
        args = build_parser().parse_args(["update"])

        self.assertIsNone(args.branch)

    def test_latest_version_uses_numeric_patch_order(self) -> None:
        output = "\n".join(
            [
                "aaa\trefs/tags/v3.0.9",
                "bbb\trefs/tags/v3.0.27",
                "ccc\trefs/tags/v3.0-dev28",
                "ddd\trefs/tags/v3.2.30",
                "eee\trefs/tags/v3.0.100",
            ]
        )

        self.assertEqual(parse_latest_version(output, "3.0"), "3.0.100")

    def test_latest_version_rejects_missing_stable_tag(self) -> None:
        with self.assertRaises(UpdateError):
            parse_latest_version("aaa\trefs/tags/v3.0-dev1", "3.0")

    def test_parse_sha256_validates_filename(self) -> None:
        digest = "a" * 64
        checksum = f"{digest}  haproxy-3.0.28.tar.gz\n"

        self.assertEqual(parse_sha256(checksum, "haproxy-3.0.28.tar.gz"), digest)
        with self.assertRaises(UpdateError):
            parse_sha256(checksum, "haproxy-3.0.29.tar.gz")

    def test_render_dockerfile_updates_all_release_values(self) -> None:
        original = "\n".join(
            [
                "ENV HAPROXY_VERSION=3.0.27",
                "ENV HAPROXY_URL=https://example.test/haproxy-3.0.27.tar.gz",
                f"ENV HAPROXY_SHA256={'a' * 64}",
                "RUN true",
                "",
            ]
        )
        url = "https://example.test/haproxy-3.0.28.tar.gz"
        updated = render_dockerfile(original, "3.0.28", url, "b" * 64)

        self.assertEqual(parse_current_version(updated), "3.0.28")
        self.assertIn(f"ENV HAPROXY_URL={url}", updated)
        self.assertIn(f"ENV HAPROXY_SHA256={'b' * 64}", updated)
        self.assertTrue(updated.endswith("RUN true\n"))


class ManualUpdateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.dockerfile = self.root / "3.0" / "Dockerfile"
        self.dockerfile.parent.mkdir()
        self.original = (
            "ENV HAPROXY_VERSION=3.0.9\n"
            "ENV HAPROXY_URL=https://example.test/haproxy-3.0.9.tar.gz\n"
            f"ENV HAPROXY_SHA256={'a' * 64}\n"
        )
        self.dockerfile.write_text(self.original, encoding="utf-8")
        self.tags = self.enterContext(patch("docker_haproxy.get_remote_tags"))
        self.checksum = self.enterContext(patch("docker_haproxy.get_checksum"))

    def run_cli(self, *args: str) -> tuple[int, str, str]:
        argv = ["tools", "update", "--root", str(self.root), *args]
        stdout, stderr = StringIO(), StringIO()
        with patch("sys.argv", argv), redirect_stdout(stdout), redirect_stderr(stderr):
            with self.assertRaises(SystemExit) as result:
                main()
        return result.exception.code, stdout.getvalue(), stderr.getvalue()

    def test_rejects_equal_and_older_versions_before_network_access(self) -> None:
        for version in ("3.0.9", "3.0.8"):
            with self.subTest(version=version):
                status, _, stderr = self.run_cli("--branch", "3.0", f"--version={version}")
                self.assertEqual(status, 2)
                self.assertIn(f"requested version {version} must be newer than", stderr)

        self.tags.assert_not_called()
        self.checksum.assert_not_called()
        self.assertEqual(self.dockerfile.read_text(encoding="utf-8"), self.original)

    def test_rejects_invalid_versions_and_conflicting_branches(self) -> None:
        for args in (
            ("--version=3.0",),
            ("--version=3.0.10-rc1",),
            ("--version=3.0.010",),
            ("--version=3.0.10", "--branch", "3.2"),
            ("--version=3.0.10", "--branch", "3.0", "--branch", "3.2"),
        ):
            with self.subTest(args=args):
                status, _, stderr = self.run_cli(*args)
                self.assertEqual(status, 2)
                self.assertIn("--version", stderr)
        self.tags.assert_not_called()

    def test_requires_exact_remote_tag(self) -> None:
        self.tags.return_value = "aaa\trefs/tags/v3.0.100\n"

        status, _, stderr = self.run_cli("--version=3.0.10")

        self.assertEqual(status, 2)
        self.assertIn("stable tag v3.0.10 was not found", stderr)
        self.checksum.assert_not_called()
        self.assertEqual(self.dockerfile.read_text(encoding="utf-8"), self.original)

    def test_checks_previews_and_updates_requested_release(self) -> None:
        self.tags.return_value = "aaa\trefs/tags/v3.0.10\n"
        self.checksum.return_value = "b" * 64
        url = "https://www.haproxy.org/download/3.0/src/haproxy-3.0.10.tar.gz"

        status, stdout, _ = self.run_cli("--version=3.0.10", "--check")
        self.assertEqual(status, 1)
        self.assertIn("3.0.9 -> 3.0.10", stdout)
        self.tags.assert_called_once_with(
            "https://git.haproxy.org/git/haproxy-3.0.git/", "refs/tags/v3.0.10"
        )
        self.checksum.assert_not_called()
        self.assertEqual(self.dockerfile.read_text(encoding="utf-8"), self.original)

        status, stdout, _ = self.run_cli("--version=3.0.10", "--dry-run")
        self.assertEqual(status, 0)
        self.assertIn(f"HAPROXY_SHA256={self.checksum.return_value}", stdout)
        self.checksum.assert_called_once_with(f"{url}.sha256", "haproxy-3.0.10.tar.gz")
        self.assertEqual(self.dockerfile.read_text(encoding="utf-8"), self.original)

        status, _, _ = self.run_cli("--branch", "3.0", "--version=3.0.10")
        self.assertEqual(status, 0)
        self.assertEqual(
            self.dockerfile.read_text(encoding="utf-8"),
            f"ENV HAPROXY_VERSION=3.0.10\nENV HAPROXY_URL={url}\n"
            f"ENV HAPROXY_SHA256={self.checksum.return_value}\n",
        )

    def test_automatic_update_still_accepts_same_version(self) -> None:
        self.tags.return_value = "aaa\trefs/tags/v3.0.9\n"

        status, stdout, _ = self.run_cli()

        self.assertEqual(status, 0)
        self.assertIn("up to date", stdout)
        self.checksum.assert_not_called()


if __name__ == "__main__":
    unittest.main()
