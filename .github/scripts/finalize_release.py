"""Assemble a Tauri manifest from the completed draft. Only this job publishes it."""

import base64
import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
from datetime import datetime
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def index_assets(release):
    assets = {}
    for asset in release['assets']:
        name = asset['name']
        require(name not in assets, f'Duplicate asset: {name}')
        require(asset['id'] > 0 and asset['size'] > 0 and asset['state'] == 'uploaded',
                f'Incomplete asset: {name}')
        assets[name] = asset
    return assets


def signature_for(filename, content, key_id):
    # GitHub replaces spaces in Tauri filenames with dots on upload.
    signature = content.decode('ascii').strip()
    lines = base64.b64decode(signature, validate=True).decode('utf-8').splitlines()
    require(len(lines) == 4 and lines[0].startswith('untrusted comment: '),
            f'Invalid signature for {filename}')
    packet = base64.b64decode(lines[1], validate=True)
    require(len(packet) == 74 and packet[:2] in (b'Ed', b'ED') and packet[2:10] == key_id,
            f'Unexpected signing key for {filename}')
    require(len(base64.b64decode(lines[3], validate=True)) == 64 and
            lines[2].startswith('trusted comment: ') and
            lines[2].partition('\tfile:')[2].replace(' ', '.') == filename,
            f'Signature does not describe {filename}')
    return signature


def build_manifest(repo, release, version, key_id, read_asset):
    assets = index_assets(release)
    for name in (f'Readest-{version}-1.koplugin.zip', f'Readest-{version}.calibre-plugin.zip',
                 f'Readest-{version}.crosspoint-plugin.zip'):
        require(name in assets, f'Missing plugin: {name}')
    for pattern in (rf'gratis-readest-{re.escape(version)}-\d+\.\d+-x86_64\.pkg\.tar\.zst',
                    r'send-to-readest-[\d.]+\.zip'):
        require(sum(bool(re.fullmatch(pattern, name)) for name in assets) == 1,
                f'Expected exactly one asset matching {pattern}')

    platforms = {}
    signatures = {}

    def add(platform, filename, direct=False):
        require(filename in assets and filename + '.sig' in assets,
                f'Missing asset or signature: {filename}')
        if filename not in signatures:
            content = read_asset(assets[filename + '.sig'])
            signatures[filename] = signature_for(filename, content, key_id)
        # Tauri uses the asset API for desktop installers. The Android, portable
        # explicit AppImage and Lite clients use the public URL after publication.
        if direct:
            url = f"https://github.com/{repo}/releases/download/{release['tag_name']}/{filename}"
        else:
            url = f"https://api.github.com/repos/{repo}/releases/assets/{assets[filename]['id']}"
        platforms[platform] = {'url': url, 'signature': signatures[filename]}

    for arch, win, deb, image in (('x86_64', 'x64', 'amd64', 'amd64'),
                                  ('aarch64', 'arm64', 'arm64', 'aarch64')):
        installer = f'Gratis.Readest_{version}_{win}-setup.exe'
        appimage = f'Gratis.Readest_{version}_{image}.AppImage'
        add(f'windows-{arch}', installer)
        add(f'windows-{arch}-nsis', installer)
        add(f'windows-{arch}-portable', f'Readest_{version}_{win}-portable.exe', direct=True)
        add(f'linux-{arch}', appimage)
        add(f'linux-{arch}-appimage', appimage, direct=True)
        add(f'linux-{arch}-deb', f'Gratis.Readest_{version}_{deb}.deb')
        add(f'linux-{arch}-rpm', f'Gratis.Readest-{version}-1.{arch}.rpm')
    for arch in ('arm64', 'armv7', 'legacy'):
        add(f'android-{arch}', f'Readest_{version}_{arch}.apk', direct=True)
    # Older clients request universal. Preserve their existing 32-bit fallback.
    platforms['android-universal'] = platforms['android-armv7']
    # Readest Lite packages for e-readers: Readest_<version>_beta-<device>.*
    # is platforms.<device> in the manifest, as in upstream's latest.json.
    for device, filename in (
            ('kindle', f'Readest_{version}_beta-kindle.zip'),
            ('kobo', f'Readest_{version}_beta-kobo.zip'),
            ('remarkable-paper-pro',
             f'Readest_{version}_beta-remarkable-paper-pro.tar.gz')):
        add(device, filename, direct=True)

    date = release['created_at']
    require(datetime.fromisoformat(date.replace('Z', '+00:00')).tzinfo, 'Missing release timezone')
    return {'version': version, 'pub_date': date, 'notes': release['body'] or '', 'platforms': platforms}


