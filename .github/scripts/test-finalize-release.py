import base64
import hashlib
import json
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

import finalize_release as release


REPO = 'owner/repo'
TAG = 'gratis-v1.2.3'
SHA = 'a' * 40
ENDPOINT = f'repos/{REPO}/releases/42'
KEY_ID = b'test-key'
PACKAGES = [
    'Readest_1.2.3_arm64.apk', 'Readest_1.2.3_armv7.apk', 'Readest_1.2.3_legacy.apk',
    'Readest_1.2.3_x64-portable.exe', 'Readest_1.2.3_arm64-portable.exe',
    'Gratis.Readest_1.2.3_x64-setup.exe', 'Gratis.Readest_1.2.3_arm64-setup.exe',
    'Gratis.Readest_1.2.3_amd64.AppImage', 'Gratis.Readest_1.2.3_aarch64.AppImage',
    'Gratis.Readest_1.2.3_amd64.deb', 'Gratis.Readest_1.2.3_arm64.deb',
    'Gratis.Readest-1.2.3-1.x86_64.rpm', 'Gratis.Readest-1.2.3-1.aarch64.rpm',
    'Readest_1.2.3_beta-kindle.zip', 'Readest_1.2.3_beta-kobo.zip',
    'Readest_1.2.3_beta-remarkable-paper-pro.tar.gz',
]
EXTRAS = [
    'gratis-readest-1.2.3-11.2-x86_64.pkg.tar.zst', 'Readest-1.2.3-1.koplugin.zip',
    'Readest-1.2.3.calibre-plugin.zip', 'Readest-1.2.3.crosspoint-plugin.zip', 'send-to-readest-0.2.1.zip',
]


def encode(value):
    return base64.b64encode(value).decode()


def signature(name, key=KEY_ID):
    packet = encode(b'ED' + key + bytes(64))
    original = name.replace('Gratis.Readest', 'Gratis Readest')
    comment = f'trusted comment: timestamp:1234567890\tfile:{original}'
    return encode(f'untrusted comment: test\n{packet}\n{comment}\n{encode(bytes(64))}\n'.encode()).encode()


