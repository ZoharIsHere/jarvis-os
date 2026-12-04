// Tiny mock of the JARVIS core API (CONTRACT §3) so the HUD can be previewed in a browser.
// Usage: node mock-core.mjs   (port 47800, token "mock-token")
// Extra: POST /__mock/emit {type,data}  pushes an event to every connected HUD (used by screenshots.mjs).
import http from "node:http";
import { WebSocketServer } from "ws";

const PORT = Number(process.env.PORT || 47800), TOKEN = "mock-token";
const secrets = [
  { name: "GEMINI_API_KEY", label: "Gemini API key", help_url: "https://aistudio.google.com/app/apikey", set: false, required: true },
  { name: "NOTION_TOKEN", label: "Notion integration token", help_url: "https://www.notion.so/profile/integrations", set: false, required: true },
  { name: "GROQ_API_KEY", label: "Groq API key (fallback)", help_url: "https://console.groq.com/keys", set: false, required: false },
];
const connectors = [
  { id: "notion", name: "Notion", ok: false, error: "token missing" },
  { id: "garmin", name: "Garmin Connect", ok: false, error: null, kind: "login" },
  { id: "mashov", name: "Mashov", ok: true, error: null, kind: "login" },
  { id: "calendar", name: "Google Calendar", ok: true, error: null },
];
if (process.env.MOCK_SETUP === "done") secrets.forEach((s) => (s.set = true));
const settings = { local_model: "qwen3:4b", voice_enabled: true, gauntlet_armed: false, wake_word_enabled: true };

const clients = new Set();
const send = (ws, type, data = {}) => ws.readyState === 1 && ws.send(JSON.stringify({ type, data }));
const bcast = (type, data) => clients.forEach((c) => send(c, type, data));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const L = {
  planner: () => ({ mode: "planner", accent: "cyan", panels: [
    { id: "day", type: "timeline", title: "Today · Sat 28 Nov", span: 1, data: { start: "07:00", end: "22:00", now: "11:20", events: [
      { start: "08:00", end: "09:30", title: "Intro to CS · lecture", location: "Gilman 301", kind: "" },
      { start: "10:00", end: "10:45", title: "Run · 6 km easy", kind: "focus" },
      { start: "11:30", end: "13:00", title: "Linear Algebra · tirgul", location: "Bar-Ilan", kind: "" },
      { start: "14:00", end: "16:00", title: "Deep work · Jarvis HUD", kind: "focus" },
      { start: "17:30", end: "18:30", title: "Math tutoring · Noam", kind: "warn" },
      { start: "20:00", end: "21:30", title: "Date night · Hilla", kind: "" } ] } },
    { id: "next", type: "metric", title: "Next event", span: 1, data: { value: "11:30", label: "Linear Algebra · tirgul", delta: "in 10 min", trend: "flat", sub: "Gilman 301 · bring problem set 5" } },
    { id: "due", type: "list", title: "Deadlines", span: 1, data: { items: [
      { label: "Calculus HW 6", value: "Mon", tag: "due", state: "warn" },
      { label: "Discrete Math quiz", value: "Wed", detail: "Chapters 4–6" },
      { label: "Unit 81 · Gamma prep set", value: "Fri" } ] } },
    { id: "tasks", type: "checklist", title: "Tasks", span: 2, data: { items: [
      { id: "t1", label: "Finish Linear Algebra problem set 5", done: false, due: "TODAY" , late: true },
      { id: "t2", label: "לשלוח תשובה לפרופ' וישנה לגבי הרישום", done: false, due: "TODAY" },
      { id: "t3", label: "Review HTB machine notes", done: true },
      { id: "t4", label: "Prep tutoring session · eigenvalues", done: false, due: "17:00" } ] } },
  ] }),
  health: () => ({ mode: "health", accent: "cyan", panels: [
    { id: "sleep", type: "gauge", title: "Sleep score", span: 1, data: { value: 82, max: 100, label: "7h 41m", unit: "score", thresholds: [{ upto: 50, level: "alert" }, { upto: 70, level: "warn" }, { upto: 100, level: "ok" }] } },
    { id: "bb", type: "gauge", title: "Body battery", span: 1, data: { value: 38, label: "low · rest advised", unit: "%", thresholds: [{ upto: 30, level: "alert" }, { upto: 50, level: "warn" }, { upto: 100, level: "ok" }] } },
    { id: "rhr", type: "metric", title: "Resting HR", span: 1, data: { value: 54, unit: "bpm", label: "7-day avg 56", delta: "2 below baseline", trend: "down" } },
    { id: "trend", type: "chart", title: "HRV · 7 days", span: 2, data: { x_labels: ["M", "T", "W", "T", "F", "S", "S"], series: [{ name: "HRV ms", points: [62, 58, 66, 71, 64, 69, 74] }, { name: "Stress", points: [38, 44, 31, 29, 40, 33, 27] }], target: 60 } },
    { id: "steps", type: "gauge", title: "Steps", span: 1, data: { value: 6400, min: 0, max: 10000, unit: "steps", target: 8000 } },
  ] }),
  study: () => ({ mode: "study", accent: "cyan", panels: [
    { id: "g", type: "table", title: "Grades · 0–100", span: 2, data: { columns: [{ key: "c", label: "Course" }, { key: "w", label: "Weight", align: "right" }, { key: "g", label: "Grade", align: "right" }], rows: [{ c: "Intro to CS", w: "6", g: 94 }, { c: "Linear Algebra 1", w: "5", g: 88 }, { c: "Calculus 1", w: "5", g: 91 }, { c: "Discrete Math", w: "4", g: 86 }] } },
    { id: "avg", type: "gauge", title: "Weighted average", span: 1, data: { value: 90, unit: "of 100" } },
    { id: "work", type: "checklist", title: "Assignments", span: 2, data: { items: [{ id: "a", label: "Calculus HW 6", done: false, due: "MON" }, { id: "b", label: "Intro to CS · assignment 4", done: true }] } },
    { id: "ex", type: "list", title: "Exams", span: 1, data: { items: [{ label: "Discrete Math · moed A", value: "12 Jan" }, { label: "Calculus · moed A", value: "19 Jan" }] } },
  ] }),
  control: () => ({ mode: "control", accent: "cyan", panels: [
    { id: "gs", type: "gesture", title: "Gauntlet", span: 1, data: { armed: true, mappings: [{ gesture: "FIST", label: "Lock PC" }, { gesture: "PEACE", label: "Play / pause" }, { gesture: "PINCH", label: "Mute" }, { gesture: "SWIPE_L", label: "Prev track" }] } },
    { id: "cap", type: "list", title: "Armed capabilities", span: 1, data: { items: [{ label: "Media keys", tag: "safe" }, { label: "Open allowlisted apps", tag: "safe" }, { label: "Type into other apps", tag: "confirm", state: "warn" }, { label: "Phone call", tag: "confirm", state: "warn" }] } },
    { id: "log", type: "code", title: "Audit tail", span: 1, data: { code: "11:18:02 media_play_pause   SAFE  ok\n11:19:40 open_app notion    SAFE  ok\n11:20:11 type_text          CONFIRM denied", language: "log" } },
  ] }),
  briefing: () => ({ mode: "briefing", accent: "cyan", panels: [
    { id: "s", type: "text", title: "Morning briefing", span: 2, data: { markdown: "## Good morning, Zohar\nThree lectures today and a clear afternoon. **Sleep was solid (82)**, but body battery is low, so keep the run easy.\n\n- Calculus HW 6 due Monday\n- Tutoring with Noam at 17:30\n- Gamma prep set due Friday" } },
    { id: "n", type: "metric", title: "First event", span: 1, data: { value: "08:00", label: "Intro to CS", sub: "Wake-up alarm set 06:50" } },
  ] }),
  focus: () => ({ mode: "focus", accent: "amber", panels: [
    { id: "t", type: "metric", title: "Focus block", span: 1, data: { value: "42:10", label: "Deep work · remaining", state: "warn" } },
    { id: "gg", type: "gauge", title: "Block progress", span: 1, data: { value: 65, unit: "%" } },
    { id: "tg", type: "checklist", title: "Targets", span: 2, data: { items: [{ id: "x", label: "Panel renderer polish", done: true }, { id: "y", label: "Setup wizard", done: false }] } },
  ] }),
};

