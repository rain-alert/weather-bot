"""הגדרות הבוט: משתני סביבה, ספים וקבועים. כל הקבצים האחרים קוראים מכאן"""
import os
from zoneinfo import ZoneInfo

import numpy as np

VERSION = "3.4-beta"
TZ = ZoneInfo("Asia/Jerusalem")

# ------------------------------------------------------------------ סביבה

TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")
STATE_DIR = os.environ.get("STATE_DIR", "state")
STATUS_DIR = os.environ.get("STATUS_DIR", "status")   # status.json לדשבורד
OUT_DIR = os.environ.get("OUT_DIR", "out")   # תמונות ונתוני מכ"ם של התראה / חשד לפספוס (artifact)
STATE_FILE = os.path.join(STATE_DIR, "state.json")
HISTORY_FILE = os.path.join(STATE_DIR, "history.jsonl")
HISTORY_MAX_LINES = 3000

TARGET_LAT, TARGET_LON = 32.0780, 34.8470

# ------------------------------------------------------------------ RainViewer

API_URL = "https://api.rainviewer.com/public/weather-maps.json"
ZOOM = 7            # מקסימום שמותר ב-API החינמי
TILE_SIZE = 512
COLOR = 2           # Universal Blue - סכמת הצבעים היחידה שמתועדת כזמינה
N_FRAMES = 4        # 4 פריימים = 30 דקות של היסטוריה
MIN_FRAMES = 3      # 3.1: פריים שחסר לו אריח נזרק, וממשיכים כל עוד נשארו 3
MAX_FRAME_AGE_MIN = 45

# 3.3: מכ"ם השירות המטאורולוגי (ims_radar.py) הוא הראשי, RainViewer גיבוי. ב-29.11 RainViewer ראה את
# הגשם הקרוב 2-7 ק"מ רחוק מדי (ובלילה אפילו 50 ק"מ במקום 7), והמכ"ם הישראלי ראה אותו נכון
RADAR_PRIMARY = os.environ.get("RADAR_PRIMARY", "ims")
IMS_RADAR_ENABLED = os.environ.get("IMS_RADAR", "1") != "0"
IMS_RADAR_INDEX = "https://ims.gov.il/he/radar_satellite"
IMS_RADAR_BASE = "https://ims.gov.il"
# גבולות התמונה כפי שהאתר מציג אותה ב-Leaflet: [[lat, lon], [lat, lon]]
IMS_RADAR_BOUNDS = ((34.5318966003582659, 37.864813247553009), (29.4468656950938161, 31.7662931774178858))
IMS_RADAR_STEP_MIN = 10      # בוחרים פריים כל 10 דקות (4 פריימים = 30 דקות, כמו RainViewer)
RADAR_STALE_SWITCH_MIN = 20  # 3.3: הראשי ישן מהשני ביותר מזה -> עוברים לשני (הישראלי מתפרסם באיחור של 6-17 דק')

# רשת עבודה מקומית (ק"מ ממזרח / מצפון לגבעת שמואל)
CELL_KM = 2.0
X_RANGE = (-140.0, 30.0)
Y_RANGE = (-80.0, 80.0)
KM_PER_DEG = 111.195

# ------------------------------------------------------------------ זיהוי גשם

THRESH_DBZ = 20.0       # ~0.65 מ"מ/שעה - "גשם קל, יותר מטפטוף"
MIN_CLUSTER_KM2 = 20.0  # אשכול קטן מזה נחשב רעש
MIN_CELLS = int(MIN_CLUSTER_KM2 / CELL_KM ** 2)

# תנועה וחיזוי
MIN_CORR = 0.25          # מתחת לזה אומדן תנועה נפסל
MIN_SPEED_KMH = 5.0
MAX_SPEED_KMH = 120.0
MAX_LEAD_MIN = 120
STEP_MIN = 5
NOW_RADIUS_KM = 4.0
BASE_RADIUS_KM = 5.0     # רדיוס "פגיעה" סביב הגבעה
SPREAD_PER_KM = 0.08     # הרדיוס גדל עם המרחק (אי-ודאות בכיוון)
SPEED_UNCERTAINTY = (1.25, 0.8)  # טווח ETA: מהיר / איטי

