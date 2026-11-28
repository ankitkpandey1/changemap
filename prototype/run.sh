#!/usr/bin/env bash
# Prototype runner. usage: prototype/run.sh REPO_DIR BASE_REF HEAD_REF OUT.html [REPO_URL]
# Needs: git, python3 (3.9+), Graphviz `dot`.
set -euo pipefail
repo=$(cd "$1" && pwd); base=$2; head=$3; out=$(realpath "$4"); url=${5:-https://example.invalid}
here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
mkdir "$work/base" "$work/head"
git -C "$repo" archive "$base" | tar -x -C "$work/base"
git -C "$repo" archive "$head" | tar -x -C "$work/head"
git -C "$repo" diff --name-only "$base" "$head" > "$work/changed.txt"
title=$(git -C "$repo" log -1 --format=%s "$head")
cd "$work"
python3 -W ignore "$here/page.py" "$out" "$title" "$url" "$(git -C "$repo" rev-parse "$base")" "$(git -C "$repo" rev-parse "$head")"
echo "wrote $out (work folder: $work)"
