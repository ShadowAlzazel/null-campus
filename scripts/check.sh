#!/usr/bin/env bash
# Usage: scripts/check.sh    lint and tests. The window is built by its own job, and by: npm run build --prefix window
set -uo pipefail
cd "$(dirname "$0")/.."
failed=()
ruff check . || failed+=(lint)
python3 -W ignore::ResourceWarning -m unittest discover -s tests -t . || failed+=(tests)
if ((${#failed[@]})); then echo "RESULT FAIL (${failed[*]})"; exit 1; fi
echo "RESULT PASS"