def read_api(path, accept='application/vnd.github+json'):
    # Transient read errors should not require rerunning the release.
    for delay in (1, 3, None):
        try:
            return subprocess.check_output(['gh', 'api', path, '-H', f'Accept: {accept}'])
        except subprocess.CalledProcessError:
            if delay is None:
                raise
            time.sleep(delay)


def download(repo, asset):
    data = read_api(f"repos/{repo}/releases/assets/{asset['id']}", 'application/octet-stream')
    require(len(data) == asset['size'], f"Truncated download: {asset['name']}")
    if asset.get('digest'):
        require(asset['digest'] == 'sha256:' + hashlib.sha256(data).hexdigest(),
                f"Digest mismatch: {asset['name']}")
    return data


def upload(repo, tag, name, content):
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory, name)
        path.write_bytes(content)
        subprocess.run(['gh', 'release', 'upload', tag, str(path), '--repo', repo], check=True)


def check_tag(tag, sha):
    helper = Path(__file__).with_name('check-release-tag.sh')
    subprocess.run(['bash', helper, tag, sha, '--must-exist'], check=True)


def finalize(repo, release_id, tag, version, sha):
    require(re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version) and tag == f'gratis-v{version}',
            'Incorrect release version or tag')
    require(release_id > 0 and re.fullmatch('[a-f0-9]{40}', sha), 'Invalid release ID or SHA')
    endpoint = f'repos/{repo}/releases/{release_id}'

    def draft():
        release = json.loads(read_api(endpoint))
        require(release['id'] == release_id and release['tag_name'] == tag and
                release['draft'] is True and release['prerelease'] is False,
                'The expected stable draft is unavailable')
        return release

    def source(path):
        return read_api(f'repos/{repo}/contents/apps/readest-app/{path}?ref={sha}',
                        'application/vnd.github.raw+json')

    check_tag(tag, sha)
    release = draft()
    config = json.loads(source('src-tauri/tauri.conf.json'))
    pubkey = base64.b64decode(config['plugins']['updater']['pubkey']).splitlines()
    packet = base64.b64decode(pubkey[1], validate=True)
    require(len(packet) == 42 and packet[:2] == b'Ed', 'Invalid updater public key')
    manifest = build_manifest(repo, release, version, packet[2:10], lambda asset: download(repo, asset))

    metadata = {
        'release-notes.json': source('release-notes.json'),
        'latest.json': (json.dumps(manifest, ensure_ascii=False, indent=2) + '\n').encode(),
    }
    require(isinstance(json.loads(metadata['release-notes.json'])['releases'], dict), 'Invalid release notes')
    assets = index_assets(release)
    for name, data in metadata.items():
        if name in assets:
            require(download(repo, assets[name]) == data, f'Refusing to overwrite {name}')
    for name, data in metadata.items():
        if name in assets:
            continue
        # A lost upload response is ambiguous. Recheck the original draft
        # before retrying, and never clobber a file that arrived meanwhile.
        for delay in (1, 3, None):
            try:
                upload(repo, tag, name, data)
                break
            except subprocess.CalledProcessError:
                received = index_assets(draft()).get(name)
                if received:
                    require(download(repo, received) == data, f'Conflicting upload: {name}')
                    break
                if delay is None:
                    raise
                time.sleep(delay)
                check_tag(tag, sha)

    # Re-running just this job after a partial upload is safe. Never replace
    # differing metadata or publish after a package or signature was swapped.
    updated = draft()
    current = index_assets(updated)
    require(set(current) == set(assets) | set(metadata), 'Unexpected assets during finalization')
    for name, asset in assets.items():
        for field in ('id', 'size', 'digest', 'updated_at'):
            require(asset.get(field) == current[name].get(field), f'Asset changed: {name}')
    for name, data in metadata.items():
        require(download(repo, current[name]) == data, f'Failed readback: {name}')
    require(updated['body'] == release['body'], 'Draft notes changed during finalization')
    check_tag(tag, sha)
    subprocess.run(['gh', 'api', '--method', 'PATCH', endpoint, '-F', 'draft=false',
                    '-F', 'prerelease=false', '-f', 'make_latest=true', '--silent'], check=True)
    print(f"Published {tag} with {len(manifest['platforms'])} updater entries.")


if __name__ == '__main__':
    finalize(os.environ['GITHUB_REPOSITORY'], int(os.environ['RELEASE_ID']),
             os.environ['RELEASE_TAG'], os.environ['RELEASE_VERSION'], os.environ['SOURCE_SHA'])
