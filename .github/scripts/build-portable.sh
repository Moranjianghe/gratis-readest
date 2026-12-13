#!/usr/bin/env bash
set -euo pipefail

target=$1
case "$target" in
  x86_64-pc-windows-msvc) arch=x64 ;;
  aarch64-pc-windows-msvc) arch=arm64 ;;
  *) echo '::error::Unsupported Windows target.'; exit 1 ;;
esac

# The installer was already built and signed. Build only the portable executable
# so the second pass cannot overwrite the installer or its updater signature.
(
  cd apps/readest-app
  echo 'NEXT_PUBLIC_PORTABLE_APP=true' >> .env.local
  pnpm tauri build --target "$target" --no-bundle
)
version=$(node -p "require('./apps/readest-app/package.json').version")
file="Readest_${version}_${arch}-portable.exe"
binary=$(node -p "require('./apps/readest-app/src-tauri/tauri.conf.json').mainBinaryName")
cp "target/$target/release/$binary.exe" "$file"
echo "file=$file" >> "$GITHUB_OUTPUT"
