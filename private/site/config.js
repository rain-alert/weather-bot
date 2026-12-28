// פרטי החיבור הציבוריים של Firebase. אלה לא סודות: ההגנה היא בכללי ההרשאה של השרת (private/firestore.rules)
export const FIREBASE = {
  apiKey: 'AIzaSyDSn6m-2ADlSbWkRq6btx-KDwrYqbFmPBU',
  authDomain: 'rain-private.firebaseapp.com',
  projectId: 'rain-private',
  appId: '1:1025999821214:web:0f7e6647c3a8d75ef65e8f'
};
export const PUBLIC_SITE = 'https://rain-alert.github.io/weather-bot/';
export const REPO = 'https://github.com/rain-alert/weather-bot';
// הקובץ שהאתר הציבורי קורא. GitHub שומר כל כתובת ל-5 דקות, ושם הריפו באותיות אחרות הוא כתובת אחרת (כמו raw ב-docs/app.js)
export const publicFile = key => `https://raw.githubusercontent.com/${'rain-alert/weather-bot'.replace(/[a-z]/g, c => { const up = key % 2; key = Math.floor(key / 2); return up ? c.toUpperCase() : c; })}/status/public.json`;
export const FORECAST = 'https://raw.githubusercontent.com/rain-alert/weather-bot/forecast/index.json';      // הקובץ הציבורי של מנוע התחזית
