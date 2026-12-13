import json
import os
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import nightly_check as nightly


NOW = datetime(2026, 2, 1, 7, tzinfo=timezone.utc)
SHA = 'a' * 40
RUN = dict(id=42, conclusion='success', head_sha=SHA, head_branch='main', created_at='2026-02-01T06:12:34Z')
PLATFORMS = (
    'android-universal', 'android-arm64', 'linux-x86_64-arch',
    'linux-x86_64-deb', 'linux-x86_64-rpm', 'linux-x86_64-appimage',
    'linux-aarch64-deb', 'linux-aarch64-rpm', 'linux-aarch64-appimage',
    'windows-x86_64-installer', 'windows-x86_64-portable',
    'windows-aarch64-installer', 'windows-aarch64-portable',
)


class NightlyTests(unittest.TestCase):
    def setUp(self):
        self.assets = [dict(name=f'nightly-1.2.3-2026020114-{name}', expired=False, size_in_bytes=50)
                       for name in PLATFORMS]

    def check(self, run=RUN):
        responses = [json.dumps({'workflow_runs': [run]}), json.dumps({'artifacts': self.assets})]
        with patch.object(subprocess, 'check_output', side_effect=responses) as api:
            result = nightly.recent_build('owner/repo', SHA, NOW)
            self.assertIn('head_sha=' + SHA, api.call_args_list[0].args[0][2])
            return result

    def test_complete_recent_build_qualifies(self):
        self.assertEqual(self.check(), 42)

    def test_other_commits_branches_failures_and_old_builds_do_not_qualify(self):
        for change in ({'head_sha': 'b' * 40}, {'head_branch': 'other'}, {'conclusion': 'failure'},
                       {'created_at': '2026-01-31T19:00:00Z'}):
            with self.subTest(change=change):
                self.assertIsNone(self.check({**RUN, **change}))

    def test_missing_expired_empty_or_mixed_artifacts_are_not_reused(self):
        for change in ({'expired': True}, {'size_in_bytes': 0}, {'name': 'nightly-1.2.3-2026020115-android-arm64'}):
            with self.subTest(change=change), patch.dict(self.assets[1], change):
                self.assertIsNone(self.check())
        self.assets.pop()
        self.assertIsNone(self.check())

    def test_only_schedules_may_skip_and_lookup_failure_still_builds(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory, 'outputs')
            env = dict(GITHUB_REPOSITORY='owner/repo', GITHUB_SHA=SHA, GITHUB_OUTPUT=str(output))
            with patch.dict(os.environ, env), patch.object(nightly, 'recent_build', return_value=42) as lookup:
                for event in ('push', 'workflow_dispatch'):
                    os.environ['GITHUB_EVENT_NAME'] = event
                    nightly.main()
                lookup.assert_not_called()
                os.environ['GITHUB_EVENT_NAME'] = 'schedule'
                lookup.side_effect = subprocess.CalledProcessError(1, 'gh')
                with patch('builtins.print') as warning:
                    nightly.main()
                    self.assertIn('::warning::', warning.call_args.args[0])
                self.assertFalse(output.exists())
                lookup.side_effect = None
                nightly.main()
                self.assertEqual(output.read_text(), 'skip_build=true\n')


if __name__ == '__main__':
    unittest.main()
