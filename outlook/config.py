"""המודלים, המקומות והקבועים של מנוע התחזית"""
import json
import os

HERE = os.path.dirname(__file__)
BUCKET = 'openmeteo/data_run'                                   # הריצות המלאות של Open-Meteo ב-AWS, בלי מפתח ובלי מכסה
LATEST = 'https://openmeteo.s3.amazonaws.com/data_run/%s/latest.json'
HOURS = 192                                                     # שעות לכל מקום: מחצות של היום ועד סוף היום השביעי
UA = {'User-Agent': 'Mozilla/5.0 (rain-alert-bot; forecast engine)'}

# מזהה -> שם באתר, הסבר קצר, המזהה ב-API של Open-Meteo (לגיבוי בדפדפן), שעות הריצה, השעות שבהן הריצה
# מגיעה רחוק יותר (long), צורת הרשת וגודל המשבצת בק"מ.
# הרשימה נבחרה לפי הבדיקה מול 35 תחנות מדידה (notes/FORECAST.md). הסדר הוא סדר ההצגה
MODELS = {
    'ecmwf_ifs': dict(name='ECMWF', about='המודל האירופי', api='ecmwf_ifs', runs=(0, 6, 12, 18), long=(0, 12), shape=(1, 6599680), km=9),
    'dwd_icon_eu_native': dict(name='ICON-EU', about='הגרמני, אזורי', api='icon_eu', runs=(0, 3, 6, 9, 12, 15, 18, 21), long=(0, 6, 12, 18), shape=(1, 768608), km=6.5),
    'dwd_icon_global_native': dict(name='ICON', about='הגרמני, עולמי', api='icon_global', runs=(0, 6, 12, 18), long=(0, 12), shape=(1, 2949120), km=13),
    'ncep_gfs013': dict(name='GFS', about='המודל האמריקאי', api='gfs_global', runs=(0, 6, 12, 18), long=(0, 6, 12, 18), shape=(1536, 3072), km=13),
    'ukmo_global_deterministic_10km': dict(name='UKMO', about='המודל הבריטי', api='ukmo_global_deterministic_10km', runs=(0, 6, 12, 18), long=(0, 12), shape=(1920, 2560), km=10),
    'meteofrance_arpege_europe': dict(name='ARPEGE', about='המודל הצרפתי', api='arpege_europe', runs=(0, 6, 12, 18), long=(0, 6, 12, 18), shape=(521, 741), km=11),
    'cmc_gem_gdps_15km': dict(name='GEM', about='המודל הקנדי', api='gem_global', runs=(0, 12), long=(0, 12), shape=(1201, 2400), km=15),
    'cma_grapes_global': dict(name='GRAPES', about='המודל הסיני', api='cma_grapes_global', runs=(0, 6, 12, 18), long=(0, 6, 12, 18), shape=(1440, 2880), km=13),
    'ecmwf_aifs025_single': dict(name='AIFS', about='בינה מלאכותית, אירופי', api='ecmwf_aifs025_single', runs=(0, 6, 12, 18), long=(0, 6, 12, 18), shape=(721, 1440), km=25),
    'dwd_aicon_global_native': dict(name='AICON', about='בינה מלאכותית, גרמני', api='dwd_aicon_global_native', runs=(0, 6, 12, 18), long=(0, 12), shape=(1, 2949120), km=13),
}
MIN_MODELS = 5          # פחות מזה: לא נותנים תשובה לשעה הזו
MAX_RUN_AGE_H = 36      # ריצה ישנה יותר לא נחשבת "עכשיו"


def load(name):
    with open(os.path.join(HERE, name), encoding='utf-8') as f:
        return json.load(f)
