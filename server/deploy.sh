#!/bin/sh
# Usage: sh deploy.sh TAG file1 file2 ...   (files relative to repo server/)
TAG=$1; shift
cd /c/Users/Tygo/fragrance-notes/server || exit 1
tar cf - "$@" | ssh -o BatchMode=yes tygo@ubuntu-t "rm -rf /tmp/fn-up; mkdir -p /tmp/fn-up && tar xf - -C /tmp/fn-up" || exit 1
ssh -T -o BatchMode=yes tygo@ubuntu-t "TAG=$TAG FILES='$*' bash -s" <<'EOS'
set -e
cd ~/fragrance-api
python3 -c "
import sqlite3
s = sqlite3.connect('file:data/prices.db?mode=ro', uri=True); d = sqlite3.connect('backups/before-$TAG.db'); s.backup(d); d.close()
print('backup', d and 'ok')" </dev/null
for f in $FILES; do mkdir -p "old/$(dirname $f)"; [ -f "$f" ] && cp -p "$f" "old/$f.bak-$TAG"; cp /tmp/fn-up/$f "$f"; done
docker compose build api </dev/null > /tmp/fn-build.log 2>&1 || { echo BUILD FAILED; tail -20 /tmp/fn-build.log; exit 1; }
ok=1
for t in test_*.py; do
  if docker compose run --rm --no-deps -T api python $t </dev/null > /tmp/fn-$t.log 2>&1; then echo "$t PASS"; else echo "$t FAIL"; ok=0; tail -15 /tmp/fn-$t.log; fi
done
if [ $ok = 1 ]; then docker compose up -d api </dev/null > /tmp/fn-up.log 2>&1 && echo RESTARTED; else
  echo "NOT restarted; putting the old files back"; for f in $FILES; do [ -f "old/$f.bak-$TAG" ] && cp -p "old/$f.bak-$TAG" "$f"; done; exit 1; fi
EOS
