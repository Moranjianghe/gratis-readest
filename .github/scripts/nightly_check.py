"""Skip the scheduled fallback only when a recent run has all Nightly packages."""

import json
import os
import re
import subprocess
from datetime import datetime, timedelta, timezone


EXPECTED = {'android-universal', 'android-arm64', 'linux-x86_64-arch'}
for arch in ('x86_64', 'aarch64'):
    EXPECTED.update(f'linux-{arch}-{kind}' for kind in ('deb', 'rpm', 'appimage'))
    EXPECTED.update(f'windows-{arch}-{kind}' for kind in ('installer', 'portable'))


def api(path):
    return json.loads(subprocess.check_output(['gh', 'api', path], timeout=20))


def recent_build(repo, sha, now):
    endpoint = f'repos/{repo}/actions'
    runs = api(f'{endpoint}/workflows/nightly.yml/runs?branch=main&head_sha={sha}&status=success&per_page=5')
    for run in runs['workflow_runs']:
        if run['head_sha'] != sha or run['head_branch'] != 'main' or run['conclusion'] != 'success':
            continue
        created = datetime.fromisoformat(run['created_at'].replace('Z', '+00:00'))
        if not timedelta() <= now - created < timedelta(hours=12):
            continue
        artifacts = api(f"{endpoint}/runs/{run['id']}/artifacts?per_page=100")
        versions = {}
        for asset in artifacts['artifacts']:
            if asset['expired'] is not False or asset['size_in_bytes'] <= 0:
                continue
            match = re.fullmatch(r'nightly-(\d+\.\d+\.\d+-\d{10})-(.+)', asset['name'])
            if match:
                version, platform = match.groups()
                versions.setdefault(version, set()).add(platform)
        if any(EXPECTED <= platforms for platforms in versions.values()):
            return run['id']
    return None


def main():
    if os.environ['GITHUB_EVENT_NAME'] != 'schedule':
        return
    try:
        run = recent_build(os.environ['GITHUB_REPOSITORY'], os.environ['GITHUB_SHA'], datetime.now(timezone.utc))
    except (subprocess.SubprocessError, OSError, ValueError, KeyError, TypeError, AttributeError):
        print('::warning::Could not confirm a complete recent Nightly. Building as usual.')
        return
    if run:
        print(f'Run {run} already has all {len(EXPECTED)} Nightly artifacts for this commit.')
        with open(os.environ['GITHUB_OUTPUT'], 'a') as output:
            print('skip_build=true', file=output)


if __name__ == '__main__':
    main()
