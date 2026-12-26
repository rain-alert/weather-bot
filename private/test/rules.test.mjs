// מי יכול לקרוא את האתר הפרטי. רץ מול האמולטור של Firestore עם אותם כללים שמתפרסמים (private/firestore.rules)
import fs from 'node:fs';
import {after, before, test} from 'node:test';
import {assertFails, assertSucceeds, initializeTestEnvironment} from '@firebase/rules-unit-testing';
import {collection, doc, getDoc, getDocs, limit, orderBy, query, setDoc, deleteDoc} from 'firebase/firestore';

const OWNER = 'owner-123', rules = fs.readFileSync(new URL('../firestore.rules', import.meta.url), 'utf8').replaceAll('__OWNER_UID__', OWNER);
const google = {email_verified: true, firebase: {sign_in_provider: 'google.com', identities: {}}};
let env;

before(async () => {
  env = await initializeTestEnvironment({projectId: 'demo-rain', firestore: {rules}});
  await env.withSecurityRulesDisabled(async c => {
    for (const p of ['messages/1', 'photos/1', 'rows/2026122600', 'state/status', 'state/memory', 'config/owner', 'anything/else']) await setDoc(doc(c.firestore(), p), {at: 1});
  });
});
after(() => env.cleanup());

const strangers = {
  'בלי כניסה': () => env.unauthenticatedContext(),
  'חשבון Google אחר': () => env.authenticatedContext('someone-else', google),
  'הקוד של הבעלים בלי Google': () => env.authenticatedContext(OWNER, {firebase: {sign_in_provider: 'password', identities: {}}}),
  'כניסה אנונימית': () => env.authenticatedContext('anon', {firebase: {sign_in_provider: 'anonymous', identities: {}}}),
};
for (const [name, who] of Object.entries(strangers)) {
  test(`${name}: לא קורא ולא כותב`, async () => {
    const db = who().firestore();
    for (const p of ['messages/1', 'photos/1', 'rows/2026122600', 'state/status', 'state/memory', 'config/owner', 'anything/else']) await assertFails(getDoc(doc(db, p)));
    for (const c of ['messages', 'photos', 'rows', 'state', 'config', 'anything']) await assertFails(getDocs(collection(db, c)));
    await assertFails(getDocs(query(collection(db, 'messages'), orderBy('at', 'desc'), limit(1))));
    await assertFails(setDoc(doc(db, 'messages/new'), {at: 2}));
    await assertFails(setDoc(doc(db, 'config/owner'), {uid: 'someone-else'}));
    await assertFails(deleteDoc(doc(db, 'messages/1')));
  });
}
test('הבעלים: קורא הכול, ולא כותב מהדפדפן', async () => {
  const db = env.authenticatedContext(OWNER, google).firestore();
  await assertSucceeds(getDoc(doc(db, 'messages/1')));
  await assertSucceeds(getDocs(query(collection(db, 'messages'), orderBy('at', 'desc'), limit(1))));
  await assertSucceeds(getDoc(doc(db, 'state/status')));
  await assertFails(setDoc(doc(db, 'messages/new'), {at: 2}));
  await assertFails(deleteDoc(doc(db, 'messages/1')));
});
test('לפני שנקבע בעלים: נעול לכולם', async () => {
  const locked = await initializeTestEnvironment({projectId: 'demo-locked', firestore: {rules: rules.replaceAll(OWNER, 'none')}});
  await assertFails(getDoc(doc(locked.authenticatedContext(OWNER, google).firestore(), 'messages/1')));
  await locked.cleanup();
});