# התראות - מסלול המערכות (גשם שמגיע מהים)
DISPLAY_HALF_MIN = 5      # 2.12: הטווח שמוצג בהודעה: החציון ועוד/פחות 5-10 דקות (במקום p10-p90)
DISPLAY_HALF_MAX = 10
DISPLAY_WIDE_HALF = (10, 15)   # 3.4: בוודאות בינונית הטווח רחב יותר (14:07: "14:07-14:14" והגשם הגיע 14:27)
DISPLAY_WIDE_NC_P = 0.8        # ודאות בינונית = ציון מתחת ל-3, אלא אם החיזוי לנקודה בטוח (80%+)
EARLY_MIN = 45           # התראה מוקדמת כש-ETA <= 45 דקות
IMMINENT_MIN = 20        # התראה "מגיע עכשיו" כש-ETA <= 20 דקות
MIN_SCORE_SYSTEM = 3     # 0-3. נדרש 3 (גבוהה) למסלול המערכות
MIN_ALERT_AREA_KM2 = 100.0
PERSIST_MIN_CELLS = 3 * MIN_CELLS
STAGE_RANK = {"early": 1, "imminent": 2, "now": 3}

# מסלול תאים: תאים קטנים וקומפקטיים קרוב לגבעה, נעקבים על השדה הגולמי
CELL_ZONE_KM = 60.0
CELL_MIN_DBZ = 15.0
CELL_PEAK_DBZ = 22.0
CELL_MIN_CELLS = 3
CELL_MAX_CELLS = 60
CELL_MAX_ETA_MIN = 30
CELL_MAX_SPEED_KMH = 90.0
CELL_MIN_APPROACH_KMH = 5.0
CELL_HIT_BASE_KM = 4.0
CELL_HIT_SPREAD = 0.10
MIN_SCORE_CELL = 3
# 29.11: אחרי היום הראשון של הסערה (אף התראה למרות גשם חזק)
NOW_MIN_SCORE = 2              # גשם מעל הבית: מספיקים 2 מ-3
NOWCAST_BOOST_P = 0.8          # חיזוי לנקודה בטוח: מספיקים 2 מ-3
OTHER_RADAR_MAX_AGE_MIN = 20
RV_CONFIRM_FRAMES = 2          # 3.4: RainViewer לבד ("גשם מעל הבית" כשמכ"ם השירות לא רואה גשם עד 4 ק"מ) רק בשני פריימים ברצף
# 3.3: לקחים מ-29.11
NC_SOLO_RANGE_KM = 60.0        # החיזוי לנקודה רץ לבד כשיש גשם עד 60 ק"מ
NC_SOLO_P = 0.6                # ומקבע שלב כש-60%+ מהתרחישים פוגעים בבית
CLOSE_RAIN_KM = 4.0           # 2.12: גשם עד 4 ק"מ (מעל הסף של "גשם באזור") = "עלול להתחיל בכל רגע"
NEARBY_KM = 10.0               # גשם באזור: עד 10 ק"מ מהבית
NEARBY_DBZ = 25.0              # גשם ממשי (~1.5 מ"מ/שעה), בשני פריימים רצופים
# 3.4: "גשם באזור" רק כשהגשם יכול להגיע. כשהתנועה ברורה (מהירות 15+ קמ"ש, עקבית, איכות 0.4+) הגשם צריך
# להיות בצד שממנו הוא מגיע (או עד 4 ק"מ), והחיזוי לנקודה לא בטוח שהוא יחלוף (10%+). ב-3.12 בשעות 11:07,
# 16:12 ו-17:12 נשלח "גשם באזור" על גשם שהחיזוי נתן לו 0-7% והתרחק, ולא ירד
NEARBY_MOTION_KMH = 15.0
NEARBY_MOTION_Q = 0.4
NEARBY_VETO_P = 0.10
# 3.3: ספים נלמדים (thresholds.py). שני הספים שלמעלה הם רק נקודת ההתחלה: הבוט מזיז אותם לבד,
# צעד אחד בכל פעם ובתוך הגבולות, לפי מה שקרה אחרי כל אות (גשם בזמן / פספוס / התראת שווא)
RAIN_REPORT_BEFORE_MIN = 20    # 2.12: אות "גשם באזור" עד 20 דק' אחרי דיווח "גשם" הוא לא התראת שווא (הגשם עוד יורד).
                               # 3.4: היה 60. דיווח "גשם" מלפני שעה חסם כל מקרה שלילי ביום גשום (11:07, 16:12 ב-3.12)
