#!/bin/sh
# Start one building in this container: hotel, office, guild, exchange or workshop.
set -eu

# Started as root only to give /data to the building's own user: a cloud volume is mounted owned by
# root, and so are files copied in. Then the building runs as colony, never as root.
if [ "$(id -u)" = "0" ]; then
  chown -R colony:colony /data
  exec setpriv --reuid=colony --regid=colony --init-groups -- "$0" "$@"
fi

cd /colony
kind="${1:-hotel}"
[ "$#" -gt 0 ] && shift
case "$kind" in
  hotel|office|guild|exchange|workshop) exec python serve.py "$kind" "$@" ;;
  keep) exec python -m kinds.exchange.keep "$@" ;;
  check) exec python colony.py --check --only "${1:-hotel}" ;;
  *) echo "Which building? hotel, office, guild, exchange or workshop (or check, or keep)." >&2; exit 2 ;;
esac
