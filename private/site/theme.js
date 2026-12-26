// ערכת הנושא נקבעת לפני הציור, בלי הבהוב. קובץ נפרד, כי מדיניות האבטחה של הדף לא מרשה קוד בתוך ה-HTML
try { const t = localStorage.getItem('theme'); if (t) document.documentElement.dataset.theme = t; } catch (e) {}
