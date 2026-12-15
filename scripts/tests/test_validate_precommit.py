"""Use a disposable Git index to exercise pre-commit validation boundaries."""

import contextlib
import io
import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_prepare_update import NATIVE_GIT
import validate_precommit as checkpoint


class PrecommitTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.git("init", "-b", "new-features")
        self.git("config", "user.name", "Workflow Test")
        self.git("config", "user.email", "test@example.invalid")
        self.source = self.root / "utils.lua"
        self.source.write_bytes(b"return math.abs(-1)\n")
        (self.root / "dependency.lua").write_bytes(b"return true\n")
        self.git("add", "--", "utils.lua", "dependency.lua")
        self.git("commit", "-m", "Fixture")
        self.args = SimpleNamespace(lua=None, luac=None, worktree=False, verify=None)

    def git(self, *args):
        environment = dict(checkpoint.git_environment(), GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        return checkpoint.git_output(self.root, NATIVE_GIT, environment, *args)

    def validate(self, run_validators):
        output = io.StringIO()
        with (patch.object(checkpoint, "lua51", return_value=Path("fixture-lua")),
              patch.object(checkpoint, "run_validators", side_effect=run_validators),
              contextlib.redirect_stdout(output)):
            result = checkpoint.validate(self.root, NATIVE_GIT, self.args)
        return result, output.getvalue()

    def test_exact_staged_contents_and_receipt_invalidation(self):
        self.source.write_bytes(b"return math.abs(-2)\n")
        self.git("add", "--", "utils.lua")
        self.source.write_bytes(b"return math.abs(-3)\n")
        (self.root / "untracked.lua").write_bytes(b"error('not staged')\n")

        def check_snapshot(root, *_):
            self.assertEqual((root / "utils.lua").read_bytes(), b"return math.abs(-2)\n")
            self.assertEqual((root / "dependency.lua").read_bytes(), b"return true\n")
            self.assertFalse((root / "untracked.lua").exists())

        _, output = self.validate(check_snapshot)
        self.args.verify = output.split("Staged validation passed: ")[1].strip()
        self.validate(lambda *_: self.fail("verification must not run the suite"))
        self.git("add", "--", "utils.lua")
        with self.assertRaisesRegex(ValueError, "checkpoint changed"):
            self.validate(lambda *_: self.fail("stale checkpoint must not run the suite"))

    def test_failing_validator_cannot_authorize_commit(self):
        self.source.write_bytes(b"return abs(-1)\n")
        self.git("add", "--", "utils.lua")
        self.source.write_bytes(b"return math.abs(-1)\n")

        def fail_on_staged_behavior(root, *_):
            self.assertEqual((root / "utils.lua").read_bytes(), b"return abs(-1)\n")
            raise subprocess.CalledProcessError(1, ["lua5.1", "scripts/tests/test_behavior.lua"])

        with self.assertRaises(subprocess.CalledProcessError):
            self.validate(fail_on_staged_behavior)

    def test_validator_cannot_modify_the_snapshot(self):
        def change_snapshot(root, *_):
            (root / "dependency.lua").write_bytes(b"return false\n")

        with self.assertRaisesRegex(ValueError, "validation changed"):
            self.validate(change_snapshot)