THR_LEARN = {
    "nearby_dbz": {"range": (25.0, 35.0, 1.0)},   # (מינימום, מקסימום, צעד). 3.4: מינימום 25 (היה 22, ירד ל-23 ב-3.12)
    "solo_p": {"range": (0.45, 0.85, 0.05)},
    "miss_cost": 2,       # פספוס גרוע פי 2 מהתראת שווא
    "min_pos": 3,         # לפחות 3 התחלות גשם עם אות
    "min_neg": 3,         # ולפחות 3 מקרים בלי גשם, לפני שמזיזים סף
    "max_cases": 40,
}
MIN_SCORE_CELL_NOW_STRONG = 2
CELL_NOW_STRONG_DBZ = 28.0
CELL_SANITY_SPEED_RATIO = 1.6
CELL_SANITY_ANGLE_DEG = 60.0

# 3.1: מגמת עוצמה. הפרש של 4 dBZ ומעלה בין הפריים האחרון לממוצע הקודמים = מתחזק / נחלש
TREND_DBZ = 4.0
# 3.1: תא שגווע (ירד 6+ dBZ מהשיא שלו ועכשיו חלש מ-26) לא מתריע - תאים קטנים כאלה מתפוגגים
CELL_DECAY_DBZ = 6.0
CELL_DECAY_MAX_PEAK = 26.0

# 3.1: תא שהתפתח במקום ממש ליד הגבעה (לא הגיע מהים). דרישות:
# נצפה בשני הפריימים האחרונים, שיא 30+ dBZ, כמעט לא זז, לא היה שם לפני 30 דקות (לא הד קרקע)
POPUP_EDGE_KM = 6.0
POPUP_PEAK_DBZ = 30.0
POPUP_MAX_SPEED_KMH = 10.0
POPUP_CLEAR_DBZ = 20.0

# 3.2: התראת "מעקב" - מערכת גשם בים שתגיע בעוד 45-90 דקות. רק בתנאים מחמירים:
# ציון 3, תנועה איכותית, מערכת גדולה, לא נחלשת, והתחזית מסכימה שיירד גשם באותו זמן
WATCH_MAX_MIN = 90
WATCH_MIN_QUALITY = 0.5
WATCH_MIN_SCORE = 2           # 2.12: היה 3. זיהוי מוקדם נשלח רק אחרי הפסקה ארוכה, אז אפשר פחות מחמיר
INDICATION_DRY_H = 6          # 2.12: זיהוי מוקדם רק אחרי 6 שעות בלי גשם אצלך ובלי התראות
WATCH_MIN_AREA_KM2 = 200.0
WATCH_GAP_MIN = 180          # לכל היותר פעם ב-3 שעות
WATCH_AFTER_ALERT_MIN = 90   # לא אם כבר נשלחה התראה רגילה לאחרונה

# 3.2: "הגשם מתחזק" - בזמן גשם, מעבר לגשם חזק (40+ dBZ) כשההתראה האחרונה הייתה על גשם חלש/בינוני
HEAVY_DBZ = 40.0
HEAVY_PREV_MAX_DBZ = 35.0

# 3.2: חיזוי לנקודה (nowcast.py) - הרצה אחורה מהגבעה על שדה תנועה מקומי, עם אנסמבל
NC_MEMBERS = 40              # מספר התרחישים
NC_HIT_KM = 2.5              # "גשם אצלי" = גשם במרחק 2.5 ק"מ מהנקודה
NC_SPEED_SIGMA = 0.12        # פיזור המהירות בין התרחישים (12%), גדל כשהתנועה פחות אמינה
NC_ANGLE_SIGMA_DEG = 6.0     # פיזור הכיוון (מעלות), גדל כשהתנועה פחות אמינה
NC_BLOCK_CELLS = 24          # אזור לתנועה מקומית: 24 תאים = 48 ק"מ
NC_BLOCK_STRIDE = 12         # חפיפה של חצי אזור
NC_BLOCK_MIN_RAIN = 25       # מינימום תאי גשם באזור כדי לאמוד בו תנועה
NC_BLOCK_MIN_Q = 0.45        # איכות מינימלית של אומדן אזורי
NC_BLOCK_MAX_DEV_KMH = 15.0  # סטייה מותרת של אזור מהתנועה הכללית: 15 קמ"ש,
NC_BLOCK_MAX_DEV_RATIO = 0.6 # או 60% מהמהירות הכללית (הגדול מביניהם)
NC_BLOCK_MAX_ANGLE_DEG = 45.0
NC_BLOCK_SIGMA_KM = 20.0     # רדיוס ההשפעה של אזור
NC_GLOBAL_WEIGHT = 0.15      # משקל התנועה הכללית (בסיס, בעיקר איפה שאין אזורים)
NC_MIN_P = 0.5               # מעל הסיכוי הזה החיזוי לנקודה קובע את זמן ההגעה בהודעה
NC_MISS_P = 0.25             # מתחת לזה: "ייתכן שיחלוף לידך" בהודעה

