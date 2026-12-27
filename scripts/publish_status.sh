#!/usr/bin/env bash
# פרסום מה שהאתר הציבורי מציג לענף status (commit יחיד שנדרס בכל פעם). רץ מה-workflow, ובמצב סערה גם מתוך הבוט
# אחרי כל פריים, כדי שהאתר יתעדכן בלי לחכות לסוף הריצה. צריך GH_TOKEN ו-GITHUB_REPOSITORY
# 5.4: רק public.json ותמונות המכ"ם. כל השאר (הודעות, היסטוריה, למידה, נתונים טכניים) נמצא רק במסד הפרטי
set -euo pipefail
DIR="${STATUS_DIR:-status}"
[ -f "$DIR/public.json" ] || exit 0
cd "$DIR"
rm -rf .git
git init -q -b status
git config user.name "rain-bot"
git config user.email "rain-bot@users.noreply.github.com"
git add public.json
# תמונות המכ"ם (radar_<שעת המדידה>.png), אם קיימות
ls radar_*.png >/dev/null 2>&1 && git add radar_*.png
git commit -q -m "status"
# 2.12: ב-19:55 GitHub דחה את הדחיפה פעם אחת ("remote rejected"), והריצה כולה סומנה ככושלת (ונשלח מייל).
# מנסים עד 3 פעמים. אם עדיין לא הצליח - רק האתר לא התעדכן, ההתראות כבר נשלחו: לא מכשילים את הריצה
for i in 1 2 3; do
  if git push -q -f "https://x-access-token:${GH_TOKEN}@github.com/${GITHUB_REPOSITORY}.git" status; then
    exit 0
  fi
  sleep $((i * 5))
done
echo "פרסום האתר נכשל 3 פעמים (ההתראות לא הושפעו)"
exit 0
