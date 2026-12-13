#!/usr/bin/env bash
# Only main at the upstream stable version may start a new release. Never move a tag.
set -euo pipefail
# Only pass the PAT to the two creation calls.
create_token=${RELEASE_CREATE_TOKEN:-}
unset RELEASE_CREATE_TOKEN

skip_release() {
  echo "$1"
  echo 'release_ready=false' >> "$GITHUB_OUTPUT"
  exit 0
}

find_release() {
  gh api "repos/$GITHUB_REPOSITORY/releases?per_page=100" --paginate --slurp |
    jq -cs --arg tag "$release_tag" '
      if length != 1 then error("Missing release list") else .[0] end |
      if type != "array" or length == 0 or any(.[]; type != "array") or
         any(.[][]; (.tag_name | type) != "string") then
        error("Invalid releases response")
      else
        [.[][] | select(.tag_name == $tag)] |
        if length > 1 then error("Multiple releases use the target tag") else first // empty end
      end'
}

check_tag() {
  bash "$(dirname "$0")/check-release-tag.sh" "$release_tag" "$source_sha" "$@"
}

upstream_tag=$(gh api repos/readest/readest/releases/latest | jq -er '.tag_name')
[[ "$upstream_tag" =~ ^v([0-9]+\.[0-9]+\.[0-9]+)$ ]] || { echo '::error::Unsupported upstream tag.'; exit 1; }
version=${BASH_REMATCH[1]}
current_version=$(jq -er '.version' apps/readest-app/package.json)
if [ "$current_version" != "$version" ]; then
  skip_release "No release: main version $current_version does not match latest upstream release $version."
fi

git fetch https://github.com/readest/readest.git "refs/tags/$upstream_tag"
upstream_sha=$(git rev-parse 'FETCH_HEAD^{commit}')
main_sha=$(git rev-parse HEAD)
if ! git merge-base --is-ancestor "$upstream_sha" "$main_sha"; then
  skip_release "No release: upstream release commit $upstream_sha is not merged into main."
fi

release_tag="gratis-$upstream_tag"
source_sha=$main_sha
release=$(find_release)
if [ -z "$release" ]; then
  tag_state=$(check_tag)
  [ -n "$create_token" ] || { echo '::error::Set UPSTREAM_SYNC_PAT to create release tags and drafts.'; exit 1; }
  if [ "$tag_state" = missing ]; then
    GH_TOKEN="$create_token" gh api --method POST "repos/$GITHUB_REPOSITORY/git/refs" \
      -f "ref=refs/tags/$release_tag" -f "sha=$source_sha" --silent
  fi
  check_tag --must-exist
  notes=$(jq -r --arg v "$version" '.releases[$v].notes // [] | to_entries[] | "\(.key + 1). \(.value)"' \
    apps/readest-app/release-notes.json)
  body=$(printf 'Follows Readest %s at %s.\n\n%s' "$upstream_tag" "$upstream_sha" "$notes")
  GH_TOKEN="$create_token" gh release create "$release_tag" --draft --verify-tag \
    --title "Gratis Readest $version" --notes "$body"
  # Draft releases are not always returned by the public release-by-tag endpoint.
  release=$(find_release)
elif jq -e '.draft == false' <<<"$release" >/dev/null; then
  skip_release "Release $release_tag is already published."
else
  source_sha=''
fi

release_id=$(jq -er 'select(.draft == true and .prerelease != true) | .id | numbers | select(. > 0 and floor == .)' <<<"$release")
[[ "$release_id" =~ ^[1-9][0-9]*$ ]] || { echo '::error::Invalid release draft.'; exit 1; }
assets=$(gh api "repos/$GITHUB_REPOSITORY/releases/$release_id/assets?per_page=100" --paginate --slurp)
asset_count=$(jq -er 'select(type == "array" and length > 0 and all(.[]; type == "array")) | map(length) | add' <<<"$assets")
[[ "$asset_count" =~ ^[0-9]+$ ]] || { echo '::error::Invalid asset list.'; exit 1; }
if [ "$asset_count" -ne 0 ]; then
  skip_release "::warning::Draft $release_tag already has assets. Re-run failed jobs in the original run."
fi

if [ -z "$source_sha" ]; then
  source_sha=$(gh api "repos/$GITHUB_REPOSITORY/commits/$release_tag" --jq .sha)
fi
[[ "$source_sha" =~ ^[0-9a-f]{40}$ ]] || { echo '::error::Invalid draft commit.'; exit 1; }
tagged_version=$(git show "$source_sha:apps/readest-app/package.json" | jq -er '.version')
[ "$tagged_version" = "$version" ] || { echo '::error::Draft tag version does not match the upstream release.'; exit 1; }
git merge-base --is-ancestor "$upstream_sha" "$source_sha" || { echo '::error::Draft does not contain the upstream release.'; exit 1; }
git merge-base --is-ancestor "$source_sha" "$main_sha" || { echo '::error::Draft is not an ancestor of main.'; exit 1; }
check_tag --must-exist

{
  echo 'release_ready=true'
  echo "release_id=$release_id"
  echo "release_tag=$release_tag"
  echo "release_version=$version"
  echo "source_sha=$source_sha"
} >> "$GITHUB_OUTPUT"
