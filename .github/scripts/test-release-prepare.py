import json
import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / '.github/workflows/release.yml'
SHA = 'a' * 40


class ReleasePrepareTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.log = self.root / 'calls'
        helper = self.root / '.github/scripts/check-release-tag.sh'
        helper.parent.mkdir(parents=True)
        helper.write_text((ROOT / '.github/scripts/check-release-tag.sh').read_text())
        self.script = textwrap.dedent(
            WORKFLOW.read_text().split('        run: |\n', 1)[1].split('\n  build-koreader-plugin:', 1)[0]
        )
        self.mock('git', '''#!/bin/sh
case "$1" in
  rev-parse) printf '%s\\n' "$SOURCE_SHA" ;;
  *) exit 0 ;;
esac
''')
        self.mock('node', '''#!/bin/sh
if [ "$1" = '-p' ]; then printf '1.2.3\\n'; fi
''')
        self.mock('gh', '''#!/bin/sh
printf '%s\\n' "$*" >> "$CALL_LOG"
case "$*" in
  "api repos/readest/readest/releases/latest") printf '{"tag_name":"v1.2.3"}\\n' ;;
  "api repos/owner/repo/releases?per_page=100 --paginate --slurp") printf '%s\\n' "$RELEASES" ;;
  "api repos/owner/repo --silent") exit 0 ;;
  "api repos/owner/repo/commits/"*) printf '%s\\n' "$TAG_SHA" ;;
  "api --method POST repos/owner/repo/git/refs"*)
    [ "${CREATE_REF_FAIL:-0}" = 0 ] || exit 1
    touch "$REF_CREATED" ;;
  "release create "*) printf 'https://example.invalid/release\\n' ;;
  "api repos/owner/repo/releases/tags/"*) printf '1\\n' ;;
  "release upload "*) exit 0 ;;
  "release edit "*) exit 0 ;;
  *) exit 99 ;;
esac
''')
        self.mock('curl', '''#!/bin/sh
while [ "$#" -gt 0 ]; do
  if [ "$1" = '--output' ]; then shift; output=$1; fi
  shift
done
if [ -f "$REF_CREATED" ]; then
  printf '{"ref":"refs/tags/gratis-v1.2.3","object":{"type":"commit","sha":"%s"}}' "$SOURCE_SHA" > "$output"
  printf '200'
else
  printf '%s' "$RESPONSE" > "$output"
  printf '%s' "$HTTP_STATUS"
fi
''')

    def mock(self, name, contents):
        path = self.bin / name
        path.write_text(contents)
        path.chmod(0o755)

    def run_prepare(self, status='404', response='{"message":"Not Found"}', releases='[[]]', script=None, **extra):
        env = {**os.environ, 'PATH': f'{self.bin}:{os.environ["PATH"]}', 'GITHUB_REPOSITORY': 'owner/repo',
               'GITHUB_API_URL': 'https://api.invalid', 'GH_TOKEN': 'test-token',
               'GITHUB_OUTPUT': str(self.root / 'output'), 'CALL_LOG': str(self.log),
               'SOURCE_SHA': SHA, 'TAG_SHA': SHA, 'RELEASE_TAG': 'gratis-v1.2.3',
               'HTTP_STATUS': status, 'RESPONSE': response,
               'RELEASES': releases, 'REF_CREATED': str(self.root / 'ref-created'), **extra}
        result = subprocess.run(['bash', '-c', script or self.script], cwd=self.root, env=env, text=True, capture_output=True)
        return result, self.log.read_text() if self.log.exists() else ''

    def test_missing_tag_is_created_before_draft(self):
        result, calls = self.run_prepare()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('api --method POST repos/owner/repo/git/refs', calls)
        self.assertIn('release create gratis-v1.2.3 --draft --verify-tag', calls)
        self.assertIn('release upload', calls)

    def test_existing_draft_never_writes_release_resources(self):
        draft = json.dumps([[{'tag_name': 'gratis-v1.2.3', 'draft': True}]])
        result, calls = self.run_prepare(releases=draft)
        self.assertEqual(result.returncode, 0)
        self.assertIn('release_ready=false', (self.root / 'output').read_text())
        self.assertIn('existing draft requires manual review', result.stdout)
        self.assertNotIn('release create', calls)
        self.assertNotIn('release upload', calls)
        self.assertNotIn('api --method POST', calls)

    def test_tag_lookup_error_never_writes_release_resources(self):
        result, calls = self.run_prepare(status='403', response='{"message":"Forbidden"}')
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('release create', calls)
        self.assertNotIn('release upload', calls)
        self.assertNotIn('api --method POST', calls)

    def test_existing_tag_mismatch_never_creates_release(self):
        response = json.dumps({'ref': 'refs/tags/gratis-v1.2.3',
                               'object': {'type': 'commit', 'sha': 'b' * 40}})
        result, calls = self.run_prepare(status='200', response=response, TAG_SHA='b' * 40)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('release create', calls)
        self.assertNotIn('release upload', calls)
        self.assertNotIn('api --method POST', calls)

    def test_changed_tag_stops_before_publication(self):
        section = WORKFLOW.read_text().split('      - name: publish validated release\n', 1)[1]
        script = textwrap.dedent(section.split('        run: |\n', 1)[1].split('\n  upload-to-r2:', 1)[0])
        response = json.dumps({'ref': 'refs/tags/gratis-v1.2.3',
                               'object': {'type': 'commit', 'sha': 'b' * 40}})
        result, calls = self.run_prepare(status='200', response=response, script=script, TAG_SHA='b' * 40)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('release edit', calls)

    def test_concurrent_tag_creation_stops_before_release(self):
        result, calls = self.run_prepare(CREATE_REF_FAIL='1')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('api --method POST', calls)
        self.assertNotIn('release create', calls)
        self.assertNotIn('release upload', calls)


if __name__ == '__main__':
    unittest.main()
