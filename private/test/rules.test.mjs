// מי יכול לקרוא את האתר הפרטי. רץ מול האמולטור של Firestore עם אותם כללים שמתפרסמים (private/firestore.rules)
import fs from 'node:fs';
import {after, before, test} from 'node:test';
import {assertFails, assertSucceeds, initializeTestEnvironment} from '@firebase/rules-unit-testing';
import {collection, doc, getDoc, getDocs, limit, orderBy, query, serverTimestamp, setDoc, deleteDoc, Timestamp, updateDoc} from 'firebase/firestore';

const OWNER = 'owner-123', rules = fs.readFileSync(new URL('../firestore.rules', import.meta.url), 'utf8').replaceAll('__OWNER_UID__', OWNER);
const google = {email_verified: true, firebase: {sign_in_provider: 'google.com', identities: {}}};
let env;

before(async () => {
  env = await initializeTestEnvironment({projectId: 'demo-rain', firestore: {rules}});
  await env.withSecurityRulesDisabled(async c => {
    for (const p of ['messages/1', 'photos/1', 'rows/2026122600', 'reports/old', 'state/status', 'state/memory', 'config/owner', 'anything/else']) await setDoc(doc(c.firestore(), p), {at: 1});
  });
});
after(() => env.cleanup());

const ago = min => Timestamp.fromMillis(Date.now() - min * 60000);
const rain = (x = {}) => ({kind: 'rain', t: ago(5), mode: 'ago', about: true, at: serverTimestamp(), done: false, ...x});
const undo = (x = {}) => ({kind: 'undo', of: 'old', at: serverTimestamp(), done: false, ...x});
const put = (db, d) => setDoc(doc(collection(db, 'reports')), d);

const strangers = {
  'בלי כניסה': () => env.unauthenticatedContext(),
  'חשבון Google אחר': () => env.authenticatedContext('someone-else', google),
  'הקוד של הבעלים בלי Google': () => env.authenticatedContext(OWNER, {firebase: {sign_in_provider: 'password', identities: {}}}),
  'כניסה אנונימית': () => env.authenticatedContext('anon', {firebase: {sign_in_provider: 'anonymous', identities: {}}}),
};
for (const [name, who] of Object.entries(strangers)) {
  test(`${name}: לא קורא ולא כותב`, async () => {
    const db = who().firestore();
    for (const p of ['messages/1', 'photos/1', 'rows/2026122600', 'reports/old', 'state/status', 'state/memory', 'config/owner', 'anything/else']) await assertFails(getDoc(doc(db, p)));
    for (const c of ['messages', 'photos', 'rows', 'reports', 'state', 'config', 'anything']) await assertFails(getDocs(collection(db, c)));
    await assertFails(put(db, rain()));
    await assertFails(put(db, undo()));
    await assertFails(getDocs(query(collection(db, 'messages'), orderBy('at', 'desc'), limit(1))));
    await assertFails(setDoc(doc(db, 'messages/new'), {at: 2}));
    await assertFails(setDoc(doc(db, 'config/owner'), {uid: 'someone-else'}));
    await assertFails(deleteDoc(doc(db, 'messages/1')));
  });
}
test('הבעלים: קורא הכול, ולא כותב מהדפדפן שום דבר חוץ מדיווח', async () => {
  const db = env.authenticatedContext(OWNER, google).firestore();
  await assertSucceeds(getDoc(doc(db, 'messages/1')));
  await assertSucceeds(getDocs(query(collection(db, 'messages'), orderBy('at', 'desc'), limit(1))));
  await assertSucceeds(getDoc(doc(db, 'state/status')));
  await assertFails(setDoc(doc(db, 'messages/new'), {at: 2}));
  await assertFails(deleteDoc(doc(db, 'messages/1')));
});
test('דיווח של הבעלים: עכשיו, לפני כמה דקות, שעה מסוימת, וביטול', async () => {
  const db = env.authenticatedContext(OWNER, google).firestore();
  await assertSucceeds(put(db, rain({t: ago(0), mode: 'now', about: false})));
  await assertSucceeds(put(db, rain({t: ago(-1), mode: 'now', about: false})));      // שעון שמקדים בדקה
  await assertSucceeds(put(db, rain()));
  await assertSucceeds(put(db, rain({t: ago(25 * 60 - 1), mode: 'hour', about: false})));
  await assertSucceeds(put(db, undo()));
  await assertSucceeds(getDocs(query(collection(db, 'reports'), orderBy('at', 'desc'), limit(60))));
});
test('דיווח של הבעלים: רק בצורה הזו, ובלי לשנות או למחוק', async () => {
  const db = env.authenticatedContext(OWNER, google).firestore(), bad = {
    'שעה עתידית': rain({t: ago(-10)}), 'לפני יומיים': rain({t: ago(48 * 60)}), 'שעה שהיא טקסט': rain({t: '18:00'}), 'בלי שעה': (({t, ...x}) => x)(rain()),
    'סוג אחר': rain({kind: 'dry'}), 'דרך אחרת': rain({mode: 'x'}), 'שדה מיותר': rain({text: 'x'}), 'בערך שהוא טקסט': rain({about: 'yes'}),
    'שעון של הטלפון': rain({at: Timestamp.now()}), 'כבר טופל': rain({done: true}), 'עם תוצאה': rain({result: 'onset'}),
    'ביטול של דיווח שאין': undo({of: 'nothing'}), 'ביטול בלי מספר': undo({of: 7}), 'ביטול עם נתיב': undo({of: 'a/../messages/1'}), 'ביטול עם שדה מיותר': undo({t: ago(1)}),
  };
  for (const [name, d] of Object.entries(bad)) await assertFails(put(db, d)).catch(() => { throw Error('התקבל: ' + name); });
  await assertFails(setDoc(doc(db, 'reports/old'), rain()));
  await assertFails(updateDoc(doc(db, 'reports/old'), {done: true}));
  await assertFails(deleteDoc(doc(db, 'reports/old')));
  await assertFails(setDoc(doc(db, 'reports/old/more/1'), rain()));
});
test('לפני שנקבע בעלים: נעול לכולם', async () => {
  const locked = await initializeTestEnvironment({projectId: 'demo-locked', firestore: {rules: rules.replaceAll(OWNER, 'none')}});
  await assertFails(getDoc(doc(locked.authenticatedContext(OWNER, google).firestore(), 'messages/1')));
  await assertFails(put(locked.authenticatedContext(OWNER, google).firestore(), rain()));
  await locked.cleanup();
});