class FinalizeTests(unittest.TestCase):
    def setUp(self):
        self.draft = dict(id=42, tag_name=TAG, draft=True, prerelease=False,
                          created_at='2026-01-02T00:00:00Z', body='Release notes', assets=[])
        self.files = {}
        for name in PACKAGES + EXTRAS:
            self.add(name, b'package')
            if name in PACKAGES:
                self.add(name + '.sig', signature(name))
        self.uploads = []
        self.published = False
        self.tag_checks = 0
        self.before_readback = None
        self.changed_tag = False
        for method, mock in [('check_output', self.read), ('run', self.write)]:
            replacement = patch.object(subprocess, method, side_effect=mock)
            replacement.start()
            self.addCleanup(replacement.stop)

    def add(self, name, content):
        self.files[name] = content
        self.draft['assets'].append(dict(name=name, id=len(self.files), size=len(content), state='uploaded',
                                         digest='sha256:' + hashlib.sha256(content).hexdigest()))

    def read(self, args):
        self.assertEqual(args[:2], ['gh', 'api'])
        path = args[2]
        if path == ENDPOINT:
            if self.uploads and self.before_readback:
                self.before_readback()
            return json.dumps(self.draft).encode()
        if path.startswith(f'repos/{REPO}/releases/assets/'):
            self.assertIn('Accept: application/octet-stream', args)
            asset = next(a for a in self.draft['assets'] if a['id'] == int(path.split('/')[-1]))
            return self.files[asset['name']]
        self.assertTrue(path.endswith('?ref=' + SHA))
        if 'tauri.conf.json' in path:
            packet = encode(b'Ed' + KEY_ID + bytes(32))
            pubkey = encode(f'untrusted comment: test\n{packet}\n'.encode())
            return json.dumps({'plugins': {'updater': {'pubkey': pubkey}}}).encode()
        self.assertIn('release-notes.json', path)
        return b'{"releases":{}}'

    def write(self, args, check):
        self.assertTrue(check)
        if args[0] == 'bash':
            self.assertEqual(args[1].name, 'check-release-tag.sh')
            self.assertEqual(args[2:], [TAG, SHA, '--must-exist'])
            self.tag_checks += 1
            if self.changed_tag and self.tag_checks == 2:
                raise subprocess.CalledProcessError(1, args)
        elif args[:3] == ['gh', 'release', 'upload']:
            self.assertEqual(args[3], TAG)
            self.assertNotIn('--clobber', args)
            path = Path(args[4])
            self.assertNotIn(path.name, self.files)
            self.uploads.append(path.name)
            self.add(path.name, path.read_bytes())
        else:
            self.assertEqual(args[:5], ['gh', 'api', '--method', 'PATCH', ENDPOINT])
            self.assertIn('draft=false', args)
            self.assertIn('make_latest=true', args)
            self.assertEqual(self.tag_checks, 2)
            self.published = True

    def finalize(self):
        with patch('builtins.print'):
            release.finalize(REPO, 42, TAG, '1.2.3', SHA)

    def test_single_writer_and_legacy_aliases(self):
        self.finalize()
        self.assertTrue(self.published)
        self.assertEqual(self.uploads, ['release-notes.json', 'latest.json'])
        manifest = json.loads(self.files['latest.json'])
        self.assertEqual(manifest['version'], '1.2.3')
        self.assertEqual(manifest['notes'], self.draft['body'])
        platforms = manifest['platforms']
        self.assertEqual(len(platforms), 21)
        self.assertEqual(platforms['android-universal'], platforms['android-armv7'])
        for device, filename in (
                ('kindle', 'Readest_1.2.3_beta-kindle.zip'),
                ('kobo', 'Readest_1.2.3_beta-kobo.zip'),
                ('remarkable-paper-pro', 'Readest_1.2.3_beta-remarkable-paper-pro.tar.gz')):
            self.assertTrue(platforms[device]['url'].endswith('/' + filename), device)
        for arch in ('x86_64', 'aarch64'):
            self.assertEqual(platforms['windows-' + arch], platforms['windows-' + arch + '-nsis'])
            self.assertEqual(platforms['linux-' + arch]['signature'],
                             platforms['linux-' + arch + '-appimage']['signature'])
        names = set()
        for entry in platforms.values():
            name = entry['url'].split('/')[-1]
            if name.isdigit():
                name = next(a['name'] for a in self.draft['assets'] if a['id'] == int(name))
            else:
                self.assertTrue(entry['url'].startswith(f'https://github.com/{REPO}/releases/download/{TAG}/'))
            self.assertEqual(entry['signature'].encode(), self.files[name + '.sig'])
            names.add(name)
        self.assertEqual(names, set(PACKAGES))

    def test_every_package_signature_and_plugin_is_required(self):
        assets = self.draft['assets']
        for asset in assets:
            with self.subTest(name=asset['name']):
                self.draft['assets'] = [other for other in assets if other != asset]
                with self.assertRaises(ValueError):
                    self.finalize()
        self.assertFalse(self.uploads or self.published)

    def test_invalid_or_replaced_signature(self):
        name = PACKAGES[7]
        for content in (b' ', b'not-a-signature', signature(PACKAGES[8]), signature(name, b'wrongkey')):
            with self.subTest(content=content[:12]):
                self.draft['assets'] = [a for a in self.draft['assets'] if a['name'] != name + '.sig']
                del self.files[name + '.sig']
                self.add(name + '.sig', content)
                self.draft['assets'][-1]['id'] = 999
                with self.assertRaises(ValueError):
                    self.finalize()
        self.assertFalse(self.uploads or self.published)

    def test_wrong_draft_or_incomplete_assets_prevent_writes(self):
        for change in ({'draft': False}, {'prerelease': True}, {'id': 43}, {'tag_name': 'other'},
                       {'assets': self.draft['assets'] * 2}, {'assets': [dict(self.draft['assets'][0], size=0)]}):
            with self.subTest(change=list(change)), patch.dict(self.draft, change):
                with self.assertRaises(ValueError):
                    self.finalize()
        self.assertFalse(self.uploads or self.published)

    def test_partial_metadata_retry_only_uploads_missing_file(self):
        self.add('release-notes.json', b'{"releases":{}}')
        self.finalize()
        self.assertEqual(self.uploads, ['latest.json'])
        self.assertTrue(self.published)
        self.uploads.clear()
        self.tag_checks = 0
        self.published = False
        self.finalize()
        self.assertEqual(self.uploads, [])
        self.assertTrue(self.published)

    def test_lost_upload_response_reuses_the_accepted_file(self):
        def lose_response(*args):
            upload(*args)
            raise subprocess.CalledProcessError(1, 'gh release upload')

        upload = release.upload
        with patch.object(release, 'upload', side_effect=lose_response):
            self.finalize()
        self.assertTrue(self.published)
        self.assertEqual(self.uploads, ['release-notes.json', 'latest.json'])

    def test_different_metadata_cannot_be_overwritten(self):
        self.add('latest.json', b'{}')
        with self.assertRaisesRegex(ValueError, 'overwrite'):
            self.finalize()
        self.assertFalse(self.uploads or self.published)

    def test_release_or_files_changed_during_finalization(self):
        self.before_readback = lambda: self.draft['assets'][0].update(id=900)
        with self.assertRaisesRegex(ValueError, 'Asset changed'):
            self.finalize()
        self.assertFalse(self.published)

    def test_corrupt_readback_never_publishes(self):
        self.before_readback = lambda: self.files.update({'latest.json': b'wrong'})
        with self.assertRaisesRegex(ValueError, 'Truncated download'):
            self.finalize()
        self.assertFalse(self.published)

    def test_tag_moved_before_publication(self):
        self.changed_tag = True
        with self.assertRaises(subprocess.CalledProcessError):
            self.finalize()
        self.assertFalse(self.published)


if __name__ == '__main__':
    unittest.main()
