#!/bin/bash
# Runs every test case against a MySQL server (default: root with no password on 127.0.0.1).
#   tests/run.sh                 all cases
#   tests/run.sh tb3 tc4b        only these
# Environment: PYTHON (default: the installed venv or python3), MYSQL (mysql client command).
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
APP="$(cd "$HERE/../app" && pwd)"
PY="${PYTHON:-$( [ -x "$HERE/../venv/bin/python" ] && echo "$HERE/../venv/bin/python" || echo python3 )}"
case "$PY" in */*) [[ $PY == /* ]] || PY="$PWD/$PY" ;; esac      # the cases run from a scratch folder
MYSQL="${MYSQL:-mysql -h 127.0.0.1 -uroot}"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/sql-tests.XXXXXX")"
CASES="${*:-$(cd "$HERE" && ls case_*.py | sed 's/case_//; s/\.py$//' | tr '\n' ' ')}"
FAILED=()
# a playground database of your own is kept; only one the tests make is removed
HAD_PLAYGROUND=$($MYSQL -N -e "SHOW DATABASES LIKE 'playground'" 2>/dev/null)
cp "$HERE"/*.py "$WORK"/; cp "$HERE"/data/* "$WORK"/
cd "$WORK" || exit 1
for t in $CASES; do
  $MYSQL < fixture.sql 2>/dev/null
  $MYSQL -e "CREATE DATABASE IF NOT EXISTS zz_feat2; DROP DATABASE IF EXISTS zz_model_rt; DROP DATABASE IF EXISTS zz_model_fwd; DROP DATABASE IF EXISTS zz_pg_mig" 2>/dev/null
  cp "$HERE/data/connections.json" connections.json
  rm -rf erout mdl prefs.json snippets.json snapshots home; mkdir -p erout mdl
  SQL_TEST_WORK="$WORK" SQL_TEST_APP="$APP" timeout 300 "$PY" "case_$t.py" > "out-$t.txt" 2>&1
  code=$?
  fails="$(grep -a '^FAILS' "out-$t.txt" | tail -1)"
  if [ -n "$fails" ]; then ok=$([ $code -eq 0 ] && [ "$fails" = "FAILS []" ] && echo y)
  else ok=$([ $code -eq 0 ] && [ "$(grep -ac Traceback "out-$t.txt")" = 0 ] && echo y); fi
  if [ "$ok" = y ]; then echo "✓ $t"; else echo "✗ $t (exit $code) ${fails}"; tail -15 "out-$t.txt" | sed 's/^/    /'; FAILED+=("$t"); fi
done
# leave the server as we found it
for d in $($MYSQL -N -e "SHOW DATABASES" | grep -E '^(zz_|sql_practice_lab$|playground$)'); do
  [ "$d" = playground ] && [ -n "$HAD_PLAYGROUND" ] && continue
  $MYSQL -e "DROP DATABASE \`$d\`"
done
echo
if [ ${#FAILED[@]} -eq 0 ]; then echo "All $(echo $CASES | wc -w | tr -d ' ') test cases passed."; rm -rf "$WORK"; exit 0; fi
echo "Failed: ${FAILED[*]}   (outputs kept in $WORK)"; exit 1
