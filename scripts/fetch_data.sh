#!/usr/bin/env sh
# Downloads the assignment's sample dataset into ./data (flat).
set -eu
cd "$(dirname "$0")/.."
URL="https://github.com/Inito-Team/hiring-assignments/raw/main/crash-report-categoriser/sample-data.zip"
mkdir -p data
TMP="$(mktemp -d)"
curl -fsSL "$URL" -o "$TMP/sample-data.zip"
unzip -q -o "$TMP/sample-data.zip" -d "$TMP/x"
find "$TMP/x" -name '*.txt' -exec cp {} data/ \;
rm -rf "$TMP"
ls -l data
