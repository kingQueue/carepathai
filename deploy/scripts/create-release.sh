#!/usr/bin/env bash
# Wait for the checks on a commit of the release branch, then publish it as the next version.
# Run by .github/workflows/release.yml. Writes tag=vX.Y.Z to GITHUB_OUTPUT, or tag= when a newer
# commit replaced this one. Running it again for the same commit reuses that commit's version.
set -euo pipefail
: "${GITHUB_REPOSITORY:?}" "${SHA:?}" "${GITHUB_OUTPUT:?}"
poll_seconds="${POLL_SECONDS:-30}"
polls="${POLLS:-100}"

superseded() {
  [ "$(gh api "repos/$GITHUB_REPOSITORY/branches/release" --jq .commit.sha)" != "$SHA" ]
}

skip() {
  echo "::notice::A newer commit is on release, so this one is not released."
  echo "tag=" >> "$GITHUB_OUTPUT"
  exit 0
}

for workflow in "CI" "Red Red Oak"; do
  for ((attempt = 1; ; attempt++)); do
    if superseded; then skip; fi
    result=$(gh run list --repo "$GITHUB_REPOSITORY" --workflow "$workflow" --commit "$SHA" \
      --branch release --json status,conclusion -q '.[0] | "\(.status) \(.conclusion)"')
    case "$result" in
      "completed success") echo "$workflow passed"; break ;;
      "completed "*) echo "::error::$workflow did not pass on $SHA ($result). Nothing was released."; exit 1 ;;
    esac
    if ((attempt >= polls)); then
      echo "::error::$workflow did not finish in time on $SHA. Nothing was released."; exit 1
    fi
    sleep "$poll_seconds"
  done
done

versions() { grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' || true; }
tag=$(git tag --points-at "$SHA" | versions | sort -V | tail -n 1)
if [ -z "$tag" ]; then
  latest=$(git tag -l | versions | sort -V | tail -n 1)
  IFS=. read -r major minor patch <<< "${latest#v}"
  major=${major:-0} minor=${minor:-0} patch=${patch:-0}
  # The merge commit carries the pull request's title, which chooses the size of the step.
  message=$(git log -1 --format=%B "$SHA")
  case "$message" in
    *"[major]"*) tag="v$((major + 1)).0.0" ;;
    *"[minor]"*) tag="v$major.$((minor + 1)).0" ;;
    *) tag="v$major.$minor.$((patch + 1))" ;;
  esac
fi

if ! gh release view "$tag" --repo "$GITHUB_REPOSITORY" >/dev/null 2>&1; then
  gh release create "$tag" --repo "$GITHUB_REPOSITORY" --target "$SHA" \
    --title "CarePath AI $tag" --generate-notes
fi
echo "Released $tag from $SHA"
echo "tag=$tag" >> "$GITHUB_OUTPUT"
