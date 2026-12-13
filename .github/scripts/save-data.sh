#!/usr/bin/env bash
# Commits and pushes the private data repository. Usage: save-data.sh DIRECTORY MESSAGE
#
# Retailer jobs finish at different times and push to the same branch. Each job only
# changes its own files, so a rejected push just needs the others' commits first.
set -euo pipefail

cd "$1"
git config user.name "glasses-finder-bot"
git config user.email "glasses-finder-bot@users.noreply.github.com"
git add --all
if git diff --cached --quiet; then
  echo "No changes to save"
  exit 0
fi
# Quiet, because this output is public and file names can show what changed.
git commit --quiet --message "$2"
for attempt in {1..12}; do
  if git pull --quiet --rebase && git push --quiet; then
    echo "Saved"
    exit 0
  fi
  echo "Push attempt $attempt failed"
  # Random, so jobs that collided once do not keep colliding.
  sleep "$((RANDOM % 10 + 1))"
done
echo "Could not save the data" >&2
exit 1
