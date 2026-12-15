"""Run the Validate MiniLoot checks locally against the proposed commit."""

import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from prepare_update import CLOUD_ROOT, PreparationError, resolve_git


def lua51(preferred, names, environment):
    executable = shutil.which(str(preferred)) if preferred else next(
        (path for name in names if (path := shutil.which(name))), None
    )
    if not executable:
        raise ValueError(f"trusted Lua 5.1 executable unavailable: {preferred or names[0]}")
    path = Path(executable).resolve(strict=True)
    result = subprocess.run([path, "-v"], env=environment, capture_output=True, check=True, timeout=30)
    banner = (result.stdout + result.stderr).strip()
    if not re.fullmatch(rb"Lua 5\.1(?:\.\d+)?\s+Copyright\b[^\r\n]*", banner):
        raise ValueError(f"expected official Lua 5.1 at {path}, got {banner!r}")
    print(f"{path}: {banner.decode()}", flush=True)
    return path


def git_environment():
    environment = os.environ.copy()
    # Match the CI test environment. The Windows fixture mocks restore os.environ,
    # which can drop empty values from inherited command-scope Git config pairs.
    for key in tuple(environment):
        if key == "GIT_CONFIG_COUNT" or key.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_")):
            del environment[key]
    for key in ("LUA_INIT", "PYTHONPATH"):
        environment.pop(key, None)
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY"):
        if key in environment:
            raise ValueError(f"unset {key} before validating the active checkout")
    return environment


def git_output(root, executable, environment, *args):
    result = subprocess.run(
        [executable, "--no-optional-locks", "-C", root, *args],
        env=environment, capture_output=True, timeout=60,
    )
    if result.returncode:
        output = (result.stdout + result.stderr).decode(errors="replace").strip()
        raise ValueError(f"git {' '.join(args)} exited {result.returncode}: {output}")
    return result.stdout


def worktree_state(root, git):
    paths = git("ls-files", "--cached", "--others", "--exclude-standard", "-z")
    state = {}
    for name in set(paths.split(b"\0")) - {b""}:
        path = root / os.fsdecode(name)
        if path.is_symlink():
            state[name] = ("link", os.readlink(path))
        elif path.resolve().is_relative_to(root) and path.is_file():
            state[name] = ("file", path.stat().st_mode, hashlib.sha256(path.read_bytes()).digest())
        else:
            state[name] = ("absent",)
    return state


