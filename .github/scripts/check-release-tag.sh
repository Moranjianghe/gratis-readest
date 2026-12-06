#!/usr/bin/env bash
set -euo pipefail

tag=$1
expected_sha=$2
response=$(mktemp)
trap 'rm -f "$response"' EXIT

gh api "repos/$GITHUB_REPOSITORY" --silent || {
  echo '::error::Cannot access the release repository.' >&2
  exit 1
}

if ! status=$(curl --silent --show-error --output "$response" --write-out '%{http_code}' \
  --header "Authorization: Bearer $GH_TOKEN" \
  --header 'Accept: application/vnd.github+json' \
  --header 'X-GitHub-Api-Version: 2022-11-28' \
  "$GITHUB_API_URL/repos/$GITHUB_REPOSITORY/git/ref/tags/$tag"); then
  echo '::error::Failed to query the release tag.' >&2
  exit 1
fi

case "$status" in
  200)
    jq -e --arg ref "refs/tags/$tag" \
      '.ref == $ref and (.object.type == "commit" or .object.type == "tag") and (.object.sha | type == "string" and test("^[0-9a-f]{40}$"))' \
      "$response" >/dev/null || {
        echo '::error::Invalid release tag response.' >&2
        exit 1
      }
    tagged_sha=$(gh api "repos/$GITHUB_REPOSITORY/commits/$tag" --jq .sha)
    [ "$tagged_sha" = "$expected_sha" ] || {
      echo '::error::Release tag already points at another commit.' >&2
      exit 1
    }
    echo exists
    ;;
  404)
    jq -e '.message == "Not Found"' "$response" >/dev/null || {
      echo '::error::Invalid missing-tag response.' >&2
      exit 1
    }
    [ "${3:-}" != '--must-exist' ] || {
      echo '::error::Release tag disappeared.' >&2
      exit 1
    }
    echo missing
    ;;
  *)
    echo "::error::Release tag lookup failed with HTTP $status." >&2
    exit 1
    ;;
esac