// Mock morning brief (docs/BRIEF.md §2), built from docs/brief-design/pc.dc.html content.
const BRIEF = {
 "v": 1,
 "issue": 112,
 "generated_at": "2026-12-04T06:12:00+02:00",
 "school_synced_at": "2026-12-04T02:14:00+02:00",
 "name": "זהר",
 "read_minutes": 4,
 "opening": "לילה סביר: 6 שעות ו-52 דקות, והגוף התאושש ל-74. בחוץ 13° ובהיר, ועד הצהריים יעלה ל-21°, כך שהריצה של 09:30 מסתדרת. יום שקט יחסית, חוץ מדבר אחד שלא כדאי לדחות.",
 "lead": {
  "title": "תרגיל 4 במבוא למדמ\"ח",
  "due_iso": "2026-12-06T23:59:00+02:00",
  "due_label": "DUE SUN 23:59",
  "progress": {
   "done": 4,
   "total": 6
  },
  "context": "אם תשב עליו מיד אחרי התרגול של 12:00, הוא סגור עד הערב ושבת נשארת פנויה.",
  "why": "שבוע הבא עמוס, עם מבחן במתמטיקה ביום חמישי.",
  "action": {
   "label": "לפתוח בלמדה",
   "url": "https://lemida.biu.ac.il/"
  },
  "source": "lemida"
 },
 "replies": [
  {
   "id": "gmail:abc",
   "from": "דפנה גד",
   "summary": "שאלה על הרישום לסמסטר ב. כתבה",
   "when_label": "אתמול ב-16:40.",
   "source": "gmail",
   "action": {
    "label": "לענות במייל",
    "url": "https://mail.google.com/"
   }
  },
  {
   "id": "lemida:q1",
   "from": "המתרגל במבוא",
   "summary": "שאל בלמדה אם ההערה על תרגיל 3 ברורה.",
   "when_label": "",
   "source": "lemida",
   "action": {
    "label": "לענות בלמדה",
    "url": "https://lemida.biu.ac.il/"
   }
  }
 ],
 "today": [
  {
   "start": "09:30",
   "end": "10:15",
   "title": "ריצה, 5 ק\"מ",
   "detail": "13°, בהיר"
  },
  {
   "start": "12:00",
   "end": "14:00",
   "title": "תרגול",
   "detail": ""
  },
  {
   "start": "20:00",
   "end": "22:00",
   "title": "ארוחה",
   "detail": ""
  }
 ],
 "dial": {
  "sleep": {
   "start": "00:20",
   "end": "07:12"
  },
  "daylight": {
   "sunrise": "06:24",
   "sunset": "16:37"
  }
 },
 "school": [
  {
   "id": "inbar:linalg-1",
   "kind": "grade",
   "title": "ציון חדש באלגברה לינארית",
   "detail": "ענבר, פורסם הלילה",
   "source": "inbar",
   "grade": 92,
   "due_iso": null
  },
  {
   "id": "realit:phys",
   "kind": "change",
   "title": "המבחן בפיזיקה עבר לחדר 214",
   "detail": "גימנסיה, יום שלישי, אותה שעה",
   "source": "realit",
   "due_iso": null
  },
  {
   "id": "inbar:math-test",
   "kind": "test",
   "title": "מבחן במתמטיקה, 10.12",
   "detail": "",
   "source": "inbar",
   "due_iso": "2026-12-10T09:00:00+02:00"
  }
 ],
 "checklist": [
  {
   "id": "notion:mock-0",
   "kind": "habit",
   "label": "ריצה",
   "done": true
  },
  {
   "id": "notion:mock-1",
   "kind": "habit",
   "label": "חצי שעה ב-HTB",
   "done": false
  },
  {
   "id": "notion:mock-2",
   "kind": "habit",
   "label": "מתיחות",
   "done": false
  },
  {
   "id": "notion:mock-3",
   "kind": "task",
   "label": "לשלוח לדפנה את בחירת הקורסים",
   "done": false
  },
  {
   "id": "notion:mock-4",
   "kind": "task",
   "label": "לסגור את באג הסנכרון של Garmin",
   "done": false
  },
  {
   "id": "notion:mock-5",
   "kind": "task",
   "label": "להכין חומר לתלמיד של יום ראשון",
   "done": false
  }
 ],
 "body": {
  "sleep_minutes": 412,
  "sleep_score": 78,
  "sleep_target_minutes": 480,
  "body_battery": 74,
  "weather": {
   "now_c": 13,
   "max_c": 21,
   "summary": "בהיר"
  },
  "screen_limit_minutes": 240,
  "screen_minutes_yesterday": 194
 },
 "world": [
  {
   "id": "cyber-2026-12-04",
   "field": "cyber",
   "tag": "CYBER",
   "title": "פרצה בנתב ביתי נפוץ, ויש כבר עדכון קושחה",
   "why": "זה הדגם שיש בבית. העדכון לוקח חמש דקות.",
   "briefing": {
    "title": "השבוע בסייבר",
    "summary": "השבוע עבר בסימן מכשירים ביתיים. שלוש חולשות חמורות נחשפו בנתבים ובמצלמות של יצרנים שונים, ובכולן תוקף יכול להשתלט על המכשיר מרחוק בלי סיסמה. לרוב כבר יש עדכון, אבל דגמים ישנים לא יקבלו אותו.",
    "points": [
     "מה לעשות: לעדכן קושחה ולכבות ניהול מרחוק אם אין בו צורך.",
     "המגמה: יותר תקיפות על מכשירים חכמים, כי הם מתעדכנים לאט ממחשבים.",
     "קשור אליך: זה בדיוק סוג החולשות שחוזר במכונות של HTB."
    ],
    "basis": "סיכום של 7 כתבות מהיממה האחרונה"
   },
   "article": {
    "title": "למה הנתב שלך הוא היעד הכי נוח בבית",
    "dek": "השבוע נחשפו שלוש חולשות שמאפשרות להשתלט על נתבים ומצלמות מרחוק. מה עומד מאחוריהן, למה זה ממשיך לקרות, ומה עושים עם זה.",
    "minutes": 4,
    "by": "נכתב על ידי JARVIS מתוך 7 מקורות",
    "tldr": [
     "חולשות במכשירים ביתיים הן היום אחת הדרכים הנפוצות ביותר להיכנס לרשת ביתית.",
     "רובן מגיעות משירותי ניהול שנשארו פתוחים לאינטרנט ומקושחה שלא מתעדכנת.",
     "עדכון קושחה וכיבוי ניהול מרחוק סוגרים את רוב הסיכון בחמש דקות."
    ],
    "blocks": [
     [
      "p",
      "בכל שבוע מתפרסמות עשרות חולשות חדשות, ורובן לא מגיעות לכותרות. השבוע שלוש מהן כן, וכולן חולקות את אותו מכנה משותף: הן לא דורשות סיסמה, לא דורשות שמישהו ילחץ על משהו, והן נמצאות במכשירים שרוב האנשים שוכחים שקיימים. נתב, מצלמת אבטחה, כונן רשת ביתי."
     ],
     [
      "h",
      "איך תקיפה כזאת עובדת"
     ],
     [
      "p",
      "הדפוס חוזר כמעט בכל המקרים. היצרן משאיר שירות ניהול שמאזין גם מבחוץ, למשל ממשק web או פרוטוקול לעדכון מרחוק. בתוך השירות יש באג שמאפשר להריץ פקודה, בדרך כלל כי קלט מהמשתמש מועבר ישירות למעטפת של מערכת ההפעלה. מכאן הדרך קצרה."
     ],
     [
      "steps",
      "שרשרת התקיפה הטיפוסית",
      [
       "סריקה: בוטים סורקים את כל האינטרנט ומחפשים מכשירים שהפורט שלהם פתוח.",
       "זיהוי: לפי התשובה של המכשיר הם יודעים איזה דגם וגרסה רצים עליו.",
       "ניצול: בקשה אחת, מעוצבת בקפידה, מריצה פקודה על המכשיר.",
       "השתלטות: המכשיר מצטרף לבוטנט, או משמש נקודת כניסה לשאר הרשת."
      ]
     ],
     [
      "p",
      "החלק המדאיג הוא המהירות. מהרגע שחולשה מתפרסמת, סריקות אוטומטיות מתחילות בתוך שעות. מכשיר שלא עודכן באותו שבוע נמצא בסיכון ממשי, גם אם אף אחד לא מתעניין בו באופן אישי. התוקף לא מחפש אותך, הוא מחפש כל מי שלא עדכן."
     ],
     [
      "h",
      "למה זה ממשיך לקרות"
     ],
     [
      "p",
      "לנתבים ולמצלמות אין מנגנון עדכון שמרגיש כמו בטלפון. אין התראה, אין כפתור אדום, ורוב האנשים לא נכנסים לממשק הניהול מהיום שבו חיברו את המכשיר. בנוסף, יצרנים מפסיקים לתמוך בדגמים אחרי שלוש או ארבע שנים, כך שגם מי שרוצה לעדכן לא תמיד יכול."
     ],
     [
      "q",
      "המכשיר הכי מסוכן ברשת הוא לא המחשב, אלא הקופסה ששכחת שקיימת."
     ],
     [
      "p",
      "זו גם הסיבה שתוקפים אוהבים את המכשירים האלה. מחשב מודרני מתעדכן לבד, מריץ הגנה ומתריע על פעילות חשודה. נתב בן ארבע שנים לא עושה אף אחד מהדברים האלה, והוא יושב בדיוק בנקודה שכל התעבורה של הבית עוברת דרכה."
     ],
     [
      "h",
      "מה עושים"
     ],
     [
      "p",
      "שלושה צעדים סוגרים את רוב הסיכון. קודם כל, להיכנס לממשק הניהול ולבדוק אם יש עדכון קושחה. אחר כך, לכבות ניהול מרחוק, כלומר גישה לממשק מבחוץ, אם אין בו צורך אמיתי. ולבסוף, להחליף את סיסמת ברירת המחדל אם היא עדיין שם. אם הדגם כבר לא נתמך, זה הזמן להחליף אותו."
     ]
    ],
    "you": "הנתב בבית הוא מהדגם שהוזכר, אז העדכון שווה את חמש הדקות היום. ומבחינת הלמידה, הזרקת פקודות בממשק web היא בדיוק החולשה שמופיעה במכונה החדשה של HTB. אם תקרא ניתוח טכני של אחת החולשות לפני שתפתור את המכונה, תראה את אותו דפוס מהצד של מי שמצא אותו.",
    "sources": [
     {
      "title": "מקור 1",
      "url": "https://example.com/cyber/1"
     },
     {
      "title": "מקור 2",
      "url": "https://example.com/cyber/2"
     },
     {
      "title": "מקור 3",
      "url": "https://example.com/cyber/3"
     }
    ]
   }
  },
  {
   "id": "ai-2026-12-04",
   "field": "ai",
   "tag": "AI",
   "title": "מודל קוד פתוח חדש רץ על 4GB VRAM",
   "why": "הוא נכנס לכרטיס של המחשב, ויכול להחליף את המודל המקומי של JARVIS.",
   "briefing": {
    "title": "השבוע בבינה מלאכותית",
    "summary": "מודלים קטנים ממשיכים לסגור פערים. השבוע יצאו שני מודלים פתוחים שרצים על כרטיס מסך ביתי ומתקרבים בביצועים למודלים גדולים מלפני שנה. במקביל, החברות הגדולות מתמקדות בסוכנים שמבצעים משימות ארוכות לבד.",
    "points": [
     "בשבילך: אפשר לנסות אותו ב-JARVIS בלי לשנות חומרה.",
     "כדאי לחכות: מבחני השוואה עצמאיים יתפרסמו בימים הקרובים.",
     "המגמה: פחות מרוץ על גודל, יותר על יעילות."
    ],
    "basis": "סיכום של 9 כתבות ו-2 מאמרים"
   },
   "article": {
    "title": "המודלים הקטנים סוגרים את הפער",
    "dek": "שני מודלים פתוחים חדשים רצים על כרטיס מסך ביתי ומתקרבים לביצועים של מודלים גדולים מלפני שנה. איך זה אפשרי, ומה זה אומר ל-JARVIS.",
    "minutes": 4,
    "by": "נכתב על ידי JARVIS מתוך 9 כתבות ו-2 מאמרים",
    "tldr": [
     "מודלים קטנים משתפרים מהר, בעיקר בזכות דאטה טוב יותר ולמידה ממודלים גדולים.",
     "דחיסה לארבעה ביט מאפשרת להריץ מודל של מיליארדי פרמטרים בזיכרון קטן.",
     "כדאי לחכות למבחנים עצמאיים לפני שמחליפים את המודל של JARVIS."
    ],
    "blocks": [
     [
      "p",
      "לפני שנתיים, מודל שרץ על מחשב ביתי היה צעצוע. הוא ידע לנהל שיחה קצרה, אבל נשבר כשביקשו ממנו לתכנן משהו או לכתוב קוד שעובד. השנה המצב שונה: מודלים בגודל של כמה מיליארדי פרמטרים פותרים משימות שפעם דרשו פי עשרה מזה."
     ],
     [
      "h",
      "שלוש סיבות לקפיצה"
     ],
     [
      "p",
      "הראשונה היא דאטה. מסתבר שאיכות הטקסט שמודל לומד ממנו חשובה יותר מהכמות, ומודלים קטנים שמאומנים על דאטה מסונן בקפידה מגיעים רחוק. השנייה היא זיקוק: מאמנים מודל קטן לחקות את התשובות של מודל גדול, וכך הוא לומד דרכי חשיבה שלא היה מגיע אליהן לבד. השלישית היא דחיסה."
     ],
     [
      "bars",
      "כמה זיכרון צריך מודל של 4 מיליארד פרמטרים",
      [
       [
        "דיוק מלא, 16 ביט",
        8,
        "~8GB",
        false
       ],
       [
        "דחיסה ל-8 ביט",
        4.3,
        "~4.3GB",
        false
       ],
       [
        "דחיסה ל-4 ביט",
        2.5,
        "~2.5GB",
        false
       ],
       [
        "פנוי בכרטיס שלך",
        3,
        "~3GB",
        true
       ]
      ],
      false
     ],
     [
      "p",
      "דחיסה, או quantization, היא הטריק שהופך את כל זה לרלוונטי למחשב ביתי. במקום לשמור כל משקל במודל ב-16 ביט, שומרים אותו ב-4 ביט. המודל מאבד מעט דיוק, לרוב פחות ממה שמרגישים בשימוש יומיומי, ובתמורה הוא תופס בערך רבע מהזיכרון."
     ],
     [
      "q",
      "השאלה כבר לא כמה גדול המודל, אלא כמה טוב הוא משתמש במה שיש לו."
     ],
     [
      "h",
      "איפה עוד יש פער"
     ],
     [
      "p",
      "המודלים הקטנים עדיין חלשים במשימות ארוכות שדורשות לזכור הרבה הקשר, ובשאלות שדורשות ידע עולם רחב. הם גם נוטים יותר להמציא פרטים כשהם לא בטוחים. לכן החלוקה שבחרת ל-JARVIS, מודל מקומי למשימות מהירות ופרטיות ומודל חזק בענן לחשיבה קשה, עדיין נכונה."
     ],
     [
      "h",
      "מה לבדוק לפני שמחליפים"
     ],
     [
      "p",
      "מבחני השוואה שהחברות מפרסמות בעצמן נוטים להחמיא. כדאי לחכות כמה ימים לבדיקות עצמאיות, ואז לבדוק את המודל על המשימות של JARVIS עצמו: סיכום מייל, חילוץ תאריכים מהודעה בלמדה, ותשובה קצרה בעברית. עברית היא בדרך כלל המקום שבו מודלים קטנים נופלים ראשונים."
     ]
    ],
    "you": "אחרי דחיסה לארבעה ביט המודל אמור להיכנס לזיכרון הפנוי בכרטיס שלך, אבל בלי הרבה מרווח. אם תרצה, אריץ לו מבחן קצר על עשר משימות אמיתיות של JARVIS ואשווה מול המודל שרץ עכשיו, כולל זמן תגובה ואיכות העברית.",
    "sources": [
     {
      "title": "מקור 1",
      "url": "https://example.com/ai/1"
     },
     {
      "title": "מקור 2",
      "url": "https://example.com/ai/2"
     },
     {
      "title": "מקור 3",
      "url": "https://example.com/ai/3"
     }
    ]
   }
  },
  {
   "id": "math-2026-12-04",
   "field": "math",
   "tag": "MATH",
   "title": "התקדמות בבעיה פתוחה בתורת המספרים",
   "why": null,
   "briefing": {
    "title": "השבוע במתמטיקה",
    "summary": "קבוצת חוקרים פרסמה הוכחה שמשפרת חסם ותיק בבעיה על פיזור מספרים ראשוניים. ההוכחה עדיין בבדיקה של הקהילה, אבל הרעיון המרכזי בה פשוט יחסית, ולכן הוא מעורר עניין.",
    "points": [
     "למה זה מעניין: הכלי שבו השתמשו מגיע מקומבינטוריקה ולא מאנליזה.",
     "מה הלאה: אם ההוכחה תעבור בדיקה, צפויים שיפורים נוספים בחודשים הקרובים."
    ],
    "basis": "סיכום של 3 כתבות ומאמר אחד"
   },
   "article": {
    "title": "הראשוניים, הרווחים ביניהם, וכלי שהגיע מבחוץ",
    "dek": "הוכחה חדשה משפרת חסם ותיק על הפיזור של מספרים ראשוניים. כדי להבין למה זה מרגש, צריך לחזור עשור אחורה.",
    "minutes": 5,
    "by": "נכתב על ידי JARVIS מתוך 3 כתבות ומאמר אחד",
    "tldr": [
     "השאלה כמה רחוקים יכולים להיות ראשוניים זה מזה היא מהעתיקות במתמטיקה.",
     "ב-2013 הוכח לראשונה שיש אינסוף זוגות ראשוניים במרחק חסום, ומאז החסם ירד דרמטית.",
     "ההוכחה החדשה עדיין בבדיקה, והכלי שבה מגיע מקומבינטוריקה."
    ],
    "blocks": [
     [
      "p",
      "השערת הראשוניים התאומים אומרת שיש אינסוף זוגות של ראשוניים שההפרש ביניהם הוא 2, כמו 11 ו-13 או 41 ו-43. היא פשוטה לניסוח, כל תלמיד בחטיבה יבין אותה, ובכל זאת אף אחד לא הצליח להוכיח אותה כבר יותר ממאה וחמישים שנה."
     ],
     [
      "h",
      "הפריצה של 2013"
     ],
     [
      "p",
      "ב-2013 פרסם יטאנג ג׳אנג, מתמטיקאי שעד אז כמעט לא היה מוכר, הוכחה שיש אינסוף זוגות ראשוניים שההפרש ביניהם קטן מ-70 מיליון. המספר נשמע עצום, אבל המעבר מאינסוף לחסם כלשהו היה מהפכה. בתוך חודשים החסם צנח: ג׳יימס מיינרד הציג שיטה פשוטה יותר והוריד אותו ל-600, ופרויקט שיתופי ברשת בשם Polymath הוריד אותו ל-246."
     ],
     [
      "bars",
      "החסם על הרווח בין ראשוניים, בסקאלה לוגריתמית",
      [
       [
        "2013, ג׳אנג",
        70000000,
        "70,000,000",
        false
       ],
       [
        "2013, מיינרד",
        600,
        "600",
        false
       ],
       [
        "2014, Polymath",
        246,
        "246",
        false
       ],
       [
        "היעד: השערת התאומים",
        2,
        "2",
        true
       ]
      ],
      true
     ],
     [
      "p",
      "מאז 2014 החסם תקוע על 246. ידוע שהשיטות הקיימות לא יכולות לרדת הרבה יותר, בגלל מכשול טכני שנקרא בעיית הזוגיות של הנפה. כדי להגיע ל-2 צריך רעיון חדש לגמרי, ולכן כל כלי חדש שנכנס לתחום מעורר עניין."
     ],
     [
      "q",
      "לפעמים ההתקדמות בבעיה לא מגיעה מהתחום שלה, אלא מתחום שאף אחד לא חשב לחבר אליה."
     ],
     [
      "h",
      "מה ההוכחה החדשה עושה"
     ],
     [
      "p",
      "ההוכחה שפורסמה השבוע לא מוכיחה את השערת התאומים, וגם לא מורידה את 246. היא משפרת חסם בשאלה קרובה, על האופן שבו ראשוניים מתפזרים בתוך קטעים קצרים של מספרים. מה שמעניין בה הוא הכלי: במקום להסתמך רק על אנליזה, היא משתמשת ברעיון מקומבינטוריקה, התחום שעוסק בספירה ובמבנים סופיים."
     ],
     [
      "p",
      "הקהילה עדיין בודקת אותה, ובמתמטיקה זה לוקח זמן. הוכחות גדולות עוברות חודשים של קריאה לפני שמישהו אומר בביטחון שהן נכונות. אם היא תעמוד בבדיקה, סביר שתוך שנה נראה שיפורים נוספים שבנויים על אותו רעיון."
     ]
    ],
    "you": "אם תרצה להבין את הכלים האלה מבפנים, הנפה של ארטוסתנס וההרחבות שלה הן נקודת כניסה טובה. אני יכול להכין לך סיכום של שני עמודים על השיטה של מיינרד, ברמה של סטודנט בשנה ראשונה.",
    "sources": [
     {
      "title": "מקור 1",
      "url": "https://example.com/math/1"
     },
     {
      "title": "מקור 2",
      "url": "https://example.com/math/2"
     },
     {
      "title": "מקור 3",
      "url": "https://example.com/math/3"
     }
    ]
   }
  },
  {
   "id": "chess-2026-12-04",
   "field": "chess",
   "tag": "CHESS",
   "title": "טורניר המועמדים: סיבוב 7 נגמר בשלוש תיקו",
   "why": null,
   "briefing": {
    "title": "השבוע בשחמט",
    "summary": "אחרי שבעה סיבובים, שלושה שחקנים צמודים בראש הטבלה עם הפרש של חצי נקודה. הסיבובים האחרונים היו זהירים, עם הרבה פתיחות מוכרות ומעט סיכונים.",
    "points": [
     "המשחק לצפות בו: הסיבוב הבא מפגיש בין שניים מהמובילים.",
     "מגמה בפתיחות: חזרה להגנות סולידיות על חשבון התקפות חדות."
    ],
    "basis": "סיכום של 4 כתבות"
   },
   "article": {
    "title": "שלושה בראש, ואף אחד לא מוכן לטעות",
    "dek": "אחרי שבעה סיבובים בטורניר המועמדים הצמרת צפופה והמשחקים זהירים. למה זה קורה דווקא עכשיו, ומה יכול לשבור את השוויון.",
    "minutes": 4,
    "by": "נכתב על ידי JARVIS מתוך 4 כתבות",
    "tldr": [
     "בטורניר המועמדים רק המנצח עולה לקרב על אליפות העולם, ולכן כל הפסד יקר במיוחד.",
     "באמצע הטורניר שחקני הצמרת נוטים להעדיף תיקו בטוח על פני סיכון.",
     "המפגשים בין המובילים, וגם המשחקים מול תחתית הטבלה, הם שיכריעו."
    ],
    "blocks": [
     [
      "p",
      "טורניר המועמדים הוא אולי הטורניר הלחוץ ביותר בשחמט. שמונה שחקנים משחקים זה נגד זה פעמיים, ורק מקום ראשון שווה משהו: הזכות לשחק על אליפות העולם. מקום שני, גם בהפרש של חצי נקודה, לא נותן כלום."
     ],
     [
      "h",
      "למה כל כך הרבה תיקו"
     ],
     [
      "p",
      "הפורמט הזה מייצר דינמיקה מוכרת. בתחילת הטורניר שחקנים מוכנים לקחת סיכונים כדי לברוח קדימה. באמצע, כשהצמרת צפופה, החשבון משתנה: הפסד אחד יכול להפיל שחקן מהמאבק, וניצחון לא בהכרח שם אותו בראש. התוצאה היא פתיחות סולידיות, החלפות מוקדמות, ומשחקים שנגמרים בתיקו אחרי שלושים מסעים."
     ],
     [
      "q",
      "בשחמט ברמה הזאת, תיקו הוא לא חוסר החלטה. לפעמים זו ההחלטה."
     ],
     [
      "h",
      "המגמה בפתיחות"
     ],
     [
      "p",
      "מה שבולט השבוע הוא החזרה להגנות מוצקות שהיו פופולריות לפני עשור, כמו ההגנה הברלינאית. הסיבה פשוטה: מנועי שחמט הראו שהן כמעט בלתי ניתנות לשבירה, ושחקן שמגיע מוכן יכול להשיג בהן עמדה שקטה בלי להתאמץ. מי שרוצה לנצח צריך להפתיע מוקדם, עם מהלך לא שגרתי שהיריב לא הכין."
     ],
     [
      "h",
      "מה צפוי"
     ],
     [
      "p",
      "הסיבוב הבא מפגיש שניים מהשלושה שבראש. במצב כזה שני דברים יכולים לקרות: או שהם יסכימו על תיקו מהיר ויחכו לסיבובים האחרונים, או שאחד מהם יחליט שזה הרגע לקחת סיכון. לא פעם ההכרעה מגיעה דווקא ממשחק נגד שחקן מתחתית הטבלה, שאין לו מה להפסיד ולכן הוא משחק חופשי ומסוכן."
     ]
    ],
    "you": "אם בא לך לראות משחק אחד מהטורניר, הסיבוב הבא הוא המועמד הטוב. ואם אתה רוצה לשפר את הפתיחות שלך, ההגנה הברלינאית היא דוגמה מצוינת לאיך עמדה שנראית משעממת מסתירה הרבה עומק.",
    "sources": [
     {
      "title": "מקור 1",
      "url": "https://example.com/chess/1"
     },
     {
      "title": "מקור 2",
      "url": "https://example.com/chess/2"
     },
     {
      "title": "מקור 3",
      "url": "https://example.com/chess/3"
     }
    ]
   }
  },
  {
   "id": "htb-2026-12-04",
   "field": "htb",
   "tag": "HACK THE BOX",
   "title": "מכונה חדשה ברמה בינונית עלתה הלילה",
   "why": null,
   "briefing": {
    "title": "השבוע ב-HTB ו-CTF",
    "summary": "המכונה החדשה מתמקדת בחולשות באפליקציות web ובהסלמת הרשאות בלינוקס. במקביל הסתיימה תחרות CTF בינלאומית, וצוות ישראלי סיים בעשירייה הראשונה.",
    "points": [
     "בשבילך: רמה בינונית, טובה לתרגול השבוע.",
     "קשור לסייבר: חלק מהחולשות דומות לאלה שבכתבה על הנתבים."
    ],
    "basis": "סיכום של 3 עדכונים"
   },
   "article": {
    "title": "מה המכונה החדשה מלמדת, ואיך לגשת אליה",
    "dek": "המכונה שעלתה הלילה משלבת חולשה באפליקציית web עם הסלמת הרשאות בלינוקס. זה בדיוק השילוב שחוזר במבחנים ובעבודה אמיתית.",
    "minutes": 4,
    "by": "נכתב על ידי JARVIS מתוך 3 עדכונים",
    "tldr": [
     "רוב המכונות ברמה בינונית בנויות משני שלבים: כניסה ראשונית ואז הסלמת הרשאות.",
     "הכניסה כאן עוברת דרך אפליקציית web, וההסלמה דרך הגדרה שגויה בלינוקס.",
     "שיטה חשובה יותר מכלים: לתעד, לבדוק הנחות, ולא לקפוץ לפתרונות."
    ],
    "blocks": [
     [
      "p",
      "מכונות ברמה בינונית ב-HTB הן המקום שבו רוב האנשים נתקעים בפעם הראשונה. הן לא דורשות טריקים אזוטריים, אבל הן כן דורשות סבלנות ושיטה. המכונה שעלתה הלילה היא דוגמה טובה לכך."
     ],
     [
      "h",
      "המבנה הקבוע"
     ],
     [
      "steps",
      "ארבעה שלבים שחוזרים כמעט בכל מכונה",
      [
       "סריקה: למפות אילו שירותים רצים ובאילו גרסאות.",
       "מיפוי האפליקציה: להבין מה היא עושה, איזה קלט היא מקבלת ולאן הוא מגיע.",
       "כניסה ראשונית: לנצל חולשה כדי לקבל גישה כמשתמש רגיל.",
       "הסלמה: למצוא הגדרה שגויה שמאפשרת להפוך ל-root."
      ]
     ],
     [
      "p",
      "השלב שאנשים מדלגים עליו הוא השני. קל לקפוץ ישר לכלי סריקה אוטומטיים, אבל ברוב המכונות החולשה נמצאת בלוגיקה של האפליקציה, ואף כלי לא ימצא אותה בשבילך. כדאי לעבור על האפליקציה כמו משתמש, לרשום כל מקום שמקבל קלט, ורק אז להתחיל לשחק."
     ],
     [
      "q",
      "רוב המכונות לא נפתרות בזכות כלי טוב יותר, אלא כי מישהו קרא בעיון את מה שכבר היה מולו."
     ],
     [
      "h",
      "הסלמת הרשאות בלינוקס"
     ],
     [
      "p",
      "אחרי הכניסה, החיפוש מתחיל מחדש. הדברים הראשונים לבדוק הם קבצים שרצים עם הרשאות מוגברות, משימות מתוזמנות שמשתמש רגיל יכול לשנות, והרשאות sudo חריגות. לפי התיאור של המכונה, ההסלמה כאן עוברת דרך אחד מהם ולא דרך חולשה בקרנל."
     ],
     [
      "h",
      "איך זה קשור למיונים"
     ],
     [
      "p",
      "השילוב של web ולינוקס הוא לב העבודה ההתקפית, והוא גם מה שמופיע בתרגילים מעשיים בתהליכי מיון לתפקידי סייבר. היכולת להסביר מה עשית ולמה חשובה לא פחות מהפתרון עצמו, אז כדאי לכתוב סיכום קצר אחרי כל מכונה."
     ]
    ],
    "you": "המכונה מתאימה למה שתרגלת בחודשים האחרונים. אם תפנה לה שעה וחצי ביום ראשון אחרי התרגיל, אכין לך תבנית קצרה לתיעוד שתוכל להשתמש בה בכל מכונה מעכשיו.",
    "sources": [
     {
      "title": "מקור 1",
      "url": "https://example.com/htb/1"
     },
     {
      "title": "מקור 2",
      "url": "https://example.com/htb/2"
     },
     {
      "title": "מקור 3",
      "url": "https://example.com/htb/3"
     }
    ]
   }
  }
 ],
 "hidden": [
  "mitgaysim"
 ],
 "next_issue_label": "05.12 · 06:30"
};

