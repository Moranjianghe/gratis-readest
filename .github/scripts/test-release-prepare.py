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
  "api repos/readest/readest/releases/latest") printf '{"tag_name":"%s"}\\n' "${UPSTREAM_TAG:-v1.2.3}" ;;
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
               'CURRENT_VERSION': '1.2.3', 'TAG_VERSION': '1.2.3', 'UPSTREAM_TAG': 'v1.2.3', 'ASSETS': '[[]]',
               'RELEASE_TAG': 'gratis-v1.2.3',
               'HTTP_STATUS': status, 'RESPONSE': response,
               'RELEASES': releases, 'REF_CREATED': str(self.root / 'ref-created'),
               'ANDROID_ONLY_RESUME': 'false', 'GITHUB_EVENT_NAME': 'workflow_dispatch',
               'GITHUB_REF': 'refs/heads/main', **extra}
        result = subprocess.run(['bash', '-c', script or self.script], cwd=self.root, env=env, text=True, capture_output=True)
        return result, self.log.read_text() if self.log.exists() else ''

    def resume_release(self, **overrides):
        release = {
            'id': 471808956,
            'tag_name': 'gratis-v0.12.26',
            'draft': True,
            'name': 'Gratis Readest 0.12.26',
            'html_url': 'https://example.invalid/draft',
            'body': 'Existing draft',
        }
        assets = [
            'gratis-readest-0.12.26-11.1-x86_64.pkg.tar.zst',
            'Gratis.Readest-0.12.26-1.aarch64.rpm', 'Gratis.Readest-0.12.26-1.aarch64.rpm.sig',
            'Gratis.Readest-0.12.26-1.x86_64.rpm', 'Gratis.Readest-0.12.26-1.x86_64.rpm.sig',
            'Gratis.Readest_0.12.26_aarch64.AppImage', 'Gratis.Readest_0.12.26_aarch64.AppImage.sig',
            'Gratis.Readest_0.12.26_amd64.AppImage', 'Gratis.Readest_0.12.26_amd64.AppImage.sig',
            'Gratis.Readest_0.12.26_amd64.deb', 'Gratis.Readest_0.12.26_amd64.deb.sig',
            'Gratis.Readest_0.12.26_arm64.deb', 'Gratis.Readest_0.12.26_arm64.deb.sig',
            'Gratis.Readest_0.12.26_arm64-setup.exe', 'Gratis.Readest_0.12.26_arm64-setup.exe.sig',
            'Gratis.Readest_0.12.26_x64-setup.exe', 'Gratis.Readest_0.12.26_x64-setup.exe.sig',
            'Readest-0.12.26-1.koplugin.zip',
            'Readest-0.12.26.calibre-plugin.zip',
            'Readest-0.12.26.crosspoint-plugin.zip',
            'Readest_0.12.26_arm64-portable.exe', 'Readest_0.12.26_arm64-portable.exe.sig',
            'Readest_0.12.26_x64-portable.exe', 'Readest_0.12.26_x64-portable.exe.sig',
            'latest.json', 'send-to-readest-0.2.1.zip',
        ]
        android_assets = [
            f'Readest_0.12.26_{arch}.apk{suffix}'
            for arch in ('arm64', 'armv7', 'legacy')
            for suffix in ('', '.sig')
        ]
        return release, assets, android_assets, {
            'ANDROID_ONLY_RESUME': 'true',
            'UPSTREAM_TAG': 'v0.12.26',
            'CURRENT_VERSION': '0.12.26',
            'TAG_VERSION': '0.12.26',
            'RELEASE_TAG': 'gratis-v0.12.26',
            'TAG_SHA': '4e516dd3c7d38b9cd115c161717113f3c0673352',
            'SOURCE_SHA': '4e516dd3c7d38b9cd115c161717113f3c0673352',
            'UPSTREAM_SHA': 'd' * 40,
            'MAIN_SHA': 'c' * 40,
            'ASSETS': json.dumps([[{'name': name} for name in assets]]),
            'RELEASES': json.dumps([[release]]),
            **overrides,
        }

    def output_values(self):
        return dict(line.split('=', 1) for line in (self.root / 'output').read_text().splitlines() if '=' in line)

    def test_android_only_resume_reuses_populated_draft_and_selects_android_matrix(self):
        _, existing_assets, android_assets, env = self.resume_release()
        env['ASSETS'] = json.dumps([[{'name': name} for name in existing_assets + android_assets[:2]]])
        sha = env['TAG_SHA']
        tag_ref = json.dumps({'ref': 'refs/tags/gratis-v0.12.26',
                              'object': {'type': 'commit', 'sha': sha}})
        result, calls = self.run_prepare(status='200', response=tag_ref, **env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        output = self.output_values()
        self.assertEqual(output['release_ready'], 'true')
        self.assertEqual(output['android_only_resume'], 'true')
        self.assertEqual(output['release_id'], '471808956')
        self.assertEqual(output['source_sha'], sha)
        matrix = json.loads(output['build_matrix'])
        self.assertEqual([item['arch'] for item in matrix], ['arm64', 'armv7', 'legacy'])
        self.assertTrue(all(item['release'] == 'android' for item in matrix))
        self.assertNotIn('release upload', calls)
        self.assertNotIn('release create', calls)
        self.assertNotIn('api --method POST', calls)

    def test_normal_release_keeps_full_matrix(self):
        result, _ = self.run_prepare()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        matrix = json.loads(self.output_values()['build_matrix'])
        self.assertEqual(len(matrix), 7)
        self.assertEqual(sum(item['release'] == 'android' for item in matrix), 3)

    def test_android_only_resume_rejects_non_main_or_non_dispatch_run(self):
        for extra in ({'GITHUB_REF': 'refs/heads/automation/mainline'},
                      {'GITHUB_EVENT_NAME': 'schedule'}):
            with self.subTest(extra=extra):
                env = self.resume_release()[3]
                env.update(extra)
                result, calls = self.run_prepare(**env)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn('release create', calls)
                self.assertNotIn('release upload', calls)

    def test_android_only_resume_rejects_wrong_draft_id_or_missing_draft(self):
        for release_override in (
            {'id': 42},
            None,
        ):
            with self.subTest(release_override=release_override):
                release, _, _, env = self.resume_release()
                if release_override is None:
                    env['RELEASES'] = '[[]]'
                else:
                    env['RELEASES'] = json.dumps([[{**release, **release_override}]])
                tag_ref = json.dumps({'ref': 'refs/tags/gratis-v0.12.26',
                                      'object': {'type': 'commit', 'sha': env['TAG_SHA']}})
                result, calls = self.run_prepare(status='200', response=tag_ref, **env)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn('release create', calls)
                self.assertNotIn('release upload', calls)
                self.assertNotIn('api --method POST', calls)

    def test_android_only_resume_rejects_wrong_tag(self):
        _, _, _, env = self.resume_release(RELEASE_TAG='gratis-v0.12.25')
        result, calls = self.run_prepare(**env)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('release create', calls)
        self.assertNotIn('release upload', calls)
        self.assertNotIn('api --method POST', calls)

    def test_android_only_resume_rejects_wrong_tag_sha_or_version(self):
        for override in ({'TAG_SHA': 'b' * 40}, {'TAG_VERSION': '0.12.25'}):
            with self.subTest(override=override):
                _, _, _, env = self.resume_release(**override)
                tag_ref = json.dumps({'ref': 'refs/tags/gratis-v0.12.26',
                                      'object': {'type': 'commit', 'sha': env['TAG_SHA']}})
                result, calls = self.run_prepare(status='200', response=tag_ref, **env)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn('release create', calls)
                self.assertNotIn('release upload', calls)

    def test_android_only_resume_rejects_wrong_ancestry(self):
        for override in ({'UPSTREAM_IS_TAG_ANCESTOR': '0'}, {'TAG_IS_MAIN_ANCESTOR': '0'}):
            with self.subTest(override=override):
                _, _, _, env = self.resume_release(**override)
                tag_ref = json.dumps({'ref': 'refs/tags/gratis-v0.12.26',
                                      'object': {'type': 'commit', 'sha': env['TAG_SHA']}})
                result, calls = self.run_prepare(status='200', response=tag_ref, **env)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn('release create', calls)
                self.assertNotIn('release upload', calls)

    def test_android_only_resume_rejects_missing_or_unexpected_assets(self):
        release, assets, android_assets, env = self.resume_release()
        for names in (assets[:-1], assets + ['unexpected.zip'], assets + [android_assets[0]]):
            with self.subTest(asset_count=len(names)):
                self.log.unlink(missing_ok=True)
                current = dict(env)
                current['RELEASES'] = json.dumps([[release]])
                current['ASSETS'] = json.dumps([[{'name': name} for name in names]])
                sha = current['TAG_SHA']
                tag_ref = json.dumps({'ref': 'refs/tags/gratis-v0.12.26',
                                      'object': {'type': 'commit', 'sha': sha}})
                result, calls = self.run_prepare(status='200', response=tag_ref, **current)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn('release upload', calls)
                self.assertNotIn('release create', calls)

    def test_android_only_resume_asset_lookup_error_fails_closed(self):
        _, _, _, env = self.resume_release(ASSET_LOOKUP_FAIL='1')
        result, calls = self.run_prepare(**env)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('release upload', calls)
        self.assertNotIn('release create', calls)

    def test_published_release_is_not_resumed(self):
        release, _, _, env = self.resume_release()
        env['RELEASES'] = json.dumps([[{**release, 'draft': False}]])
        result, calls = self.run_prepare(**env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.output_values()['release_ready'], 'false')
        self.assertNotIn('release upload', calls)
        self.assertNotIn('release create', calls)

    def test_release_with_missing_draft_state_fails_closed(self):
        release, _, _, env = self.resume_release()
        release.pop('draft')
        env['RELEASES'] = json.dumps([[release]])
        result, calls = self.run_prepare(**env)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('/assets?', calls)
        self.assertNotIn('release upload', calls)
        self.assertNotIn('release create', calls)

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

    def test_final_validation_accepts_actual_windows_installer_names(self):
        _, existing_assets, android_assets, _ = self.resume_release()
        assets = existing_assets + android_assets + ['release-notes.json']
        keys = [
            'android-arm64', 'android-armv7', 'android-legacy', 'android-universal',
            'windows-x86_64', 'windows-aarch64', 'windows-x86_64-portable',
            'windows-aarch64-portable', 'linux-x86_64-appimage', 'linux-aarch64-appimage',
        ]
        manifest = {'version': '0.12.26', 'platforms': {
            key: {'url': 'https://example.invalid/asset', 'signature': 'signature'} for key in keys
        }}
        self.mock('gh', '''#!/bin/sh
case "$1" in
  release) printf '%s\\n' "$MANIFEST" > latest.json ;;
  api) printf '%s\\n' "$ASSET_NAMES" ;;
  *) exit 1 ;;
esac
''')
        section = WORKFLOW.read_text().split('      - name: verify draft assets and updater manifest\n', 1)[1]
        script = textwrap.dedent(section.split('        run: |\n', 1)[1].split('\n      - name: publish validated release', 1)[0])
        env = {**os.environ, 'PATH': f'{self.bin}:{os.environ["PATH"]}',
               'GITHUB_REPOSITORY': 'owner/repo', 'RELEASE_ID': '471808956',
               'RELEASE_TAG': 'gratis-v0.12.26', 'RELEASE_VERSION': '0.12.26',
               'MANIFEST': json.dumps(manifest), 'ASSET_NAMES': '\n'.join(assets)}
        result = subprocess.run(['bash', '-c', script], cwd=self.root, env=env, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for missing in ('Gratis.Readest_0.12.26_x64-setup.exe', 'Gratis.Readest_0.12.26_arm64-setup.exe.sig'):
            with self.subTest(missing=missing):
                env['ASSET_NAMES'] = '\n'.join(name for name in assets if name != missing)
                result = subprocess.run(['bash', '-c', script], cwd=self.root, env=env, text=True, capture_output=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(f'missing release asset: {missing}', result.stdout)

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
