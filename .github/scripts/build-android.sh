#!/usr/bin/env bash
# Run from the repository root after Android init and version stamping.
set -euo pipefail
cd apps/readest-app
version=$(jq -er '.version' package.json)
test "$#" -gt 0

properties=src-tauri/gen/android/keystore.properties
[ ! -e "$properties" ] || { echo '::error::Refusing to replace existing signing properties.'; exit 1; }
signing_dir=$(mktemp -d "$RUNNER_TEMP/android-signing.XXXXXX")
trap 'rm -f -- "$properties"; rm -rf -- "$signing_dir"' EXIT
export ANDROID_KEYSTORE_PATH="$signing_dir/keystore.jks"
printf '%s' "$ANDROID_KEY_BASE64" | base64 --decode > "$ANDROID_KEYSTORE_PATH"
unset ANDROID_KEY_BASE64

# Exercise the actual private key before spending time on a long Gradle build.
# keytool takes passwords via the environment so they never enter its argv.
export CHECK_KEYSTORE_PASSWORD
CHECK_KEYSTORE_PASSWORD=$(openssl rand -hex 32)
if ! keytool -importkeystore -noprompt \
    -srckeystore "$ANDROID_KEYSTORE_PATH" -srcstoretype JKS \
    -srcstorepass:env ANDROID_KEY_PASSWORD -srckeypass:env ANDROID_KEY_PASSWORD \
    -srcalias "$ANDROID_KEY_ALIAS" -destkeystore "$signing_dir/check.p12" -deststoretype PKCS12 \
    -deststorepass:env CHECK_KEYSTORE_PASSWORD -destkeypass:env CHECK_KEYSTORE_PASSWORD >/dev/null 2>&1; then
  echo '::error::Android signing key, alias or password validation failed.'
  exit 1
fi
rm -f -- "$signing_dir/check.p12"
unset CHECK_KEYSTORE_PASSWORD

node - "$properties" <<'NODE'
const fs = require('node:fs');
const properties = {
  keyAlias: process.env.ANDROID_KEY_ALIAS,
  password: process.env.ANDROID_KEY_PASSWORD,
  storeFile: process.env.ANDROID_KEYSTORE_PATH,
};
// java.util.Properties.load(InputStream) expects Latin-1 with UTF-16 escapes.
// Escape whitespace, separators, backslashes and non-ASCII code units.
const contents = Object.entries(properties).map(([key, value]) => {
  if (!value) throw new Error('Missing Android signing configuration');
  const escaped = value.replace(/[^a-zA-Z0-9_./-]/g, c => '\\u' + c.charCodeAt(0).toString(16).padStart(4, '0'));
  return key + '=' + escaped + '\n';
}).join('');
fs.writeFileSync(process.argv[2], contents, { mode: 0o600, flag: 'wx' });
NODE
unset ANDROID_KEY_ALIAS ANDROID_KEY_PASSWORD ANDROID_KEYSTORE_PATH

for arch in "$@"; do
  case "$arch" in
    universal) args=() ;;
    arm64) args=(-t aarch64) ;;
    armv7) args=(-t armv7) ;;
    legacy) args=(-t i686 -t x86_64) ;;
    *) echo '::error::Unsupported Android architecture.'; exit 1 ;;
  esac
  pnpm tauri android build "${args[@]}"
  cp src-tauri/gen/android/app/build/outputs/apk/universal/release/app-universal-release.apk \
    "Readest_${version}_${arch}.apk"
done
