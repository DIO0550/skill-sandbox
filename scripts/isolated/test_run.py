from argparse import Namespace
import io
import os
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from inputs import snapshot
import run


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.project = self.root / "project"
        self.project.mkdir()

    def members(self, *folders):
        with tarfile.open(fileobj=io.BytesIO(snapshot(self.root, folders))) as archive:
            return archive.getnames()

    def test_empty_by_default_and_skips_dotfiles(self):
        for item in [".env", ".git", ".ssh", "設定.md", "node_modules"]:
            (self.project / item).write_bytes(b"text")
        self.assertEqual(self.members(), [])
        self.assertEqual(self.members("project"), ["project/設定.md"])

    def test_no_parent_traversal(self):
        with self.assertRaises(ValueError):
            self.members("../project")

    def test_key_rejected(self):
        (self.project / "token.PEM").touch()
        with self.assertRaises(ValueError):
            self.members("project")

    def test_hardlink_rejected(self):
        (self.root / "outside").touch()
        os.link(self.root / "outside", self.project / "link")
        with self.assertRaises(ValueError):
            self.members("project")

    def test_symlink_rejected(self):
        try:
            (self.project / "link").symlink_to(self.root, target_is_directory=True)
        except OSError as exc:
            self.skipTest(str(exc))
        with self.assertRaises(ValueError):
            self.members("project")

    @patch("inputs.LIMIT", 2)
    def test_size_rejected(self):
        (self.project / "a").write_bytes(b"123")
        with self.assertRaises(ValueError):
            self.members("project")


class IsolationTest(unittest.TestCase):
    @patch("run.cleanup")
    @patch("run.check_engine")
    @patch("run.build", return_value="image")
    @patch("run.start_proxy", return_value=("private", "http://172.20.0.2:3128", "172.21.0.1"))
    @patch("run.start", return_value={"HostConfig": {"Runtime": "runsc"},
                                    "NetworkSettings": {"Networks": {"private": {}}}})
    @patch("run.subprocess.call", return_value=0)
    @patch("run.subprocess.run")
    @patch("run.docker")
    def test_login_before_import(self, command, interactive, shell, *_):
        calls = []
        command.side_effect = lambda *args, **kw: calls.append(args[3]) or "ok"
        interactive.side_effect = lambda argv, **kw: calls.append(argv[4:])
        for client, login in (("codex", ["codex", "login", "--device-auth"]),
                              ("claude", ["claude", "auth", "login"])):
            calls.clear()
            args = Namespace(client=client, project=False, skills=False, check=False, gvisor=True)
            self.assertEqual(run.launch(args), 0)
            self.assertEqual(calls, ["node", login, "sh"])
            calls.clear()
            args.check = True
            self.assertEqual(run.launch(args), 0)
            self.assertEqual(calls, ["node", "sh"])
        self.assertEqual(shell.call_count, 2)

    def test_flags(self):
        flags = run.HARDEN + run.worker_flags("none", "", True)
        for arg in ["--runtime=runsc", "--security-opt=no-new-privileges", "--cap-drop=ALL",
                    "--read-only", "--user=1000:1000", "--log-driver=none", "--memory=4g",
                    "--cpus=2", "--pids-limit=512", "HTTPS_PROXY=", "all_proxy=", "NO_PROXY="]:
            self.assertIn(arg, flags)
        self.assertEqual(flags[flags.index("--network") + 1], "none")
        self.assertFalse(any(flag.startswith(("--volume", "--mount", "--privileged", "--cap-add"))
                             for flag in flags))

    @patch("run.docker", side_effect=['{"Os":"linux","Version":"28.0.1"}', '{"runc":{}}'])
    def test_missing_runtime(self, command):
        with self.assertRaisesRegex(RuntimeError, "runsc"):
            run.check_engine(True)

    @patch("run.docker", return_value='{"Os":"linux","Version":"27.5.0"}')
    def test_old_engine(self, command):
        with self.assertRaises(RuntimeError):
            run.check_engine(False)

    @patch("run.docker", return_value='{"Os":"windows","Version":"29.0.0"}')
    def test_windows_containers(self, command):
        with self.assertRaises(RuntimeError):
            run.check_engine(False)


if __name__ == "__main__":
    unittest.main()
