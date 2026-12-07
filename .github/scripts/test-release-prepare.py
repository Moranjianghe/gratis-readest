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
  rev-parse)
    if [ "$2" = 'FETCH_HEAD^{commit}' ]; then printf '%s\\n' "$UPSTREAM_SHA"; else printf '%s\\n' "$MAIN_SHA"; fi ;;
  show) printf '{"version":"%s"}\\n' "$TAG_VERSION" ;;
  merge-base)
    if [ "$3" = "$UPSTREAM_SHA" ] && [ "$4" = "$MAIN_SHA" ]; then [ "${UPSTREAM_IS_MAIN_ANCESTOR:-1}" = 1 ];
    elif [ "$3" = "$UPSTREAM_SHA" ] && [ "$4" = "$TAG_SHA" ]; then [ "${UPSTREAM_IS_TAG_ANCESTOR:-1}" = 1 ];
    elif [ "$3" = "$TAG_SHA" ] && [ "$4" = "$MAIN_SHA" ]; then [ "${TAG_IS_MAIN_ANCESTOR:-1}" = 1 ];
    else exit 1; fi ;;
  *) exit 0 ;;
esac
''')
        self.mock('node', '''#!/bin/sh
if [ "$1" = '-p' ]; then printf '%s\\n' "$CURRENT_VERSION"; else cat >/dev/null; printf '%s\\n' "$TAG_VERSION"; fi
''')
        self.mock('gh', '''#!/bin/sh
printf '%s\\n' "$*" >> "$CALL_LOG"
case "$*" in
  "api repos/readest/readest/releases/latest") printf '{"tag_name":"v1.2.3"}\\n' ;;
  "api repos/owner/repo/releases?per_page=100 --paginate --slurp") printf '%s\\n' "$RELEASES" ;;
  "api repos/owner/repo/releases/"*"/assets?per_page=100 --paginate --slurp")
    [ "${ASSET_LOOKUP_FAIL:-0}" = 0 ] || exit 1
    printf '%s\\n' "$ASSETS" ;;
  "api repos/owner/repo --silent") exit 0 ;;
  "api repos/owner/repo/commits/"*) printf '%s\\n' "$TAG_SHA" ;;
  "api --method POST repos/owner/repo/git/refs"*)
    [ "$GH_TOKEN" = "$RELEASE_CREATE_TOKEN" ] || exit 98
    [ "${CREATE_REF_FAIL:-0}" = 0 ] || exit 1
    touch "$REF_CREATED" ;;
  "release create "*)
    [ "$GH_TOKEN" = "$RELEASE_CREATE_TOKEN" ] || exit 98
    printf 'https://example.invalid/release\\n' ;;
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
               'RELEASE_CREATE_TOKEN': 'release-token',
               'GITHUB_OUTPUT': str(self.root / 'output'), 'CALL_LOG': str(self.log),
               'SOURCE_SHA': SHA, 'MAIN_SHA': SHA, 'UPSTREAM_SHA': SHA, 'TAG_SHA': SHA,
               'CURRENT_VERSION': '1.2.3', 'TAG_VERSION': '1.2.3', 'ASSETS': '[[]]',
               'RELEASE_TAG': 'gratis-v1.2.3',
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

    def test_existing_empty_draft_resumes_from_tag_sha(self):
        tag_sha = 'b' * 40
        draft = json.dumps([[{
            'id': 471808956,
            'tag_name': 'gratis-v1.2.3',
            'draft': True,
            'name': 'Gratis Readest 1.2.3',
            'html_url': 'https://example.invalid/draft',
            'body': 'Existing draft',
        }]])
        tag_ref = json.dumps({'ref': 'refs/tags/gratis-v1.2.3',
                              'object': {'type': 'commit', 'sha': tag_sha}})
        result, calls = self.run_prepare(
            status='200', response=tag_ref, releases=draft,
            MAIN_SHA='c' * 40, TAG_SHA=tag_sha, UPSTREAM_SHA=SHA,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        output = (self.root / 'output').read_text()
        self.assertIn('release_ready=true', output)
        self.assertIn(f'source_sha={tag_sha}', output)
        self.assertIn('release_id=471808956', output)
        self.assertIn('release upload gratis-v1.2.3 latest.json', calls)
        self.assertNotIn('release create', calls)
        self.assertNotIn('api --method POST', calls)

    def test_existing_draft_with_assets_does_not_overwrite(self):
        draft = json.dumps([[{'id': 471808956, 'tag_name': 'gratis-v1.2.3', 'draft': True}]])
        result, calls = self.run_prepare(releases=draft, ASSETS='[[{"name":"existing.apk"}]]')
        self.assertEqual(result.returncode, 0)
        self.assertIn('release_ready=false', (self.root / 'output').read_text())
        self.assertNotIn('release upload', calls)
        self.assertNotIn('release create', calls)
        self.assertNotIn('api --method POST', calls)

    def test_existing_draft_with_wrong_source_is_rejected(self):
        draft = json.dumps([[{'id': 471808956, 'tag_name': 'gratis-v1.2.3', 'draft': True}]])
        tag_ref = json.dumps({'ref': 'refs/tags/gratis-v1.2.3',
                              'object': {'type': 'commit', 'sha': 'b' * 40}})
        result, calls = self.run_prepare(
            status='200', response=tag_ref, releases=draft,
            MAIN_SHA='c' * 40, TAG_SHA='b' * 40, TAG_IS_MAIN_ANCESTOR='0',
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('release upload', calls)
        self.assertNotIn('release create', calls)

    def test_existing_draft_with_wrong_version_is_rejected(self):
        draft = json.dumps([[{'id': 471808956, 'tag_name': 'gratis-v1.2.3', 'draft': True}]])
        tag_ref = json.dumps({'ref': 'refs/tags/gratis-v1.2.3',
                              'object': {'type': 'commit', 'sha': SHA}})
        result, calls = self.run_prepare(status='200', response=tag_ref, releases=draft, TAG_VERSION='0.9.9')
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('release upload', calls)
        self.assertNotIn('release create', calls)

    def test_existing_draft_without_upstream_ancestor_is_rejected(self):
        draft = json.dumps([[{'id': 471808956, 'tag_name': 'gratis-v1.2.3', 'draft': True}]])
        tag_ref = json.dumps({'ref': 'refs/tags/gratis-v1.2.3',
                              'object': {'type': 'commit', 'sha': SHA}})
        result, calls = self.run_prepare(
            status='200', response=tag_ref, releases=draft, UPSTREAM_IS_TAG_ANCESTOR='0',
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('release upload', calls)
        self.assertNotIn('release create', calls)

    def test_existing_draft_asset_lookup_error_fails_closed(self):
        draft = json.dumps([[{'id': 471808956, 'tag_name': 'gratis-v1.2.3', 'draft': True}]])
        result, calls = self.run_prepare(releases=draft, ASSET_LOOKUP_FAIL='1')
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('release upload', calls)
        self.assertNotIn('release create', calls)

    def test_published_release_is_a_noop(self):
        published = json.dumps([[{'id': 471808956, 'tag_name': 'gratis-v1.2.3', 'draft': False}]])
        result, calls = self.run_prepare(releases=published)
        self.assertEqual(result.returncode, 0)
        self.assertIn('release_ready=false', (self.root / 'output').read_text())
        self.assertNotIn('release upload', calls)
        self.assertNotIn('release create', calls)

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
