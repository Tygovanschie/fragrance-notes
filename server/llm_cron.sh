#!/bin/sh
# Started by cron every hour; runs the LLM review at 00:00 and 12:00 Dutch time (the server clock is UTC, and this
# follows summer time by itself). Never two at once: a run still going is left alone.
cd "$(dirname "$0")" || exit 1
case "$(TZ=Europe/Amsterdam date +%H)" in 00|12) ;; *) exit 0 ;; esac
pgrep -f "^/usr/bin/python3 llm_review.py" >/dev/null && { echo "llm review: the previous run is still going, skipped"; exit 0; }
sh gpu_check.sh 2>&1 | systemd-cat -t fragrance-gpu
exec systemd-cat -t fragrance-llm --stderr-priority=err /usr/bin/python3 llm_review.py
