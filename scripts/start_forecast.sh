#!/usr/bin/env bash
# מפעיל את מנוע התחזית (forecast.yml) כשעברו 28 דקות מההפעלה הקודמת. רץ בסוף כל ריצה של הבוט.
# ה-cron של GitHub לא מספיק: בריפו הזה הוא מופעל רק פעם ב-3 עד 6 שעות, גם כשמבקשים כל 5 דקות (נבדק 24-26.12).
# את הבוט מפעיל cron-job.org כל 5 דקות, ולכן התחזית מתחדשת כל חצי שעה. צריך GH_TOKEN ו-GITHUB_REPOSITORY
set -euo pipefail
FLOW="repos/${GITHUB_REPOSITORY}/actions/workflows/forecast.yml"
last=$(gh api "$FLOW/runs?per_page=1" --jq '.workflow_runs[0].created_at // "2000-01-01T00:00:00Z"')
if [ $(($(date +%s) - $(date -d "$last" +%s))) -ge 1680 ]; then
  gh api -X POST "$FLOW/dispatches" -f ref=main
  echo "מנוע התחזית הופעל (הפעלה קודמת: $last)"
fi
