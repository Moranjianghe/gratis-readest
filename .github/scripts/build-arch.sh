#!/usr/bin/env bash
set -euo pipefail
output=$1
export PKG_NAME=${PKG_NAME:-gratis-readest-nightly}
# A failed stable job can be retried after the upload. Keep its filename
# constant across attempts so one draft cannot accumulate duplicate packages.
attempt=${GITHUB_RUN_ATTEMPT:-1}
if [ -n "${PACKAGE_VERSION:-}" ]; then
  attempt=1
fi

mapfile -t debs < <(find target/release/bundle/deb -maxdepth 1 -type f -name '*.deb' -print)
[ "${#debs[@]}" -eq 1 ] || { echo '::error::expected one Debian package'; exit 1; }
work=$(mktemp -d "$RUNNER_TEMP/arch-package.XXXXXX")
cp "$(dirname "$0")/PKGBUILD" "$work/PKGBUILD"
cp "${debs[0]}" "$work/readest.deb"
deb_sha=$(sha256sum "$work/readest.deb" | cut -d' ' -f1)
echo "Debian source SHA-256: $deb_sha"
docker run --rm \
  -v "$work:/work" -w /work \
  -e NIGHTLY_VERSION -e PACKAGE_VERSION -e PKG_NAME -e PKG_DESCRIPTION -e GITHUB_RUN_NUMBER -e GITHUB_RUN_ATTEMPT="$attempt" -e DEB_SHA256="$deb_sha" \
  -e HOST_UID="$(id -u)" -e HOST_GID="$(id -g)" \
  archlinux@sha256:bddb91b7a73f31ed6be307fc8ec75e5dd59ff8ccf6c5a1bbb8205f14702c6b4a \
  bash -euo pipefail -c '
    pacman -Syu --noconfirm --needed base-devel
    getent group "$HOST_GID" >/dev/null || groupadd -g "$HOST_GID" builder
    useradd -m -u "$HOST_UID" -g "$HOST_GID" builder
    runuser -u builder -- makepkg --nodeps --noconfirm
    mapfile -t packages < <(find /work -maxdepth 1 -name "*.pkg.tar.zst" -type f)
    [ "${#packages[@]}" -eq 1 ]
    pacman -U --noconfirm "${packages[0]}"
    pacman -Qi "$PKG_NAME"
    cef=$(find /usr -name libcef.so -type f -print -quit)
    [ -n "$cef" ]
    ldd "$cef" | tee /tmp/cef-ldd
    if grep -q "not found" /tmp/cef-ldd; then
      echo "::error::Arch package has missing CEF dependencies."
      exit 1
    fi
  '
mapfile -t packages < <(find "$work" -maxdepth 1 -name '*.pkg.tar.zst' -type f)
[ "${#packages[@]}" -eq 1 ] || { echo '::error::expected one Arch package'; exit 1; }
cp "${packages[0]}" "$output/"
