import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path


WORKFLOW = Path(__file__).resolve().parents[1] / "workflows" / "sync-upstream.yml"


def git(cwd, *args, input=None):
    return subprocess.run(
        ["git", *args], cwd=cwd, input=input, text=True, check=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env={**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"},
    ).stdout.strip()


class DirectUpstreamSyncTests(unittest.TestCase):
    def test_checkout_uses_required_sync_token(self):
        workflow = WORKFLOW.read_text()
        self.assertIn("SYNC_TOKEN: ${{ secrets.UPSTREAM_SYNC_PAT }}", workflow)
        self.assertIn("token: ${{ secrets.UPSTREAM_SYNC_PAT }}", workflow)
        check = workflow.split("        run: ", 1)[1].split("\n", 1)[0]
        for token, expected in (("", 1), ("test-token", 0)):
            result = subprocess.run(
                ["bash", "-c", check], text=True, capture_output=True,
                env={**os.environ, "SYNC_TOKEN": token},
            )
            self.assertEqual(result.returncode, expected)
            self.assertNotIn("test-token", result.stdout + result.stderr)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.origin = self.root / "origin.git"
        self.upstream = self.root / "upstream.git"
        self.source = self.root / "source"
        self.runner = self.root / "runner"
        git(self.root, "init", "--bare", "--initial-branch=main", str(self.origin))
        git(self.root, "init", "--bare", "--initial-branch=main", str(self.upstream))
        git(self.root, "init", "--initial-branch=main", str(self.source))
        git(self.source, "config", "user.name", "Test")
        git(self.source, "config", "user.email", "test@example.invalid")
        self.commit("shared.txt", "base\n", "base")
        git(self.source, "remote", "add", "origin", str(self.origin))
        git(self.source, "remote", "add", "upstream", str(self.upstream))
        git(self.source, "push", "origin", "main")
        git(self.source, "push", "upstream", "main")
        git(self.root, "clone", str(self.origin), str(self.runner))
        self.script = textwrap.dedent(WORKFLOW.read_text().split("        run: |\n", 1)[1])

    def commit(self, path, content, message):
        (self.source / path).write_text(content)
        git(self.source, "add", path)
        git(self.source, "commit", "-m", message)
        return git(self.source, "rev-parse", "HEAD")

    def run_sync(self):
        return subprocess.run(
            ["bash", "-c", self.script], cwd=self.runner, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env={**os.environ, "UPSTREAM_URL": str(self.upstream),
                 "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"},
        )

    def origin_head(self):
        return git(self.root, "--git-dir", str(self.origin), "rev-parse", "refs/heads/main")

    def test_upstream_already_contained_is_noop(self):
        before = self.origin_head()
        result = self.run_sync()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("No upstream commits to merge", result.stdout)
        self.assertEqual(self.origin_head(), before)

    def test_clean_merge_preserves_parents_without_executing_candidate(self):
        base = self.commit("product.txt", "product\n", "product")
        git(self.source, "push", "origin", "main")
        git(self.source, "reset", "--hard", "HEAD^")
        marker = self.root / "executed"
        upstream = self.commit("candidate.sh", f"#!/bin/sh\ntouch '{marker}'\n", "upstream")
        git(self.source, "push", "upstream", "main")
        result = self.run_sync()
        self.assertEqual(result.returncode, 0, result.stderr)
        merge = self.origin_head()
        self.assertEqual(git(self.root, "--git-dir", str(self.origin), "show", "-s", "--format=%P", merge), f"{base} {upstream}")
        self.assertEqual(git(self.root, "--git-dir", str(self.origin), "show", f"{merge}:product.txt"), "product")
        self.assertFalse(marker.exists())
        self.assertFalse((self.runner / "candidate.sh").exists())
        self.assertNotIn("--force", self.script)
        self.assertNotIn("-f ", self.script)

    def test_conflict_does_not_update_origin(self):
        base = self.commit("shared.txt", "product\n", "product")
        git(self.source, "push", "origin", "main")
        git(self.source, "reset", "--hard", "HEAD^")
        self.commit("shared.txt", "upstream\n", "upstream")
        git(self.source, "push", "upstream", "main")
        result = self.run_sync()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("merge failed or has conflicts", result.stdout)
        self.assertEqual(self.origin_head(), base)

    def test_next_sync_after_manual_resolution_keeps_the_fork_change(self):
        product = self.commit("shared.txt", "product\n", "product")
        git(self.source, "push", "origin", "main")
        git(self.source, "checkout", "-b", "upstream-main", "HEAD^")
        upstream = self.commit("shared.txt", "upstream\n", "upstream")
        git(self.source, "push", "upstream", "HEAD:main")
        self.assertNotEqual(self.run_sync().returncode, 0)

        # The conflict was resolved on main by keeping our file and both parents.
        tree = git(self.source, "rev-parse", f"{product}^{{tree}}")
        resolved = git(self.source, "commit-tree", tree, "-p", product, "-p", upstream, "-m", "resolve")
        git(self.source, "push", "origin", f"{resolved}:main")
        self.assertIn("No upstream commits to merge", self.run_sync().stdout)

        next_upstream = self.commit("other.txt", "next\n", "next")
        git(self.source, "push", "upstream", "HEAD:main")
        result = self.run_sync()
        self.assertEqual(result.returncode, 0, result.stderr)
        head = self.origin_head()
        self.assertEqual(git(self.origin, "show", "-s", "--format=%P", head), f"{resolved} {next_upstream}")
        self.assertEqual(git(self.origin, "show", f"{head}:shared.txt"), "product")
        self.assertEqual(git(self.origin, "show", f"{head}:other.txt"), "next")

    def test_concurrent_update_rejects_non_fast_forward_push(self):
        base = self.origin_head()
        self.commit("candidate.txt", "upstream\n", "upstream")
        git(self.source, "push", "upstream", "main")
        git(self.source, "reset", "--hard", base)
        advanced = self.commit("other.txt", "concurrent\n", "concurrent")
        git(self.source, "push", "origin", "HEAD:refs/heads/concurrent")
        hook = self.runner / ".git" / "hooks" / "pre-push"
        hook.write_text(f"#!/bin/sh\ngit --git-dir='{self.origin}' update-ref refs/heads/main {advanced} {base}\n")
        hook.chmod(0o755)
        result = self.run_sync()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.origin_head(), advanced)
        self.assertIn("rejected", result.stderr)


if __name__ == "__main__":
    unittest.main()