def export_tree(git, tree, destination):
    for record in git("ls-tree", "-rz", tree).split(b"\0"):
        if not record:
            continue
        entry, name = record.split(b"\t", 1)
        mode, kind, oid = entry.split()
        if kind != b"blob" or mode not in (b"100644", b"100755"):
            raise ValueError(f"unsupported staged entry: {os.fsdecode(name)} ({mode.decode()})")
        parts = os.fsdecode(name).split("/")
        if any(part.casefold() in ("", ".", "..", ".git") or "\\" in part or ":" in part
               or (os.name == "nt" and part.rstrip(" .") != part) for part in parts):
            raise ValueError(f"unsafe staged path: {name!r}")
        path = destination.joinpath(*parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as output:
            output.write(git("cat-file", "blob", oid.decode()))
        if mode == b"100755":
            path.chmod(0o755)


def snapshot_state(root):
    return {
        path.relative_to(root): (path.stat().st_mode, hashlib.sha256(path.read_bytes()).digest())
        for path in root.rglob("*") if path.is_file() and not path.is_symlink()
    }, {path.relative_to(root) for path in root.rglob("*") if path.is_symlink()}


def run_validators(root, lua, luac, environment):
    environment = dict(environment, PYTHONDONTWRITEBYTECODE="1", MINILOOT_TEST_LUAC=str(luac))
    commands = (
        (sys.executable, "-B", "-m", "unittest", "discover", "-s", "scripts/tests", "-v"),
        (lua, "scripts/tests/test_behavior.lua"),
        (sys.executable, "-B", "scripts/validate_addon.py", "--luac", luac),
    )
    for index, command in enumerate(commands):
        print("+ " + " ".join(map(str, command)), flush=True)
        if index == 0:
            result = subprocess.run(command, cwd=root, env=environment, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, timeout=600)
            output = result.stdout.decode(errors="replace")
            print(output, end="", flush=True)
            result.check_returncode()
            if not re.search(r"^Ran [1-9]\d* tests? in ", output, re.MULTILINE) or output.splitlines()[-1] != "OK":
                raise ValueError("Python suite did not complete with a nonzero test count and no skips")
        else:
            subprocess.run(command, cwd=root, env=environment, check=True, timeout=600)


def validate(root, executable, args):
    environment = git_environment()

    def git(*command, env=environment):
        return git_output(root, executable, env, *command)

    if Path(os.fsdecode(git("rev-parse", "--show-toplevel").rstrip(b"\r\n"))).resolve() != root:
        raise ValueError("run from the MiniLoot repository root")
    if git("ls-files", "--unmerged", "-z"):
        raise ValueError("resolve all conflicts before validation")
    index_path = root / os.fsdecode(git("rev-parse", "--git-path", "index").rstrip(b"\r\n"))
    index_before = index_path.read_bytes()
    head = git("rev-parse", "HEAD").strip()
    git("diff", "--no-ext-diff", "--no-textconv", "--check")
    git("diff", "--cached", "--no-ext-diff", "--no-textconv", "--check")
    with tempfile.TemporaryDirectory(prefix="miniloot-validation-") as directory:
        temporary = Path(directory)
        index_copy = temporary / "index"
        index_copy.write_bytes(index_before)
        tree = git("write-tree", env=dict(environment, GIT_INDEX_FILE=str(index_copy))).strip()
        receipt = f"{head.decode()}:{tree.decode()}"
        if args.verify:
            if args.verify != receipt or index_path.read_bytes() != index_before or git("rev-parse", "HEAD").strip() != head:
                raise ValueError("staged checkpoint changed; validate and obtain approval again")
            print(f"Staged checkpoint verified: {receipt}")
            return
        before = worktree_state(root, git)
        target = root
        if not args.worktree:
            target = temporary / "checkout"
            target.mkdir()
            export_tree(git, tree.decode(), target)
            staged_before = snapshot_state(target)
        lua = lua51(args.lua, ("lua5.1", "lua51", "lua"), environment)
        luac = lua51(args.luac, ("luac5.1", "luac51", "luac"), environment)
        print(f"Base: {head.decode()} | Python {sys.version.split()[0]}", flush=True)
        try:
            run_validators(target, lua, luac, environment)
        finally:
            if (
                index_path.read_bytes() != index_before
                or git("rev-parse", "HEAD").strip() != head
                or worktree_state(root, git) != before
                or (not args.worktree and snapshot_state(target) != staged_before)
            ):
                raise ValueError("validation changed the checkout, index or staged snapshot")
        print("Checkout, index and validation inputs preserved.")
        if args.worktree:
            print("Working tree validation passed. Stage and validate the proposed commit separately.")
        else:
            print(f"Staged validation passed: {receipt}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--worktree", action="store_true", help="preview uncommitted files; produces no staged checkpoint")
    mode.add_argument("--verify", metavar="BASE:TREE", help="recheck the staged identity from a passing validation")
    parser.add_argument("--lua", metavar="PATH", help="trusted Lua 5.1 interpreter")
    parser.add_argument("--luac", metavar="PATH", help="trusted Lua 5.1 compiler")
    parser.add_argument("--cloud-work", action="store_true", help="use the authorized Codex Cloud Git adapter")
    args = parser.parse_args()
    root = Path.cwd().resolve()
    try:
        if root != Path(__file__).resolve().parents[1]:
            raise ValueError("run from the MiniLoot repository root")
        if not args.verify and sys.version_info[:2] != (3, 12):
            raise ValueError("Validate MiniLoot requires Python 3.12")
        if args.cloud_work:
            if not sys.platform.startswith("linux") or root != CLOUD_ROOT or os.environ.get("MINILOOT_MAINTENANCE_HOST") != "codex-cloud":
                raise ValueError("--cloud-work requires the explicitly authorized canonical Codex Cloud checkout")
            os.environ["MINILOOT_TEST_CLOUD_WORK"] = "1"
        validate(root, resolve_git(root, cloud_work=args.cloud_work), args)
    except (OSError, ValueError, PreparationError, subprocess.SubprocessError) as error:
        print(f"Validation failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