# חשד לפספוס: הד קרוב בלי התראה => נשמרים תמונה ונתונים לבדיקה
SUSPICIOUS_RADIUS_KM = 10.0
SUSPICIOUS_MIN_CELLS = 2
SUSPICIOUS_MIN_DBZ = 20.0

# השתקה
COOLDOWN_MIN = 90        # חזרה על אותו שלב באותו אירוע
EPISODE_GAP_MIN = 60     # בלי זיהוי שעובר את סף ההתראה כל כך הרבה זמן = אירוע חדש
NOW_CLEAR_FRAMES_MIN = 15  # 30.11: או 15 דקות בזמני הפריימים (3 פריימים יבשים) - לא תלוי באיחור המכ"ם
STRONGER_WAVE_DBZ = 10.0      # 2.12: גשם שמגיע חזק ב-10+ dBZ מה"יורד גשם" הקודם (שעבר בקצה) = גל חדש
STRONGER_WAVE_FRAMES_MIN = 10 # אחרי פריים יבש אחד מעל הבית (10 דקות בזמני הפריימים)
NOW_CLEAR_MIN = 20       # אחרי "כעת", כך הרבה זמן בלי גשם מעל הגבעה = גל חדש מותר להתריע
USER_RAIN_NOW_MIN = 60   # 3.4: כתבת "גשם" בשעה האחרונה (ולא "יבש" אחריו) -> לא שולחים לך "יורד גשם" מאוחר על אותו גל
STALE_ALERT_MIN = 15     # 3.4: לא שולחים התראה חדשה (חוץ מ"יורד גשם") על פריים ישן מ-15 דקות (11:07 על פריים 10:50)
RESUME_NEARBY = False    # 3.4: "גשם באזור" שחוזר אחרי "כבר לא צפוי" לא מצלצל שוב (17:12 ב-3.12)

# 3.1: "הגשם עבר" - נשלח פעם אחת אחרי התראת "כעת", כשאין הד ב-10 ק"מ ואין גשם בדרך
RAIN_END_CLEAR_MIN = 25
RAIN_END_MAX_AGE_H = 3
RAIN_END_UPWIND_KM = 20.0     # 2.12: לא "הגשם נגמר" כשיש גשם עד 20 ק"מ שנע אלינו מהר
RAIN_END_UPWIND_SPEED = 25.0

# 3.1: בריאות המכ"ם - הודעה אחת אם אין מכ"ם תקין כל כך הרבה דקות, והודעה כשהוא חוזר
RADAR_DOWN_ALERT_MIN = 30

# 3.2: מצב סערה. כשיש גשם עד 100 ק"מ (או התראה / מעקב), הריצה לא נגמרת אחרי פריים אחד: היא נשארת
# פתוחה עד STORM_BUDGET_MIN דקות, בודקת כל 45 שניות אם RainViewer פרסם פריים חדש, ומנתחת אותו מיד.
# כך התראה יוצאת דקה-שתיים אחרי שהפריים קיים, ולא עד 9 דקות אחריו
STORM_RADIUS_KM = 100.0
STORM_HOLD_MIN = 30          # מצב הסערה נשאר 30 דקות אחרי הפעם האחרונה שנראה גשם בטווח
STORM_POLL_S = 45
STORM_MIN_RUN_GAP_S = 90     # לא יותר מניתוח אחד כל 90 שניות (גם כשהפריים החדש לא נטען)
STORM_TAIL_MIN = 0.75        # 3.3: לא מתחילים ניתוח חדש פחות מ-45 שניות לפני סוף התקציב (תקציב 4 דקות)
STATUS_PUBLISH = os.environ.get("STATUS_PUBLISH") == "1"   # פרסום הדשבורד אחרי כל פריים (ב-workflow)

