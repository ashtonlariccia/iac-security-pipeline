#!/usr/bin/env bash
# Install the pinned scanners on a GitHub runner. Every download is checked against a fixed hash.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
tools="$RUNNER_TEMP/ward-tools"
python3 -m venv "$tools"
"$tools/bin/pip" install --quiet --disable-pip-version-check --require-hashes --only-binary :all: -r "$here/requirements.txt"

version=2.0.3
sha=08300905d9c526a19712779ba05084a734ed9fdcc633da72a8ec4a708a6ba2ac
archive="$RUNNER_TEMP/betterleaks.tar.gz"
curl --fail --silent --show-error --location --retry 3 --output "$archive" \
  "https://github.com/betterleaks/betterleaks/releases/download/v$version/betterleaks_${version}_linux_x64.tar.gz"
echo "$sha  $archive" | sha256sum --check --quiet
tar -xzf "$archive" -C "$tools/bin" betterleaks
echo "$tools/bin" >> "$GITHUB_PATH"
