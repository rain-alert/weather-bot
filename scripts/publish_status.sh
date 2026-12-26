#!/usr/bin/env bash
# פרסום status.json לענף status (commit יחיד שנדרס בכל פעם). רץ מה-workflow, ובמצב סערה גם מתוך הבוט
# אחרי כל פריים, כדי שהדשבורד יתעדכן בלי לחכות לסוף הריצה. צריך GH_TOKEN ו-GITHUB_REPOSITORY
set -euo pipefail
DIR="${STATUS_DIR:-status}"
[ -f "$DIR/status.json" ] || exit 0
cd "$DIR"
rm -rf .git
git init -q -b status
git config user.name "rain-bot"
git config user.email "rain-bot@users.noreply.github.com"
git add status.json
# 5.3: מה שהאתר הציבורי קורא
[ -f public.json ] && git add public.json
# 4.1: הודעות הטלגרם לאתר (מראה והיסטוריה)
[ -f messages.json ] && git add messages.json
# 5.0: גיבוי הלמידה המלא (status.json מחזיק רק מה שהאתר מציג)
[ -f learning.json ] && git add learning.json
# 5.1: זיכרון האירועים לאתר
[ -f memory.json ] && git add memory.json
# תמונות המכ"ם לאתר (radar_<שעת המדידה>.png), אם קיימות
ls radar_*.png >/dev/null 2>&1 && git add radar_*.png
git commit -q -m "status"
# 2.12: ב-19:55 GitHub דחה את הדחיפה פעם אחת ("remote rejected"), והריצה כולה סומנה ככושלת (ונשלח מייל).
# מנסים עד 3 פעמים. אם עדיין לא הצליח - רק הדשבורד לא התעדכן, ההתראות כבר נשלחו: לא מכשילים את הריצה
for i in 1 2 3; do
  if git push -q -f "https://x-access-token:${GH_TOKEN}@github.com/${GITHUB_REPOSITORY}.git" status; then
    exit 0
  fi
  sleep $((i * 5))
done
echo "פרסום הדשבורד נכשל 3 פעמים (ההתראות לא הושפעו)"
exit 0