# 3.2: הודעה חיה. אחרי התראה מוקדמת / מיידית, אותה הודעה מתעדכנת בכל פריים חדש (בלי צלצול).
# מגיע הגשם -> התראת "כעת" רגילה (עם צלצול). שני פריימים ברצף בלי גשם בדרך -> ההודעה מתעדכנת
# ל"כבר לא צפוי", ואם הגשם חוזר נשלחת התראה חדשה עם צלצול
LIVE_MAX_MIN = 60            # 2.12: היה 90 (ההודעה של 08:37 נערכה עד 10:07, אחרי שכבר הגיע גל אחר)
LIVE_AFTER_WINDOW_MIN = 10   # 2.12: עורכים עד סוף הטווח שהוצג בהודעה ועוד 10 דקות, לא יותר
REALERT_VALID_MIN = 30       # 2.12: בקשת "הודעה חדשה" (התחזית זזה) תקפה חצי שעה
LIVE_SHIFT_MAX_MIN = 20      # 2.12: זמן ההגעה זז ביותר מ-20 דקות -> הודעה חדשה במקום עריכה
LIVE_CANCEL_FRAMES = 2

# 3.2: מערכת הלמידה (learn.py)
LEARN_DRY_MIN = 30           # התחלת גשם = פריים רטוב אחרי 30+ דקות יבשות בנקודה
LEARN_WINDOW_MIN = 150       # בודקים חיזויים מ-2.5 השעות שלפני ההתחלה
LEARN_MATCH_MIN = 60         # חיזוי שטעה ביותר משעה כנראה היה על מערכת אחרת: לא נספר
LEARN_FALSE_AFTER_MIN = 30   # התראה שעברו 30 דקות מסוף הטווח שלה בלי גשם = התראת שווא
LEARN_MAX_SAMPLES = 300
LEARN_MIN_SAMPLES = 6        # מתחת לזה לא משנים פרמטרים
LEARN_PRIOR_N = 8            # "כיווץ": עם 8 דגימות התיקון הוא חצי ממה שהנתונים מראים
LEARN_SCALE_RANGE = (0.7, 1.4)
LEARN_SPREAD_RANGE = (0.7, 1.6)   # 2.12: היה עד 2.0, והטווחים הגיעו ל-17-61 דקות
SPREAD_DAYS = 3                   # 2.12: רוחב הטווח נלמד רק מדגימות של 3 הימים האחרונים
SPREAD_MAX_LEAD_MIN = 60          # ורק מחיזויים של עד שעה קדימה (אלה שההתראות נשענות עליהם)
# נקודת ההתחלה של הלמידה: מה שנלמד בבדיקה לאחור על אירועי 7-8 בנובמבר 2026 (מכ"ם השירות המטאורולוגי,
# 205 פריימים, 6 התחלות גשם, 35 דגימות). הגשם הגיע בממוצע ~10% מוקדם מהחיזוי, והטווח היה צר מדי.
# הלמידה החיה "מכווצת" לכיוון הערכים האלה (ולא לכיוון 1) עד שיש לה מספיק דגימות משלה
LEARN_SEED = {"system": {"eta_scale": 0.90, "spread": 1.3}, "cell": {"eta_scale": 1.0, "spread": 1.0}}

# 3.2: למידה מכל פריים (verify.py) - אימות התנועה של לפני 30 דקות מול המכ"ם עכשיו, גם בגשם חלש
VERIFY_LEAD_MIN = 30
VERIFY_MIN_DBZ = 15.0        # גם טפטוף נספר
VERIFY_MIN_CELLS = 40        # לפחות 160 קמ"ר של גשם בשני הפריימים
VERIFY_MIN_Q = 0.35          # התאמה מינימלית כדי שהדגימה תיחשב
VERIFY_FACTORS = tuple(round(0.6 + 0.05 * k, 2) for k in range(19))   # 0.60 .. 1.50
VERIFY_ANGLES = tuple(range(-20, 21, 5))
VERIFY_KEEP_FRAMES = 8
VERIFY_WEIGHT = 0.25         # דגימת אימות שווה רבע מדגימת "הגשם התחיל אצלך"
LEARN_ROT_PRIOR_N = 20
LEARN_ROT_RANGE = (-15.0, 15.0)
USER_MATCH_MIN = 30          # דיווח שלך עד 30 דקות מהתחלת הגשם במכ"ם = אותו אירוע
USER_CONTINUE_MIN = 20       # 30.11: "גשם" שני עד 20 דקות אחרי הקודם = אותו גשם. אחרי זה רק אם המכ"ם
                             # ראה גשם מעל הבית ב-15 הדקות שלפני (אחרת הייתה הפוגה, וזה גשם חדש)
