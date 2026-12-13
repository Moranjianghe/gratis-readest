import base64
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path


SCRIPTS = Path(__file__).resolve().parent


class PackagingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.app = self.root / 'apps/readest-app'
        self.android = self.app / 'src-tauri/gen/android'
        self.android.mkdir(parents=True)
        (self.app / 'package.json').write_text(json.dumps({'version': '1.2.3'}))
        self.env = dict(PATH=f'{self.root}:{os.environ["PATH"]}', RUNNER_TEMP=str(self.root),
                        GITHUB_OUTPUT=str(self.root / 'output'), HOME=str(self.root))

    def mock(self, name, script):
        path = self.root / name
        path.write_text('#!/bin/bash\nset -euo pipefail\n' + script)
        path.chmod(0o755)

    def build(self, name, *args):
        return subprocess.run(['bash', SCRIPTS / f'build-{name}.sh', *args], cwd=self.root,
                              env=self.env, text=True, capture_output=True)

    def test_android_targets_and_signing_cleanup(self):
        self.env.update(ANDROID_KEY_BASE64=base64.b64encode(b'test keystore').decode(),
                        ANDROID_KEY_ALIAS='android', ANDROID_KEY_PASSWORD=' test:=\\password')
        self.mock('keytool', r'''
[[ "$*" != *"$ANDROID_KEY_PASSWORD"* ]]
[[ "$*" == *"-srckeypass:env ANDROID_KEY_PASSWORD"* ]]
[[ -s "$ANDROID_KEYSTORE_PATH" ]]
''')
        self.mock('pnpm', r'''
[[ -z "${ANDROID_KEY_BASE64:-}${ANDROID_KEY_PASSWORD:-}${ANDROID_KEY_ALIAS:-}" ]]
properties=src-tauri/gen/android/keystore.properties
[[ "$(stat -c %a "$properties")" = 600 ]]
grep -Fqx 'password=\u0020test\u003a\u003d\u005cpassword' "$properties"
out=src-tauri/gen/android/app/build/outputs/apk/universal/release
mkdir -p "$out"
echo "$*" > "$out/app-universal-release.apk"
''')
        targets = {'universal': '', 'arm64': ' -t aarch64', 'armv7': ' -t armv7', 'legacy': ' -t i686 -t x86_64'}
        result = self.build('android', *targets)
        self.assertEqual(result.returncode, 0, result.stderr)
        for arch, args in targets.items():
            apk = self.app / f'Readest_1.2.3_{arch}.apk'
            self.assertEqual(apk.read_text().strip(), f'tauri android build{args}')
        self.assertFalse((self.android / 'keystore.properties').exists())
        self.assertFalse(list(self.root.glob('android-signing.*')))
        self.mock('pnpm', 'exit 1\n')
        self.assertNotEqual(self.build('android', 'arm64').returncode, 0)
        self.assertFalse((self.android / 'keystore.properties').exists())
        self.assertFalse(list(self.root.glob('android-signing.*')))

    def test_arch_source_hash_and_stable_retry_filename(self):
        deb = self.root / 'target/release/bundle/deb/Gratis Readest.deb'
        deb.parent.mkdir(parents=True)
        deb.write_bytes(b'debian package')
        self.mock('docker', r'''
while [[ $# -gt 0 ]]; do
  case "$1" in
    -v) work=${2%:/work} ;;
    DEB_SHA256=*) digest=${1#*=} ;;
    GITHUB_RUN_ATTEMPT=*) attempt=${1#*=} ;;
  esac
  shift
done
[[ -f "$work/PKGBUILD" ]]
echo "$digest  $work/readest.deb" | sha256sum -c -
touch "$work/$PKG_NAME-$attempt.pkg.tar.zst"
''')
        self.env.update(GITHUB_RUN_ATTEMPT='3')
        result = self.build('arch', '.')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.root / 'gratis-readest-nightly-3.pkg.tar.zst').exists())
        self.env.update(PACKAGE_VERSION='1.2.3', PKG_NAME='gratis-readest')
        result = self.build('arch', '.')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.root / 'gratis-readest-1.pkg.tar.zst').exists())
        deb.with_name('ambiguous.deb').touch()
        self.assertNotEqual(self.build('arch', '.').returncode, 0)

    def test_portable_build_keeps_the_clean_installer(self):
        (self.app / 'src-tauri/tauri.conf.json').write_text('{"mainBinaryName":"gratis-readest"}')
        self.mock('pnpm', r'''
[[ "$*" == "tauri build --target $4 --no-bundle" ]]
grep -qx NEXT_PUBLIC_PORTABLE_APP=true .env.local
echo portable > "../../target/$4/release/gratis-readest.exe"
''')
        for arch, suffix in (('x86_64', 'x64'), ('aarch64', 'arm64')):
            target = f'{arch}-pc-windows-msvc'
            installer = self.root / f'target/{target}/release/bundle/nsis/setup.exe'
            installer.parent.mkdir(parents=True)
            installer.write_text('installer')
            result = self.build('portable', target)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(installer.read_text(), 'installer')
            file = f'Readest_1.2.3_{suffix}-portable.exe'
            self.assertEqual((self.root / file).read_text().strip(), 'portable')
            self.assertIn(f'file={file}\n', (self.root / 'output').read_text())


if __name__ == '__main__':
    unittest.main()
