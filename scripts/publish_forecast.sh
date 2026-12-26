#!/usr/bin/env bash
# פרסום קבצי התחזית לענף forecast (commit יחיד שנדרס בכל פעם, בלי היסטוריה). צריך GH_TOKEN ו-GITHUB_REPOSITORY
set -euo pipefail
cd "$1"
[ -f index.json ] || { echo "אין קבצים חדשים"; exit 0; }
rm -rf .git
git init -q -b forecast
git config user.name "rain-bot"
git config user.email "rain-bot@users.noreply.github.com"
git add -A
git commit -q -m "forecast"
for i in 1 2 3; do
  if git push -q -f "https://x-access-token:${GH_TOKEN}@github.com/${GITHUB_REPOSITORY}.git" forecast; then
    exit 0
  fi
  sleep $((i * 5))
done
echo "פרסום התחזית נכשל 3 פעמים. האתר ממשיך להציג את הקודמת"
exit 1