USER_SAME_EVENT_MIN = 90     # 29.11: "גשם" שני עד 90 דקות אחרי הקודם (בלי "יבש" ביניהם) = אותו גשם, לא התחלה חדשה

# 30.11: דיווחי משפחה (family.py, docs/report.html). שני הסודות ב-GitHub; בלעדיהם כבוי
FAMILY_CSV_URL = os.environ.get("FAMILY_CSV_URL")   # גיליון התשובות של טופס Google כ-CSV
FAMILY_CODES = os.environ.get("FAMILY_CODES")       # "אמא:k3x9,אבא:p2m7" - רק קודים ברשימה נספרים
FAMILY_RATE_MIN = 10         # לחיצה אחת לאדם כל 10 דקות
FAMILY_NEAR_KM = 10.0        # לחיצה בודדת כשהמכ"ם לא רואה גשם עד 10 ק"מ ממתינה לאישור של עוד מישהו

# ------------------------------------------------------------------ Open-Meteo (תחזית)

FORECAST_ENABLED = os.environ.get("FORECAST", "1") != "0"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
FORECAST_CACHE_MIN = 15
FORECAST_RAIN_MM = 0.1        # משבצת של 15 דקות עם 0.1 מ"מ ומעלה = "התחזית צופה גשם"
# חיזוק ודאות: מערכת בציון 2 עם תנועה עקבית, כשהתחזית צופה גשם בחלון ההגעה
FORECAST_BOOST_MM = 0.2
FORECAST_BOOST_PROB = 60
# הודעת "צפוי גשם בשעות הקרובות"
HEADSUP_PROB = 70
HEADSUP_MM = 1.0
HEADSUP_HOURS = 3
HEADSUP_GAP_H = 12            # לכל היותר פעם ב-12 שעות
HEADSUP_AFTER_ALERT_H = 3     # לא אחרי התראת מכ"ם (כבר יודעים שיורד גשם)

# ------------------------------------------------------------------ השירות המטאורולוגי (מד גשם)

IMS_TOKEN = os.environ.get("IMS_TOKEN") or None
IMS_STATION = os.environ.get("IMS_STATION", "54")    # 54 = בית דגן, כ-6 ק"מ מהגבעה
IMS_STATION_NAMES = {"54": "בית דגן"}
IMS_URL = "https://api.ims.gov.il/v1/envista/stations/{station}/data/latest"
IMS_MAX_AGE_MIN = 30

# ------------------------------------------------------------------ סכמת הצבעים של RainViewer

# Universal Blue (גשם), dBZ 15..64, ועוד 65 ו-75+
_UB_HEX = (
    "88ddee 6cd1eb 51c5e8 36bae5 1baee2 00a3e0 009ad5 0091ca 0088bf 007fb4 "
    "0077aa 0070a3 00699c 006295 005b8e 005588 005180 004e78 004a70 004768 "
    "ffee00 ffe000 ffd200 ffc500 ffb700 ffaa00 ff9f00 ff9500 ff8b00 ff8100 "
    "ff4400 f23600 e62800 d91b00 cd0d00 c10000 a80000 8f0000 760000 5d0000 "
    "ffaaff ff9fff ff95ff ff8bff ff81ff ff77ff ff6cff ff62ff ff58ff ff4eff"
).split()
LUT_DBZ = np.array(list(range(15, 65)) + [65, 75], dtype=np.float32)
LUT_RGB = np.array([[int(h[i:i + 2], 16) for i in (0, 2, 4)] for h in _UB_HEX + ["ffffff", "00ff00"]],
                   dtype=np.int32)
