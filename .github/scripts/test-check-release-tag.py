import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).with_name('check-release-tag.sh')
SHA = 'a' * 40
TAG = 'gratis-v1.2.3'


class ReleaseTagTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.log = self.root / 'calls'
        gh = self.root / 'gh'
        gh.write_text('''#!/bin/sh
printf '%s\\n' "$*" >> "$CALL_LOG"
case "$*" in
  "api repos/owner/repo --silent") exit "${REPO_EXIT:-0}" ;;
  "api repos/owner/repo/commits/"*) printf '%s\\n' "${TAG_SHA}"; exit "${COMMIT_EXIT:-0}" ;;
  *) exit 99 ;;
esac
''')
        curl = self.root / 'curl'
        curl.write_text('''#!/bin/sh
while [ "$#" -gt 0 ]; do
  if [ "$1" = "--output" ]; then shift; output=$1; fi
  shift
done
printf '%s' "$RESPONSE" > "$output"
printf '%s' "$HTTP_STATUS"
exit "${CURL_EXIT:-0}"
''')
        gh.chmod(0o755)
        curl.chmod(0o755)

    def check(self, status='200', response=None, must_exist=False, **extra):
        if response is None:
            response = json.dumps({'ref': f'refs/tags/{TAG}', 'object': {'type': 'commit', 'sha': SHA}})
        env = {**os.environ, 'PATH': f'{self.root}:{os.environ["PATH"]}',
               'GITHUB_REPOSITORY': 'owner/repo', 'GITHUB_API_URL': 'https://api.invalid',
               'GH_TOKEN': 'test-token', 'CALL_LOG': str(self.log), 'TAG_SHA': SHA,
               'HTTP_STATUS': status, 'RESPONSE': response, **extra}
        args = ['bash', str(SCRIPT), TAG, SHA]
        if must_exist:
            args.append('--must-exist')
        return subprocess.run(args, env=env, text=True, capture_output=True)

    def test_existing_matching_tag(self):
        self.assertEqual(self.check().returncode, 0)
        self.assertIn(f'commits/{TAG}', self.log.read_text())

    def test_missing_tag(self):
        self.assertEqual(self.check('404', '{"message":"Not Found"}').returncode, 0)
        self.assertNotIn('commits/', self.log.read_text())
        self.assertNotEqual(self.check('404', '{"message":"Not Found"}', must_exist=True).returncode, 0)
        self.assertNotEqual(self.check('404', '{"message":"unavailable"}').returncode, 0)

    def test_annotated_tag_is_dereferenced(self):
        response = json.dumps({'ref': f'refs/tags/{TAG}', 'object': {'type': 'tag', 'sha': 'b' * 40}})
        self.assertEqual(self.check(response=response).returncode, 0)
        self.assertNotEqual(self.check(response=response, TAG_SHA='b' * 40).returncode, 0)

    def test_non_404_errors_fail(self):
        for status in ('401', '403', '429', '500'):
            with self.subTest(status=status):
                self.assertNotEqual(self.check(status, '{"message":"404 misleading"}').returncode, 0)

    def test_network_and_repository_failures(self):
        self.assertNotEqual(self.check(CURL_EXIT='7').returncode, 0)
        self.assertNotEqual(self.check(REPO_EXIT='1').returncode, 0)

    def test_invalid_response_and_mismatched_commit(self):
        self.assertNotEqual(self.check(response='not json').returncode, 0)
        self.assertNotEqual(self.check(response='{}').returncode, 0)
        self.assertNotEqual(self.check(TAG_SHA='b' * 40).returncode, 0)
        self.assertNotEqual(self.check(COMMIT_EXIT='1').returncode, 0)


if __name__ == '__main__':
    unittest.main()
