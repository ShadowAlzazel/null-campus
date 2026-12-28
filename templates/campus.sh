#!/bin/sh
# Puts null-campus/ at the commit campus.pin names. `./campus.sh update` moves the pin to its branch's tip.
set -eu
cd "$(dirname "$0")"
read_pin() { sed -n "s/^$1 *= *//p" campus.pin; }
from=$(read_pin from)
branch=$(read_pin branch)
commit=$(read_pin commit)
[ -d null-campus/.git ] || git clone -q -b "$branch" "$from" null-campus
git -C null-campus fetch -q origin "$branch"
if [ "${1:-}" = update ] || [ -z "$commit" ]; then
  commit=$(git -C null-campus rev-parse FETCH_HEAD)
  sed "s/^commit *=.*/commit = $commit/" campus.pin > campus.pin.new && mv campus.pin.new campus.pin
fi
git -C null-campus checkout -q --detach "$commit"
echo "null-campus: $(git -C null-campus log -1 --format='%h %s') (from $branch)"
