import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / '.github/scripts/prepare-release.sh'
SHA = 'a' * 40


class ReleasePrepareTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.log = self.root / 'calls'
        self.app = self.root / 'apps/readest-app'
        self.app.mkdir(parents=True)
        (self.app / 'release-notes.json').write_text(json.dumps({
            'releases': {'1.2.3': {'notes': ['First', 'Second']}},
        }))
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
        self.mock('gh', '''#!/bin/sh
printf '%s\\n' "$*" >> "$CALL_LOG"
case "$*" in
  "api repos/readest/readest/releases/latest")
    [ -z "${RELEASE_CREATE_TOKEN:-}" ] && [ "$GH_TOKEN" = "test-token" ] || exit 98
    printf '{"tag_name":"%s"}\\n' "${UPSTREAM_TAG:-v1.2.3}" ;;
  "api repos/owner/repo/releases?per_page=100 --paginate --slurp")
    [ "${RELEASE_LOOKUP_FAIL:-0}" = 0 ] || exit 1
    if [ -f "$DRAFT_CREATED" ]; then
      printf '%s\\n' "$CREATED_RELEASES"
    else
      printf '%s\\n' "$RELEASES"
    fi ;;
  "api repos/owner/repo/releases/"*"/assets?per_page=100 --paginate --slurp")
    [ "${ASSET_LOOKUP_FAIL:-0}" = 0 ] || exit 1
    printf '%s\\n' "$ASSETS" ;;
  "api repos/owner/repo --silent") exit 0 ;;
  "api repos/owner/repo/commits/"*) printf '%s\\n' "$TAG_SHA" ;;
  "api --method POST repos/owner/repo/git/refs"*)
    [ "$GH_TOKEN" = "release-token" ] || exit 98
    [ "${CREATE_REF_FAIL:-0}" = 0 ] || exit 1
    touch "$REF_CREATED" ;;
  "release create "*)
    [ "$GH_TOKEN" = "release-token" ] || exit 98
    touch "$DRAFT_CREATED" ;;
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

    def run_prepare(self, status='404', response='{"message":"Not Found"}', releases='[[]]', **extra):
        env = {**os.environ, 'PATH': f'{self.bin}:{os.environ["PATH"]}', 'GITHUB_REPOSITORY': 'owner/repo',
               'GITHUB_API_URL': 'https://api.invalid', 'GH_TOKEN': 'test-token',
               'RELEASE_CREATE_TOKEN': 'release-token',
               'GITHUB_OUTPUT': str(self.root / 'output'), 'CALL_LOG': str(self.log),
               'SOURCE_SHA': SHA, 'MAIN_SHA': SHA, 'UPSTREAM_SHA': SHA, 'TAG_SHA': SHA,
               'CURRENT_VERSION': '1.2.3', 'TAG_VERSION': '1.2.3', 'UPSTREAM_TAG': 'v1.2.3', 'ASSETS': '[[]]',
               'HTTP_STATUS': status, 'RESPONSE': response,
               'RELEASES': releases, 'REF_CREATED': str(self.root / 'ref-created'),
               'DRAFT_CREATED': str(self.root / 'draft-created'),
               'CREATED_RELEASES': '[[{"id":1,"tag_name":"gratis-v1.2.3","draft":true}]]', **extra}
        (self.app / 'package.json').write_text(json.dumps({'version': env['CURRENT_VERSION']}))
        result = subprocess.run(['bash', SCRIPT], cwd=self.root, env=env, text=True, capture_output=True)
        return result, self.log.read_text() if self.log.exists() else ''

    def test_skip_unmatched_main_and_unmerged_release(self):
        for case in ({'CURRENT_VERSION': '1.2.4'}, {'UPSTREAM_IS_MAIN_ANCESTOR': '0'}):
            with self.subTest(case=case):
                result, calls = self.run_prepare(**case)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('release_ready=false', (self.root / 'output').read_text())
                self.assertNotIn('release create', calls)
                self.assertNotIn('api --method POST', calls)

    def test_invalid_release_lookup_never_creates_a_draft(self):
        duplicate = {'id': 42, 'tag_name': 'gratis-v1.2.3', 'draft': True}
        for case in ({'RELEASE_LOOKUP_FAIL': '1'}, {'RELEASES': ''}, {'RELEASES': 'null'}, {'RELEASES': '[]'}, {'RELEASES': '[[{}]]'},
                     {'RELEASES': json.dumps([[duplicate], [duplicate]])},
                     {'RELEASES': '[[{"tag_name":"gratis-v1.2.3"}]]'},
                     {'UPSTREAM_TAG': 'v1.2.3-beta'}, {'RELEASE_CREATE_TOKEN': ''}):
            with self.subTest(case=case):
                result, calls = self.run_prepare(**case)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn('release create', calls)
                self.assertNotIn('api --method POST', calls)

    def test_draft_must_be_confirmed_after_creation(self):
        result, calls = self.run_prepare(CREATED_RELEASES='[[]]')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('release create', calls)
        self.assertFalse((self.root / 'output').exists())

    def test_missing_tag_is_created_before_draft(self):
        result, calls = self.run_prepare()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('api --method POST repos/owner/repo/git/refs', calls)
        self.assertIn('release create gratis-v1.2.3 --draft --verify-tag', calls)
        self.assertIn('1. First\n2. Second', calls)
        self.assertNotIn('release upload', calls)
        self.assertEqual((self.root / 'output').read_text().splitlines(), [
            'release_ready=true', 'release_id=1', 'release_tag=gratis-v1.2.3',
            'release_version=1.2.3', f'source_sha={SHA}',
        ])

    def test_existing_empty_draft_resumes_from_tag_sha(self):
        tag_sha = 'b' * 40
        draft = json.dumps([[{
            'id': 123,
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
        self.assertIn('release_id=123', output)
        self.assertNotIn('release upload', calls)
        self.assertNotIn('release create', calls)
        self.assertNotIn('api --method POST', calls)

    def test_existing_draft_with_assets_does_not_overwrite(self):
        draft = json.dumps([[{'id': 123, 'tag_name': 'gratis-v1.2.3', 'draft': True}]])
        result, calls = self.run_prepare(releases=draft, ASSETS='[[{"name":"existing.apk"}]]')
        self.assertEqual(result.returncode, 0)
        self.assertIn('release_ready=false', (self.root / 'output').read_text())
        self.assertNotIn('release upload', calls)
        self.assertNotIn('release create', calls)
        self.assertNotIn('api --method POST', calls)
        self.assertNotIn('/commits/', calls)

    def test_existing_draft_with_wrong_source_is_rejected(self):
        draft = json.dumps([[{'id': 123, 'tag_name': 'gratis-v1.2.3', 'draft': True}]])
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
        draft = json.dumps([[{'id': 123, 'tag_name': 'gratis-v1.2.3', 'draft': True}]])
        tag_ref = json.dumps({'ref': 'refs/tags/gratis-v1.2.3',
                              'object': {'type': 'commit', 'sha': SHA}})
        result, calls = self.run_prepare(status='200', response=tag_ref, releases=draft, TAG_VERSION='0.9.9')
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('release upload', calls)
        self.assertNotIn('release create', calls)

    def test_existing_draft_without_upstream_ancestor_is_rejected(self):
        draft = json.dumps([[{'id': 123, 'tag_name': 'gratis-v1.2.3', 'draft': True}]])
        tag_ref = json.dumps({'ref': 'refs/tags/gratis-v1.2.3',
                              'object': {'type': 'commit', 'sha': SHA}})
        result, calls = self.run_prepare(
            status='200', response=tag_ref, releases=draft, MAIN_SHA='c' * 40, UPSTREAM_SHA='d' * 40, UPSTREAM_IS_TAG_ANCESTOR='0',
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('release upload', calls)
        self.assertNotIn('release create', calls)

    def test_existing_draft_asset_lookup_error_fails_closed(self):
        draft = json.dumps([[{'id': 123, 'tag_name': 'gratis-v1.2.3', 'draft': True}]])
        result, calls = self.run_prepare(releases=draft, ASSET_LOOKUP_FAIL='1')
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('release upload', calls)
        self.assertNotIn('release create', calls)

    def test_published_release_is_a_noop(self):
        published = json.dumps([[{'id': 123, 'tag_name': 'gratis-v1.2.3', 'draft': False}]])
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

    def test_concurrent_tag_creation_stops_before_release(self):
        result, calls = self.run_prepare(CREATE_REF_FAIL='1')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('api --method POST', calls)
        self.assertNotIn('release create', calls)
        self.assertNotIn('release upload', calls)


if __name__ == '__main__':
    unittest.main()
