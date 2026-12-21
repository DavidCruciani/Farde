#!/bin/sh
set -eu
cd "$(dirname "$0")"
python=python3
if [ -x env/bin/python ]; then python=env/bin/python; fi
case "${1:-}" in
    -t|--test) exec "$python" -m pytest ;;
    -i|--init_db) exec "$python" app.py -i ;;
    -l|--launch|"") exec "$python" app.py ;;
    *) echo "Use ./launch.sh [-i | -l | -t]" >&2; exit 2 ;;
esac