const server = http.createServer(async (req, res) => {
  const cors = { "Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "X-Jarvis-Token, Content-Type", "Access-Control-Allow-Methods": "GET,POST,OPTIONS" };
  if (req.method === "OPTIONS") { res.writeHead(204, cors); return res.end(); }
  const url = new URL(req.url, "http://x");
  let body = ""; for await (const c of req) body += c;
  const j = (code, o) => { res.writeHead(code, { "Content-Type": "application/json", ...cors }); res.end(JSON.stringify(o)); };
  if (url.pathname === "/__mock/emit" && req.method === "POST") { const m = JSON.parse(body || "{}"); bcast(m.type, m.data); return j(200, { ok: true, clients: clients.size }); }
  if (req.headers["x-jarvis-token"] !== TOKEN) return j(401, { error: "bad token" });
  const data = body ? JSON.parse(body) : {};
  if (url.pathname === "/health") return j(200, { ok: true, version: "0.1.0-mock" });
  if (url.pathname === "/settings") return j(200, settings);
  if (url.pathname === "/setup/status") return j(200, { secrets, connectors });
  if (url.pathname === "/setup/secret") { const s = secrets.find((x) => x.name === data.name); if (!s) return j(404, {}); s.set = true; return j(200, { ok: true }); }
  if (url.pathname.startsWith("/setup/login/")) { const c = connectors.find((x) => x.id === url.pathname.split("/").pop()); if (!c) return j(404, {}); c.ok = true; c.error = null; return j(200, { ok: true }); }
  if (url.pathname === "/link/pair") return j(200, { fingerprint: "a1b2c3d4", uri: "jarvis://pair?k=mockMockMockMockMockMockMockMockMockMockMock0&u=https%3A%2F%2Fexample.supabase.co&a=mockAnonKeyMockAnonKeyMockAnonKey" });
  if (url.pathname === "/brief/latest") return j(200, BRIEF);
  if (url.pathname === "/brief/rebuild") { setTimeout(() => bcast("brief.ready", { issue: BRIEF.issue }), 300); return j(200, { ok: true }); }
  if (url.pathname === "/chat") { talk(data.text || ""); return j(200, { ok: true }); }
  return j(404, { error: "not found" });
});

async function talk(text) {
  const t = text.toLowerCase();
  bcast("state", { value: "thinking" }); await sleep(1100);
  if (/confirm|delete|send/.test(t)) {
    bcast("confirm.request", { id: "c1", tool: "files_delete", summary: "Delete 3 files from Downloads/old-installers?", risk: "high", args_preview: { path: "C:\\Users\\Zohar\\Downloads\\old-installers", count: 3, recycle_bin: true } });
    return;
  }
  const mode = /plan|schedule|day/.test(t) ? "planner" : /health|sleep/.test(t) ? "health" : /grade|study/.test(t) ? "study" : null;
  const reply = mode ? "Laid out your " + mode + " view, sir. I have kept the afternoon clear for deep work." : "Good morning, Zohar. **Three lectures today**, tutoring at 17:30. I would suggest an easy run before the tirgul; body battery is a touch low.";
  bcast("state", { value: "speaking" });
  if (mode) bcast("ui.layout", L[mode]());
  for (const w of reply.split(/(?<= )/)) { bcast("assistant.delta", { text: w }); await sleep(45); }
  bcast("assistant.done", { text: reply }); bcast("state", { value: "idle" });
}

const wss = new WebSocketServer({ server, path: "/ws" });
wss.on("connection", (ws) => {
  let authed = false;
  ws.on("message", (raw) => {
    let m; try { m = JSON.parse(String(raw)); } catch { return; }
    if (!authed) { if (m.type === "auth" && m.token === TOKEN) { authed = true; clients.add(ws); send(ws, "state", { value: "idle" }); } else ws.close(); return; }
    if (m.type === "user.say") talk(m.data.text);
    if (m.type === "confirm.response") { bcast("toast", { level: m.data.approved ? "info" : "warn", text: m.data.approved ? "Approved: executing." : "Denied. Nothing was changed." }); bcast("state", { value: "idle" }); }
    if (m.type === "ui.event" && m.data.panel_id === "brief") console.log("brief ui.event", JSON.stringify(m.data));
    if (m.type === "ui.event" && m.data.action === "mode.request" && L[m.data.payload.mode]) bcast("ui.layout", L[m.data.payload.mode]());
    if (m.type === "ui.event" && m.data.action === "mode.request" && m.data.payload.mode === "chat") bcast("ui.layout", { mode: "chat", panels: [] });
  });
  ws.on("close", () => clients.delete(ws));
});
server.listen(PORT, "127.0.0.1", () => console.log(`mock core on 127.0.0.1:${PORT}  token=${TOKEN}`));
