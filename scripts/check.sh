#!/usr/bin/env bash
# Usage: scripts/check.sh          rules, lint, proofs, tests. The window is built by: npm run build --prefix window
#        scripts/check.sh --fast   rules and lint (the pre-commit hook runs this)
set -uo pipefail
cd "$(dirname "$0")/.."
failed=()
note=""
python3 scripts/check_rules.py || failed+=(rules)
ruff check . || failed+=(lint)
if [[ "${1:-}" == "--fast" ]]; then
	note=" (fast: proofs and tests not run)"
else
	lake_bin="$(command -v lake || echo "$HOME/.elan/bin/lake")"
	if [[ -x "$lake_bin" ]]; then
		(cd proofs && "$lake_bin" build -q) || failed+=(proofs)
	else
		note=" (proofs skipped: lake is not installed, see proofs/README.md)"
	fi
	python3 -W ignore::ResourceWarning -m unittest discover -s tests -t . || failed+=(tests)
fi
if ((${#failed[@]})); then echo "RESULT FAIL (${failed[*]})"; exit 1; fi
echo "RESULT PASS$note"
