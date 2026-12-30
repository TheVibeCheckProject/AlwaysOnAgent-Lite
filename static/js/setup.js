/**
 * First-run setup, one plain step at a time (2026-10-28, the owner: the people using this "more than likely won't know
 * anything", so it walks them through each step instead of a form).
 *
 * Each step is one entry in STEPS: a title, a few short lines, and at most one thing to do (type a name, open a page,
 * watch where to click, paste the key). The clips are static/img/walkthrough/<clip>.mp4 (scripts/walkthrough.py).
 * Uses app.js's WINDOW_MODE, callApp, checkStatus and showWelcome.
 */

// The stages down the side. "On your screen" is only there when the plane is (Windows, in the app)
const SETUP_SECTIONS = ["You", "Free AI", "On your screen", "All set"];
const setupSections = () => SETUP_SECTIONS.filter((s) => s !== "On your screen" || setup.planeHere);

// Paste, in the keys their computer uses
const SETUP_MAC = /Mac/.test(navigator.platform || navigator.userAgent);
const SETUP_PASTE_LINE = `Click the box, then press ${SETUP_MAC ? "[⌘] [V]" : "[Ctrl] [V]"}.`;

// Short on purpose: one line at most, the rest is pictures. In titles and lines, *word* glows gold, “Button” is drawn
// like the button to press, and [Ctrl] is drawn as a key.
const SETUP_STEPS = [
  {
    id: "welcome", section: "You",
    title: "Let's get you *set up*",
    lines: ["In a few minutes you'll be able to ask your computer for things in plain words."],
    facts: [
      { text: "About 3 minutes" },
      { text: "Free, no card" },
      { text: "Nothing technical" },
    ],
    next: "Let's start",
  },
  {
    id: "name", section: "You", hero: "hi",
    title: "What should I *call you*?",
    input: { field: "userName", placeholder: "Your first name", autocomplete: "given-name" },
  },
  {
    id: "assistant", section: "You", hero: "sparkle",
    title: "Name your *assistant*",
    lines: (a) => [`Nice to meet you, ${a.userName}! Keep Nova, or give it a name of your own.`],
    input: { field: "assistantName", placeholder: "Nova" },
  },
  // One step for what this is and how they'll get it. Windows: "Do it for me" has the plane open Google in their browser
  // and Lite click each button, and Lite picks the key up when it's copied (core/setup_guide.py). Anywhere else, or if
  // they'd rather, the pictures that follow (g-open on).
  // (2026-12-29: this was four paragraphs, and people who don't code stopped reading. Now it's what will happen, in
  // order, and a way on for someone with no Google account.)
  {
    id: "why-key", section: "Free AI",
    title: "Connect to Google's *free AI*",
    lines: (a) => [`It's what ${a.assistantName} thinks with. Here's what happens:`],
    plan: () => (setup.guideHere
      ? ["Google opens in your browser.", "You sign in, with your own account rather than a school or work one.",
        "I click the rest and bring you back here."]
      : ["Google opens in your browser.", "You sign in, with your own account rather than a school or work one.",
        "I show you each button to click, one picture at a time."]),
    aside: () => (setup.guideHere
      ? "I only look at your browser to find the buttons, and nothing leaves your computer. Move the mouse any time to take over."
      : ""),
    guide: "gemini", fallback: "g-open",
    // Windows: Lite clicks the key buttons ("Do it for me"), or the plane points and they click, or the pictures
    next: () => (setup.guideHere ? "Do it for me" : "Let's go"),
    alt: [
      { label: "No Google account?", go: "g-account" },
      { label: "I'd rather click myself", point: true, when: () => setup.guideHere },
      { label: "Show me pictures", go: "g-open", when: () => setup.guideHere },
    ],
  },
  {
    id: "g-account", section: "Free AI", hero: "sparkle",
    title: "Make a free *Google account*",
    lines: ["It's the same kind you'd use for Gmail or YouTube. Come back here once you've made it."],
    link: { label: "Make a Google account", url: "https://accounts.google.com/signup" },
    aside: "Google's free AI is for people 18 and over.",
    next: "I have one now", go: "why-key",
  },
  {
    id: "g-open", section: "Free AI",
    title: "Open *Google AI Studio*",
    lines: ["Sign in if Google asks, and agree to its terms if it shows them."],
    link: { label: "Open Google AI Studio", url: "https://aistudio.google.com/app/apikey" },
    clip: "gemini_1", site: "aistudio.google.com",
    next: "I'm signed in",
  },
  {
    id: "g-create", section: "Free AI",
    title: "Click “Create API key”",
    lines: ["It's at the top right of the page."],
    clip: "gemini_2", site: "aistudio.google.com",
    next: "I clicked it",
  },
  {
    id: "g-confirm", section: "Free AI",
    title: "Click “Create key”",
    lines: ["Google fills in the rest."],
    clip: "gemini_3", site: "aistudio.google.com",
    next: "I clicked it",
  },
  {
    id: "g-copy", section: "Free AI", copied: { provider: "gemini", field: "geminiKey", to: "g-paste" },
    title: "Click “Copy key”",
    lines: () => (setup.guideHere ? ["That's the last one. I'll notice when you've copied it."] : ["That's the last one."]),
    clip: "gemini_4", site: "aistudio.google.com",
    next: "I copied it",
  },
  {
    id: "g-paste", section: "Free AI",
    hero: () => (setup.got.gemini ? "key" : "arrow"),
    title: () => (setup.got.gemini ? "Got it *for you*" : "Paste it *here*"),
    lines: () => (setup.got.gemini
      ? [setup.autoClicked ? "I copied it for you." : "I picked it up when you clicked Copy."] : [SETUP_PASTE_LINE]),
    paste: { provider: "gemini", field: "geminiKey", name: "Google",
      ok: "It works! You're connected to Google's AI.",
      retry: () => (setup.got.gemini ? "Google didn't take that one. Go Back and I'll show you again."
        : "That didn't work. Go Back and click Copy key again, then paste it here."),
      // The key is fine but the account isn't: copying it again would never help, and Groq needs no Google account
      account: "Google doesn't give this account its AI for free. That's common with school and work accounts. " +
        "Go Back and sign in with your own, or use Groq, which is free too." },
    go: () => setupAfterAI(),
  },
  // Asking the plane for something, once, with Lite doing it in front of them: what the whole thing is for. Their
  // "yes" to Lite reading the screen is asked here, in setup's own words, instead of by the bar later.
  // Asked once, before the first help on their screen. "Hear it" first: nobody can say yes to a voice they haven't heard
  {
    id: "aloud", section: "On your screen", hero: "voice",
    title: "Shall I *read the steps aloud*?",
    lines: ["When I show you how to do something, I can say each step too."],
    aside: "It's free, and it works without the internet.",
    alt: [{ label: "Hear it", hear: true }],
    choices: [
      { label: "No, thanks", go: "meet", quiet: true, aloud: false },
      { label: "Yes, please", go: "meet", aloud: true },
    ],
  },
  {
    id: "meet", section: "On your screen", hero: "plane",
    title: "Help, *right on your screen*",
    lines: ["Ask from any app, and I show you what to click.",
      "Take a quick tour: your windows step aside, then come right back."],
    aside: "To help, I read what's on your screen, and may send a picture of it to Google. Only when you ask me something.",
    next: "Take the tour", action: "tour",
    alt: [{ label: "Not now", go: "done" }],
  },
  {
    id: "done", section: "All set",
    title: (a) => `You're all set, *${a.userName}*!`,
    lines: (a) => [setup.planeHere
      ? `Chat with ${a.assistantName} in the next window, or click the round button at the edge of your screen.`
      : `${a.assistantName} is ready to chat.`],
    // Neither is needed to start, and both are more work than all the rest (2026-12-29: they used to be big gold
    // buttons in everyone's way)
    extras: [
      { label: "Use it on my phone", go: "phone" },
      { label: "Add a backup AI", go: "backup", when: () => !setup.answers.groqKey },
    ],
    next: (a) => `Open ${a.assistantName}`,
    finish: true,
  },

  // ---- Only for those who ask: a second free AI (or the first, when Google won't do), and the phone ----
  {
    id: "backup", section: "All set", hero: "shield",
    title: "Add a *backup AI*",
    lines: ["Groq is another free AI. If Google is ever busy, it takes over."],
    choices: [
      { label: "Not now", go: "done", quiet: true },
      { label: "Set it up", go: "q-open" },
    ],
  },
  {
    id: "q-open", section: () => setupAISection(),
    title: "Open *Groq*",
    lines: ["Sign in any way you like."],
    link: { label: "Open Groq", url: "https://console.groq.com/keys" },
    clip: "groq_1", site: "console.groq.com",
    next: "I'm signed in",
  },
  {
    id: "q-create", section: () => setupAISection(),
    title: "Click “Create API Key”",
    lines: ["Near the top of the page."],
    clip: "groq_2", site: "console.groq.com",
    next: "I clicked it",
  },
  {
    id: "q-name", section: () => setupAISection(),
    title: "Name it, then “Submit”",
    lines: ["Any name works, like Lite."],
    clip: "groq_3", site: "console.groq.com",
    next: "I clicked Submit",
  },
  {
    id: "q-copy", section: () => setupAISection(), copied: { provider: "groq", field: "groqKey", to: "q-paste" },
    title: "Click “Copy”",
    lines: () => (setup.guideHere ? ["I'll notice when you've copied it."] : ["Groq shows it only once."]),
    clip: "groq_4", site: "console.groq.com",
    next: "I copied it",
  },
  {
    id: "q-paste", section: () => setupAISection(), hero: () => (setup.got.groq ? "key" : "clip"),
    title: () => (setup.got.groq ? "Got it *for you*" : "Paste it *here*"),
    lines: () => (setup.got.groq ? ["I picked it up when you clicked Copy."] : [SETUP_PASTE_LINE]),
    paste: { provider: "groq", field: "groqKey", name: "Groq",
      ok: () => (setup.keyOk.gemini ? "It works! Your backup is ready." : "It works! You're connected to Groq's AI."),
      retry: "That didn't work. Groq shows a key only once, so go Back two steps, make a new one and copy it." },
    // A backup can be left for later; the only AI can't
    skip: () => (setup.keyOk.gemini ? "done" : ""),
    go: () => (setup.keyOk.gemini ? "done" : setupAfterAI()),
  },
  // Your phone, anywhere: Tailscale (free) puts this computer and the phone on their own private network. Each
  // `watch` step checks Tailscale every couple of seconds, so Next turns on by itself once that part is done.
  {
    id: "phone", section: "All set", hero: "phone",
    title: (a) => `Use *${a.assistantName}* on your *phone*?`,
    lines: ["Anywhere, not just at home. It uses a free app called Tailscale, and takes about 5 minutes."],
    choices: [
      { label: "Not now", go: "done", quiet: true },
      { label: "Set it up", go: "ts-allow" },
    ],
  },
  // Turning phone access on is what makes Windows ask about the network, so they see the box here first
  {
    id: "ts-allow", section: "All set",
    title: "Windows will ask about *your network*",
    lines: ["Click “Allow”, so your phone can reach your assistant."],
    picture: { src: "/static/img/firewall_allow.png", alt: "The Windows Security box, with Allow circled" },
    next: "Turn on phone access", action: "phone-on",
  },
  {
    id: "ts-pc", section: "All set",
    title: "Get *Tailscale* on this computer",
    lines: ["Install it, then sign in. Your Google account works."],
    link: { label: "Download Tailscale", url: "https://tailscale.com/download" },
    watch: "pc", skip: "done",
    // Already done (Tailscale installed and signed in): say so, instead of asking them to install it
    ready: { title: "Tailscale is *ready*", lines: ["It's installed and signed in on this computer. Nothing to do here."],
      quiet: true },        // the title says it: no "This computer is on Tailscale!" under it as well
  },
  {
    id: "ts-phone", section: "All set",
    title: "Now get it on your *phone*",
    lines: ["Scan with your phone's camera. Sign in with the *same* account."],
    qr: "download", watch: "phone", skip: "done",
    ready: { title: "Your *phone* is on Tailscale too", lines: ["That was the hard part."] },
  },
  {
    id: "ts-scan", section: "All set",
    title: (a) => `Scan to open *${a.assistantName}*`,
    lines: ["Keep Tailscale on, and this works anywhere."],
    qr: "pair", go: "done",
  },
];

// Where the AI's steps lead: the plane, where there is one, or straight to the end
function setupAfterAI() {
  if (!setup.planeHere) return "done";
  return setup.voiceHere ? "aloud" : "meet";
}

// Groq as a backup is one of the extras at the end; as the only AI, it's the AI stage itself
function setupAISection() {
  return setup.keyOk.gemini ? "All set" : "Free AI";
}

// Hand-drawn neon doodles, one per step that has no clip: the splash's own paper plane, then wobbly strokes in the
// splash's three inks (cyan, gold, pink) that draw themselves in like its pen trail. 120x90 each.
const SETUP_DOODLES = {
  plane: '<path class="ink cyan dash" d="M6 80 C 22 76, 38 68, 52 56"/>' +
    '<g class="ink-fill" transform="translate(70 40) rotate(-24) scale(0.56)">' +
    '<path d="M 46.35 0 L -15.44 -43.50 C -28.54 -52.10, -45.64 -43.95, -47.94 -29.21 L -29.73 -2.87 L 17.72 0 Z" fill="#EAF4FD"/>' +
    '<path d="M 46.35 0 L -15.44 43.50 C -28.54 52.10, -45.64 43.95, -47.94 29.21 L -29.73 2.86 L 17.72 0 Z" fill="#FFFFFF"/>' +
    '<polygon points="17.72,0 -29.73,-2.2 -29.73,2.2" fill="#70B8F8" opacity="0.65"/>' +
    '<line x1="46.35" y1="0" x2="-29.73" y2="0" stroke="#00F0FF" stroke-width="2.6"/></g>',
  hi: '<text class="ink-text pink" x="20" y="64">hi!</text>' +
    '<path class="ink gold" d="M18 76 C 40 72, 66 73, 96 70"/>',
  sparkle: '<path class="ink pink" d="M56 10 C 59 33, 67 41, 92 44 C 67 48, 59 55, 56 80 C 53 55, 45 48, 20 44 C 45 41, 53 33, 56 10 Z"/>' +
    '<path class="ink gold" d="M98 12 C 99 19, 101 21, 108 22 C 101 24, 99 26, 98 33 C 97 26, 95 24, 88 22 C 95 21, 97 19, 98 12 Z"/>',
  key: '<path class="ink gold" d="M30 54 C 17 52, 13 37, 23 28 C 33 20, 48 25, 47 38 C 46 49, 39 55, 30 54 Z"/>' +
    '<path class="ink gold" d="M47 41 C 63 45, 81 50, 106 57"/>' +
    '<path class="ink gold" d="M87 52 C 86 56, 85 60, 84 65 M98 55 C 97 58, 96 62, 95 66"/>' +
    '<path class="ink cyan" d="M26 37 C 28 34, 34 35, 33 39 C 32 43, 26 43, 26 38"/>',
  shield: '<path class="ink cyan" d="M60 10 C 72 18, 86 21, 97 19 C 99 46, 89 70, 60 83 C 31 70, 21 46, 23 19 C 35 21, 48 18, 60 10 Z"/>' +
    '<path class="ink gold" d="M43 46 C 49 52, 53 58, 57 63 C 64 51, 73 41, 82 32"/>',
  // The magnifying lens the plane will show them, gold rim and a glint, like the real one (core/overlay.py)
  lens: '<path class="ink gold" d="M52 12 C 70 11, 82 25, 80 42 C 78 58, 64 68, 48 65 C 32 62, 23 48, 26 33 C 29 20, 39 13, 52 12 Z"/>' +
    '<path class="ink gold" d="M72 60 C 80 68, 88 75, 99 83"/>' +
    '<path class="ink cyan" d="M37 30 C 41 24, 47 21, 54 22"/>',
  clip: '<path class="ink cyan" d="M38 16 C 52 15, 70 15, 84 16 C 87 16, 89 18, 89 21 C 90 40, 90 62, 89 80 C 89 83, 87 85, 84 85 C 70 86, 52 86, 38 85 C 35 85, 33 83, 33 80 C 32 62, 32 40, 33 21 C 33 18, 35 16, 38 16 Z"/>' +
    '<path class="ink gold" d="M50 11 C 57 10, 65 10, 72 11 C 73 15, 73 19, 72 22 C 65 23, 57 23, 50 22 C 49 19, 49 15, 50 11 Z"/>' +
    '<path class="ink pink" d="M44 44 C 56 43, 66 43, 78 44 M44 58 C 54 57, 62 57, 70 58"/>',
  voice: '<path class="ink cyan" d="M24 36 C 24 34, 25 33, 27 33 L 40 33 L 57 18 C 59 16, 61 17, 61 20 L 61 70 C 61 73, 59 74, 57 72 L 40 57 L 27 57 C 25 57, 24 56, 24 54 Z"/>' +
    '<path class="ink gold" d="M72 34 C 78 40, 78 50, 72 56"/>' +
    '<path class="ink pink" d="M82 24 C 95 35, 95 55, 82 66"/>',
  arrow: '<path class="ink gold" d="M14 18 C 44 6, 88 16, 86 48 C 85 60, 79 70, 72 77"/>' +
    '<path class="ink gold" d="M60 68 C 64 71, 68 74, 72 78 C 75 72, 78 67, 82 62"/>',
  phone: '<path class="ink cyan" d="M40 10 C 52 8, 64 8, 74 10 C 78 11, 80 14, 80 18 C 81 38, 81 58, 80 74 C 80 78, 77 81, 73 81 ' +
    'C 62 82, 51 82, 41 81 C 37 81, 35 78, 35 74 C 34 56, 34 36, 35 16 C 35 12, 37 10, 40 10 Z"/>' +
    '<path class="ink pink" d="M52 73 C 55 72.5, 59 72.5, 63 73"/>' +
    '<path class="ink gold" d="M90 30 C 96 36, 96 48, 90 54"/>' +
    '<path class="ink gold" d="M100 21 C 110 32, 110 52, 100 63"/>',
};

function setupDoodle(name) {
  return `<svg width="120" height="90" viewBox="0 0 120 90" fill="none" aria-hidden="true">${SETUP_DOODLES[name] || ""}</svg>`;
}

const setup = {
  answers: { userName: "", assistantName: "Nova", geminiKey: "", groqKey: "" },
  history: [],          // the steps behind the current one, for Back
  current: 0,
  keyOk: {},            // provider -> the key that passed the test
  testTimer: null,
  got: {},              // provider -> Lite picked its key up for them, so there was nothing to paste
  planeHere: false,       // the plane and its bar are running on this computer: "On your screen" can show them
  voiceHere: false,     // there's a voice on this computer to read with (core/voice.py)
  autoClicked: false,   // ...and Lite clicked the buttons too ("Do it for me")
  guideHere: null,      // can the plane show them on this computer (Windows)? null until Lite has said
  guideOn: false,       // the guide is running now
  guideTimer: null,
  watchTimer: null,     // a Tailscale step's next check
  watchId: 0,           // which step's checks count: bumped on every step, so a late answer from the last one is dropped
};

function setupEl(tag, cls, text) {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  if (text !== undefined) el.textContent = text;
  return el;
}

function setupValue(v) {
  return typeof v === "function" ? v(setup.answers) : v;
}

// Text where a “quoted” button name is drawn like the button they're looking for: Click [Create API key]
function setupText(tag, cls, text) {
  const el = setupEl(tag, cls);
  String(text).split(/(“[^”]+”|\*[^*]+\*|\[[^\]]+\])/).forEach((part) => {
    if (part.startsWith("“") && part.endsWith("”")) el.appendChild(setupEl("span", "setup-ui", part.slice(1, -1)));
    else if (part.startsWith("*") && part.endsWith("*") && part.length > 2) el.appendChild(setupEl("span", "setup-glow", part.slice(1, -1)));
    else if (part.startsWith("[") && part.endsWith("]")) el.appendChild(setupEl("kbd", "setup-kbd", part.slice(1, -1)));
    else if (part) el.appendChild(document.createTextNode(part));
  });
  return el;
}

const SETUP_PLANE_ICON = '<svg width="17" height="17" viewBox="0 0 24 24" aria-hidden="true"><path d="M2.5 11.2 21 3.5l-6.6 17.3-3.1-6.9-8.8-2.7Z" fill="#eaf4fd"/><path d="m11.3 13.9 9.7-10.4" stroke="#00f0ff" stroke-width="1.6" stroke-linecap="round"/></svg>';
const SETUP_LANDED_MARK = '<svg width="76" height="62" viewBox="0 0 76 62" aria-hidden="true"><defs><linearGradient id="setupGold" x1="0" y1="1" x2="1" y2="0"><stop offset="0" stop-color="#ffe875"/><stop offset=".5" stop-color="#ffc21a"/><stop offset="1" stop-color="#ff8a00"/></linearGradient></defs><path d="M6 33 C14 40 20 47 26 55 C38 38 54 20 70 6" fill="none" stroke="url(#setupGold)" stroke-width="9" stroke-linecap="round" stroke-linejoin="round"/></svg>';
const SETUP_CHECK_ICON = '<svg width="15" height="15" viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12.5 4.5 4.5L19 7.5" fill="none" stroke="#1d1404" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/></svg>';

// Shows the walkthrough from the first step (what the app calls instead of the old form)
function startSetup() {
  if (state.userName && state.userName !== "Friend") setup.answers.userName = state.userName;
  if (state.assistantName) setup.answers.assistantName = state.assistantName;
  setup.history = [];
  setupGuideCheck();
  setupShow(0);
  if (elements.onboardingModal) elements.onboardingModal.style.display = "flex";
  // The splash's plane flies in and stays for the whole setup
  requestAnimationFrame(() => setupPlaneArrive());
}

function setupGo(id) {
  const index = SETUP_STEPS.findIndex((s) => s.id === id);
  // Back at a step they came through (the end again after an extra, Google again after making an account): Back from
  // there leads where it did the first time, not round and round through what they've just finished
  const been = setup.history.indexOf(index);
  if (been >= 0) setup.history.length = been;
  else setup.history.push(setup.current);
  setupFlyTo(index, 1);
}

// Kept straight away: the rest of setup saves names and keys, and this is neither
function setupAloud(aloud) {
  fetch("/api/settings", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ point_me: { aloud } }),
  }).catch((err) => console.warn("Couldn't save that:", err));
}

async function setupNext() {
  const step = SETUP_STEPS[setup.current];
  if (step.finish) return setupFinish();
  if (step.guide && setup.guideHere) return setupGuideStart(step, true);
  if (step.action === "phone-on") {
    // Opens Lite to phones; Windows asks about the network now, right after the picture of that box
    const next = document.getElementById("setup-next");
    next.disabled = true;
    next.textContent = "Turning it on…";
    try {
      await fetch("/api/phone_access", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ enabled: true }),
      });
    } catch (e) {
      // Goes on anyway: Connect Phone can turn it on later
    }
  }
  if (step.action === "tour") {
    // Saved now, so the plane has a name to say and the AI to ask; the end saves them again
    const next = document.getElementById("setup-next");
    next.disabled = true;
    next.textContent = "Look at your screen…";
    try {
      await setupSave();
      await fetch("/api/setup/agree", { method: "POST" });
      const { started } = await (await fetch("/api/plane/tour", { method: "POST" })).json();
      for (let on = started; on;) {
        await new Promise((ok) => setTimeout(ok, 400));
        on = (await (await fetch("/api/plane/tour")).json()).running;
      }
    } catch (e) {
      // They can meet it later, from the chat
    }
    return setupGo("done");
  }
  setupGo(setupValue(step.go) || SETUP_STEPS[setup.current + 1].id);
}

function setupBack() {
  if (setup.history.length) setupFlyTo(setup.history.pop(), -1);
}

// ---------------- The plane: lands somewhere new on each step, and carries each step to the next ----------------
// Nothing repeats if it can help it (the owner: "I like uniqueness"): each step gets its own stunt, a new place to
// land, a new heading and a new way of idling; every flight is jittered, Back picks a stunt not seen lately, and the
// trail changes ink. A flight is: take off along the way the plane faces, the stunt itself, then land along the new
// heading. Calm, not frantic (2026-10-28: "a little too much movement"): the old step fades out at takeoff, the next
// one comes in half a second later while the plane is still flying, and Next mid-flight never waits for it.

const SETUP_PLANE_SVG = '<svg viewBox="-50 -50 100 100" width="56" height="56" aria-hidden="true">' +
  '<path d="M 46.35 0 L -15.44 -43.50 C -28.54 -52.10, -45.64 -43.95, -47.94 -29.21 L -29.73 -2.87 L 17.72 0 Z" fill="#EAF4FD"/>' +
  '<path d="M 46.35 0 L -15.44 43.50 C -28.54 52.10, -45.64 43.95, -47.94 29.21 L -29.73 2.86 L 17.72 0 Z" fill="#FFFFFF"/>' +
  '<polygon points="17.72,0 -29.73,-2.2 -29.73,2.2" fill="#70B8F8" opacity="0.65"/>' +
  '<line x1="46.35" y1="0" x2="-29.73" y2="0" stroke="#00F0FF" stroke-width="2.6"/></svg>';

const SETUP_INKS = {
  cyan: [127, 248, 255, "#00f0ff"],
  pink: [255, 160, 236, "#ff4fd8"],
  gold: [255, 222, 110, "#ffb300"],
};

const plane = {
  el: null, canvas: null, ctx: null, main: null,
  x: 0, y: 0, angle: -14, roll: 1,
  perch: null,            // where it rests now: {x, y, angle, idle, key, phase}
  flight: null,           // {legs, i, start, swapAt, onSwap, ink, life, to}
  trail: [],              // [{x, y, t, ink, life}] or {gap: true}: drawn as the fading dashed line
  recent: [],             // the last few stunts, so Back doesn't repeat them
  ticking: false,
};

function setupPlaneReady() {
  if (plane.el) return true;
  const main = document.querySelector(".setup-main");
  if (!main || matchMedia("(prefers-reduced-motion: reduce)").matches || main.clientWidth < 500) return false;
  plane.main = main;
  plane.canvas = setupEl("canvas", "setup-trail");
  plane.el = setupEl("div", "setup-plane");
  plane.el.innerHTML = SETUP_PLANE_SVG;
  main.appendChild(plane.canvas);
  main.appendChild(plane.el);
  plane.ctx = plane.canvas.getContext("2d");
  return true;
}

const pick = (list) => list[Math.floor(Math.random() * list.length)];
const unit = (deg) => ({ x: Math.cos((deg * Math.PI) / 180), y: Math.sin((deg * Math.PI) / 180) });
const along = (p, deg, d) => ({ x: p.x + unit(deg).x * d, y: p.y + unit(deg).y * d });

// Where the plane can rest: a spot clear of everything the step shows. It's measured after the step is drawn, so the
// plane never lands on the clip (the white Google screenshot hides a white plane), the title, a box, or a button.
const SETUP_KEEP_CLEAR = ".setup-browser, .setup-title, .setup-line, .setup-input, .setup-link-button, .setup-facts, .setup-alts, .setup-plan, .setup-extras, " +
  ".setup-hero, .setup-key-status, .setup-landed, .setup-qr, .setup-picture, .setup-nav, .window-close";

function setupPerch() {
  const W = plane.main.clientWidth;
  const H = plane.main.clientHeight;
  const box = plane.main.getBoundingClientRect();
  // What's on the step, and how wide a berth each needs: the clip most (a white page hides a white plane)
  const things = [...plane.main.querySelectorAll(SETUP_KEEP_CLEAR)].map((el) => {
    const r = el.getBoundingClientRect();
    return { l: r.left - box.left, t: r.top - box.top, r: r.right - box.left, b: r.bottom - box.top,
      berth: el.classList.contains("setup-browser") ? 110 : 64 };
  }).filter((r) => r.r > r.l && r.b > r.t);
  // How much room a spot has: its distance to the nearest thing, less that thing's berth
  const room = (x, y) => Math.min(...things.map((r) =>
    Math.hypot(Math.max(r.l - x, 0, x - r.r), Math.max(r.t - y, 0, y - r.b)) - r.berth), 999);
  const spots = [];
  for (const fx of [0.1, 0.22, 0.34, 0.46, 0.58, 0.7, 0.8, 0.9]) {
    for (const fy of [0.09, 0.2, 0.32, 0.45, 0.58, 0.7, 0.82]) {
      const x = W * fx;
      const y = H * fy;
      if (x < 50 || x > W - 50 || y < 46 || y > H - 50) continue;
      const fresh = !plane.perch || Math.hypot(x - plane.perch.x, y - plane.perch.y) >= 120;   // somewhere new
      spots.push({ x, y, room: room(x, y), fresh });
    }
  }
  // Seen matters most: a clear spot somewhere new, else any clear spot, else the one with the most room
  const clear = spots.filter((s) => s.room >= 0);
  const clearNew = clear.filter((s) => s.fresh);
  const spot = clearNew.length ? pick(clearNew) : clear.length ? pick(clear)
    : spots.sort((a, b) => b.room - a.room)[0] || { x: W - 70, y: 70 };
  const facingRight = pick([-28, -14, 6, 18]);
  const facingLeft = pick([162, 174, 194, 208]);
  // Near the right edge it tends to face back in; anywhere else, either way
  const angle = spot.x > W - 200 ? pick([facingLeft, facingLeft, facingRight]) : pick([facingRight, facingLeft]);
  return { x: spot.x, y: spot.y, key: `${Math.round(spot.x)},${Math.round(spot.y)}`, angle,
    idle: pick(["hover", "drift", "sway"]), phase: Math.random() * 6 };
}

// Once the next step is drawn: pick its perch and re-aim the landing (the flight's last leg) at it
function setupAimLanding(f) {
  const to = setupPerch();
  const landing = f.legs[f.legs.length - 1];
  const B = landing.p[0];
  const d = Math.min(160, Math.hypot(to.x - B.x, to.y - B.y) * 0.45) + 30;
  landing.p[2] = along(to, to.angle, -d);
  landing.p[3] = to;
  f.to = to;
}

function setupBezier(p, t) {
  const [p0, c1, c2, p3] = p;
  const u = 1 - t;
  return {
    x: u * u * u * p0.x + 3 * u * u * t * c1.x + 3 * u * t * t * c2.x + t * t * t * p3.x,
    y: u * u * u * p0.y + 3 * u * u * t * c1.y + 3 * u * t * t * c2.y + t * t * t * p3.y,
  };
}

// One leg of a flight: a curve, how long it takes, how it speeds up or slows down, and any barrel rolls
function leg(p0, c1, c2, p3, ms, ease = "inout", roll = 0) {
  return { p: [p0, c1, c2, p3], ms, ease, roll };
}

// A circular arc as legs (at most a quarter turn each). Angles in degrees, screen space (0 = right, 90 = down)
function arcLegs(c, R, from, to, msPerQuarter) {
  const legs = [];
  const steps = Math.max(1, Math.ceil(Math.abs(to - from) / 90));
  const d = (to - from) / steps;
  for (let s = 0; s < steps; s++) {
    const a0 = ((from + d * s) * Math.PI) / 180;
    const a1 = ((from + d * (s + 1)) * Math.PI) / 180;
    const k = (4 / 3) * Math.tan((a1 - a0) / 4) * R;
    const p0 = { x: c.x + R * Math.cos(a0), y: c.y + R * Math.sin(a0) };
    const p3 = { x: c.x + R * Math.cos(a1), y: c.y + R * Math.sin(a1) };
    legs.push(leg(p0, { x: p0.x - k * Math.sin(a0), y: p0.y + k * Math.cos(a0) },
      { x: p3.x + k * Math.sin(a1), y: p3.y - k * Math.cos(a1) }, p3, msPerQuarter * (Math.abs(d) / 90), "linear"));
  }
  return legs;
}

// The stunts, in the pane's own coordinates (W x H, jitter j 0..1). Each returns {legs, swapAt, ink}; the flight adds
// a takeoff before and a landing after, so a stunt doesn't care where the plane rests. The next step comes in when
// leg `swapAt` of the stunt starts.
const SETUP_STUNTS = {
  loop(W, H, j) {
    const R = 75 + j * 30;
    const c = { x: W * (0.38 + j * 0.12), y: H * 0.4 };
    const b = { x: c.x, y: c.y + R };
    return { pace: 1.05,
      ink: "cyan", swapAt: 1,
      legs: [
        ...arcLegs(c, R, 90, 450, 170),
        leg(b, { x: b.x - 120, y: b.y }, { x: 20, y: b.y - 60 }, { x: -90, y: b.y - 120 }, 340, "in"),
        leg({ x: -90, y: H * 0.62 }, { x: W * 0.2, y: H * 0.7 }, { x: W * 0.4, y: H * 0.55 }, { x: W * 0.55, y: H * 0.45 }, 520, "out"),
      ],
    };
  },
  leaf(W, H, j) {
    const a = { x: W * 0.6, y: H * 0.42 };
    const s0 = { x: W * (0.45 + j * 0.15), y: -80 };
    const s1 = { x: W * 0.22, y: H * 0.16 };
    const s2 = { x: W * 0.55, y: H * 0.3 };
    return { pace: 1.4,
      ink: "pink", swapAt: 1,
      legs: [
        leg(a, { x: a.x - 20, y: a.y + 80 }, { x: W * 0.5, y: H * 0.8 }, { x: W * 0.42, y: H + 90 }, 480, "in"),
        leg(s0, { x: s0.x - 30, y: s0.y + 70 }, { x: s1.x + 60, y: s1.y - 30 }, s1, 520, "inout"),
        leg(s1, { x: s1.x - 40, y: s1.y + 40 }, { x: s2.x - 120, y: s2.y + 20 }, s2, 560, "inout"),
      ],
    };
  },
  glide(W, H, j) {
    // A long lazy S across the pane
    const a = { x: W * 0.15, y: H * (0.3 + j * 0.1) };
    const m = { x: W * 0.5, y: H * 0.45 };
    const b = { x: W * 0.82, y: H * (0.3 + j * 0.08) };
    return { pace: 1.45,
      ink: "cyan", swapAt: 0,
      legs: [
        leg(a, { x: a.x + 90, y: a.y - 70 }, { x: m.x - 110, y: m.y + 60 }, m, 700, "inout"),
        leg(m, { x: m.x + 110, y: m.y - 60 }, { x: b.x - 90, y: b.y + 60 }, b, 700, "inout"),
      ],
    };
  },
  float(W, H, j) {
    // Up on a breath of air, then a slow drift down
    const a = { x: W * (0.35 + j * 0.2), y: H * 0.5 };
    const top = { x: a.x + 80, y: H * 0.18 };
    const b = { x: top.x + 120, y: H * 0.36 };
    return { pace: 1.4,
      ink: "pink", swapAt: 0,
      legs: [
        leg(a, { x: a.x + 10, y: a.y - 90 }, { x: top.x - 60, y: top.y + 10 }, top, 700, "out"),
        leg(top, { x: top.x + 50, y: top.y - 10 }, { x: b.x - 40, y: b.y - 50 }, b, 760, "inout"),
      ],
    };
  },
  barrel(W, H, j) {
    const a = { x: W * 0.85, y: H * (0.25 + j * 0.1) };
    return { pace: 0.75,
      ink: "cyan", swapAt: 1,
      legs: [
        leg(a, { x: a.x - 80, y: a.y - 30 }, { x: W * 0.3, y: a.y - 20 }, { x: -90, y: a.y + 20 }, 700, "inout", 1),
        leg({ x: -90, y: H * (0.45 + j * 0.1) }, { x: W * 0.25, y: H * 0.4 }, { x: W * 0.45, y: H * 0.36 }, { x: W * 0.62, y: H * 0.36 }, 700, "out"),
      ],
    };
  },
  skim(W, H, j) {
    const a = { x: W * 0.3, y: H * 0.42 };
    const low = { x: 60, y: H - 120 - j * 30 };
    const up = { x: W - 90, y: H * 0.5 };
    return { pace: 0.7,
      ink: "gold", swapAt: 1,
      legs: [
        leg(a, { x: a.x - 40, y: a.y + 80 }, { x: W * 0.15, y: H * 0.6 }, low, 460, "in"),
        leg(low, { x: W * 0.4, y: low.y + 40 }, { x: W - 60, y: low.y - 10 }, up, 460, "linear"),
      ],
    };
  },
  boomerang(W, H, j) {
    const a = { x: W * 0.7, y: H * 0.3 };
    const far = { x: 70 + j * 30, y: H * 0.35 };
    const turn = { x: 260, y: H * 0.47 };
    return { pace: 0.75,
      ink: "cyan", swapAt: 1,
      legs: [
        leg(a, { x: a.x - 60, y: a.y - 60 }, { x: far.x + 10, y: -10 }, far, 480, "in"),
        leg(far, { x: far.x - 10, y: H * 0.56 }, { x: 180, y: H * 0.62 }, turn, 320, "linear"),
      ],
    };
  },
  check(W, H, j) {
    // The splash's checkmark, flown big across the pane in gold
    const a = { x: W * 0.62, y: H * 0.22 };
    const p = { x: W * 0.12, y: H * 0.42 };
    const b = { x: W * 0.32, y: H * 0.64 };
    const c = { x: W * 0.86, y: H * 0.16 };
    return { pace: 1.15,
      ink: "gold", swapAt: 1, life: 2200,
      legs: [
        leg(a, { x: a.x + 60, y: a.y - 30 }, { x: W + 40, y: -20 }, { x: W + 90, y: -60 }, 340, "in"),
        leg({ x: -90, y: p.y - 60 }, { x: 10, y: p.y - 40 }, { x: p.x - 20, y: p.y - 10 }, p, 300, "out"),
        leg(p, { x: p.x + 40, y: p.y + 50 }, { x: b.x - 50, y: b.y + 10 }, b, 380, "inout"),
        leg(b, { x: b.x + 120, y: b.y - 120 }, { x: c.x - 120, y: c.y + 80 }, c, 520, "inout"),
      ],
    };
  },
};

// Which stunt carries you to which step (both Google and Groq ways); Back and anything else pick one not seen lately
const SETUP_STUNT_FOR = {
  name: "glide", assistant: "leaf", "why-key": "float", "g-open": "loop", "g-create": "barrel",
  "g-confirm": "skim", "g-copy": "glide", "g-paste": "boomerang", backup: "leaf", done: "check",
  "g-account": "leaf", meet: "loop", try: "glide",
  "q-open": "float", "q-create": "loop", "q-name": "barrel", "q-copy": "skim", "q-paste": "glide",
  phone: "boomerang", "ts-allow": "float", "ts-pc": "loop", "ts-phone": "leaf", "ts-scan": "barrel",
};

function setupPickStunt(toId, dir) {
  let name = dir > 0 ? SETUP_STUNT_FOR[toId] : null;
  if (!name || plane.recent.includes(name)) {
    const fresh = Object.keys(SETUP_STUNTS).filter((n) => n !== "check" && !plane.recent.includes(n));
    name = pick(fresh.length ? fresh : ["loop"]);
  }
  plane.recent = [name, ...plane.recent].slice(0, 3);
  return name;
}

// Where a leg starts heading, and where it ends heading
function setupLegHeading(l, end) {
  const [p0, c1, c2, p3] = l.p;
  const v = end ? { x: p3.x - c2.x, y: p3.y - c2.y } : { x: c1.x - p0.x, y: c1.y - p0.y };
  const len = Math.hypot(v.x, v.y) || 1;
  return { x: v.x / len, y: v.y / len };
}

// Takeoff from where it rests (along its heading) into the stunt, and landing from the stunt onto the new perch
function setupWrap(stunt, from, to) {
  const first = stunt.legs[0];
  const last = stunt.legs[stunt.legs.length - 1];
  const A = first.p[0];
  const B = last.p[3];
  const tA = setupLegHeading(first, false);
  const tB = setupLegHeading(last, true);
  const dIn = Math.min(160, Math.hypot(A.x - from.x, A.y - from.y) * 0.45) + 30;
  const dOut = Math.min(160, Math.hypot(to.x - B.x, to.y - B.y) * 0.45) + 30;
  const takeoff = leg(from, along(from, from.angle, dIn), { x: A.x - tA.x * dIn, y: A.y - tA.y * dIn }, A, 480, "inout");
  const landing = leg(B, { x: B.x + tB.x * dOut, y: B.y + tB.y * dOut }, along(to, to.angle, -dOut), to, 760, "out");
  return { ...stunt, legs: [takeoff, ...stunt.legs, landing], swapAt: stunt.swapAt + 1 };
}

// Goes to step `index` with a stunt: the step fades out, and the next one comes in at the stunt's turning point
function setupFlyTo(index, dir) {
  const body = document.getElementById("setup-step");
  if (!setupPlaneReady() || !plane.perch) return setupShow(index);
  if (plane.flight) {
    // Still flying from the last step: no waiting on it. The step changes now; the plane glides to its new spot
    if (plane.flight.onSwap && !plane.flight.swapped) {
      plane.flight.swapped = true;
      plane.flight.onSwap();
    }
    setupShow(index);
    body.classList.remove("leaving");
    const to = setupPerch();
    const from = { x: plane.x, y: plane.y };
    setupFly({ ink: plane.flight.ink, swapAt: -1, legs: [leg(from, along(from, plane.angle, 120),
      along(to, to.angle, -140), to, 700, "out")] }, to, null);
    return;
  }
  body.classList.add("leaving");
  const W = plane.main.clientWidth;
  const H = plane.main.clientHeight;
  const from = { x: plane.x, y: plane.y, angle: plane.angle };
  const guess = { x: W * 0.5, y: H * 0.3, angle: -14 };   // re-aimed once the next step is drawn
  const stunt = setupWrap(SETUP_STUNTS[setupPickStunt(SETUP_STEPS[index].id, dir)](W, H, Math.random()), from, guess);
  setupFly(stunt, guess, () => {
    setupShow(index);
    body.classList.remove("leaving");
    setupAimLanding(plane.flight);
  });
}

// The plane's first flight: in from the left onto the first step's perch, as setup appears
function setupPlaneArrive() {
  if (!setupPlaneReady()) return;
  const to = setupPerch();
  const H = plane.main.clientHeight;
  const from = { x: -90, y: H * 0.55 };
  plane.x = from.x;
  plane.y = from.y;
  setupFly({ ink: "cyan", swapAt: -1,
    legs: [leg(from, { x: 160, y: H * 0.6 }, along(to, to.angle, -180), to, 1100, "out")] }, to, null);
}

function setupFly(stunt, to, onSwap) {
  const pace = (stunt.pace || SETUP_PACE) * (0.85 + Math.random() * 0.3);
  plane.flight = { ...stunt, pace, i: 0, start: performance.now(), t0: performance.now(), onSwap, swapped: false, to };
  plane.trail.push({ gap: true, t: performance.now() });
  if (!plane.ticking) {
    plane.ticking = true;
    requestAnimationFrame(setupPlaneTick);
  }
}

// The next step comes in this long after Next, while the plane is still flying
const SETUP_SWAP_MS = 520;

// How much slower than each leg's own time a stunt flies, unless it has its own pace (some zip, some drift); each
// flight is a little faster or slower again, so even a repeat never feels the same
const SETUP_PACE = 1.3;

const SETUP_EASE = {
  linear: (t) => t,
  in: (t) => t * t,
  out: (t) => 1 - Math.pow(1 - t, 3),
  inout: (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2),
};

// The shortest turn from one heading to another, in degrees
function setupTurn(from, to) {
  return ((((to - from + 540) % 360) + 360) % 360) - 180;
}

function setupPlaneTick(now) {
  const f = plane.flight;
  if (f) {
    if (!f.swapped && f.swapAt >= 0 && now - f.t0 >= SETUP_SWAP_MS) {
      f.swapped = true;
      if (f.onSwap) f.onSwap();
    }
    const l = f.legs[f.i];
    const t = Math.min(1, (now - f.start) / (l.ms * f.pace));
    const e = SETUP_EASE[l.ease](t);
    const pos = setupBezier(l.p, e);
    const ahead = setupBezier(l.p, Math.min(1, e + 0.02));
    if (Math.hypot(ahead.x - pos.x, ahead.y - pos.y) > 0.3) {
      plane.angle = (Math.atan2(ahead.y - pos.y, ahead.x - pos.x) * 180) / Math.PI;
    }
    plane.roll = l.roll ? Math.cos(t * Math.PI * 2 * l.roll) : 1;
    plane.x = pos.x;
    plane.y = pos.y;
    const offScreen = pos.x < -40 || pos.y < -40 || pos.x > plane.main.clientWidth + 40 || pos.y > plane.main.clientHeight + 40;
    plane.trail.push(offScreen ? { gap: true, t: now } : { x: pos.x, y: pos.y, t: now, ink: f.ink, life: f.life || 1100 });
    if (t >= 1) {
      f.i += 1;
      f.start = now;
      // A jump between legs (out one side, in the other) leaves no line across the screen
      const nxt = f.legs[f.i];
      if (nxt && Math.hypot(nxt.p[0].x - pos.x, nxt.p[0].y - pos.y) > 20) plane.trail.push({ gap: true, t: now });
      if (f.i >= f.legs.length) {
        if (!f.swapped && f.onSwap && f.swapAt >= 0) f.onSwap();
        plane.perch = f.to;
        plane.flight = null;
      }
    }
  } else if (plane.perch) {
    // At rest on its perch, idling its own way this time: a hover, a slow drift in a small circle, or a sway
    const p = plane.perch;
    const k = now / 1000 + p.phase;
    let tx = p.x;
    let ty = p.y;
    let ta = p.angle;
    if (p.idle === "hover") {
      ty += Math.sin(k * 1.1) * 2.5;
      ta += Math.sin(k * 0.9) * 2;
    } else if (p.idle === "drift") {
      tx += Math.cos(k * 0.55) * 7;
      ty += Math.sin(k * 0.55) * 3.5;
      ta += Math.cos(k * 0.55) * 3;
    } else {
      tx += Math.sin(k * 0.6) * 5;
      ta += Math.sin(k * 0.6) * 4;
    }
    plane.x += (tx - plane.x) * 0.06;
    plane.y += (ty - plane.y) * 0.06;
    plane.angle += setupTurn(plane.angle, ta) * 0.08;
    plane.roll += (1 - plane.roll) * 0.2;
  }
  setupPlaneDraw(now);
  requestAnimationFrame(setupPlaneTick);
}

function setupPlaneDraw(now) {
  const { el, canvas, ctx, main } = plane;
  if (!el.isConnected) return;
  const a = ((((plane.angle + 180) % 360) + 360) % 360) - 180;
  const flipped = Math.abs(a) > 90;              // heading left: keep the plane the right way up
  const roll = Math.abs(plane.roll) < 0.08 ? 0.08 * Math.sign(plane.roll || 1) : plane.roll;
  el.style.transform = `translate(${plane.x - 28}px, ${plane.y - 28}px) rotate(${a}deg) scaleY(${(flipped ? -1 : 1) * roll})`;

  // The dashed trail, fading out behind the plane in this flight's ink
  const dpr = window.devicePixelRatio || 1;
  const w = main.clientWidth;
  const h = main.clientHeight;
  if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
    canvas.style.width = `${w}px`;
    canvas.style.height = `${h}px`;
  }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  plane.trail = plane.trail.filter((p) => now - p.t < (p.life || 2200));
  if (plane.trail.length < 2) return;
  ctx.lineWidth = 2.4;
  ctx.lineCap = "round";
  ctx.setLineDash([3, 8]);
  let dash = 0;
  for (let i = 1; i < plane.trail.length; i++) {
    const p0 = plane.trail[i - 1];
    const p1 = plane.trail[i];
    if (p0.gap || p1.gap) continue;
    const [cr, cg, cb, glow] = SETUP_INKS[p1.ink] || SETUP_INKS.cyan;
    const age = (now - p1.t) / p1.life;
    ctx.shadowColor = glow;
    ctx.shadowBlur = 8;
    ctx.strokeStyle = `rgba(${cr}, ${cg}, ${cb}, ${((1 - age) * 0.9).toFixed(3)})`;
    ctx.lineDashOffset = -dash;                   // the dashes run on from one piece of the line to the next
    ctx.beginPath();
    ctx.moveTo(p0.x, p0.y);
    ctx.lineTo(p1.x, p1.y);
    ctx.stroke();
    dash += Math.hypot(p1.x - p0.x, p1.y - p0.y);
  }
}

function setupShow(index) {
  setup.current = index;
  const step = SETUP_STEPS[index];
  const body = document.getElementById("setup-step");
  const next = document.getElementById("setup-next");
  const back = document.getElementById("setup-back");
  if (!body || !next || !back) return;
  clearTimeout(setup.testTimer);
  clearTimeout(setup.watchTimer);
  clearTimeout(setup.guideTimer);
  setup.watchId++;
  if (setup.guideOn) setupGuideStop();
  if (step.id === "g-open") setup.got.gemini = false;      // the pictures' way starts over
  if (step.id === "q-open") setup.got.groq = false;

  // Where they are: the plane at the current stage, gold checks behind it
  const progress = document.getElementById("setup-progress");
  if (progress) {
    progress.replaceChildren();
    const sections = setupSections();
    const at = sections.indexOf(setupValue(step.section));
    sections.forEach((name, i) => {
      // On the last step the flight has landed: every stage is checked
      const where = step.finish || i < at ? "done" : i === at ? "now" : "later";
      const stop = setupEl("li", `setup-stop ${where}`);
      const marker = setupEl("span", "setup-marker");
      if (where === "done") marker.innerHTML = SETUP_CHECK_ICON;
      else if (where === "now") marker.innerHTML = SETUP_PLANE_ICON;
      else marker.textContent = String(i + 1);
      stop.appendChild(marker);
      stop.appendChild(setupEl("span", "setup-stop-label", name));
      progress.appendChild(stop);
    });
  }

  body.replaceChildren();
  body.classList.toggle("short", !step.clip);
  // Restart the entrance animation for each step
  body.style.animation = "none";
  void body.offsetWidth;
  body.style.animation = "";
  if (step.finish) {
    // The splash's gold checkmark, drawing itself in once more
    const mark = setupEl("div", "setup-landed");
    mark.innerHTML = SETUP_LANDED_MARK;
    body.appendChild(mark);
  }
  const heroName = setupValue(step.hero);
  if (heroName) {
    const hero = setupEl("div", "setup-hero");
    hero.innerHTML = setupDoodle(heroName);
    body.appendChild(hero);
  }
  const title = setupText("h2", "setup-title", setupValue(step.title));
  title.id = "setup-title";
  body.appendChild(title);
  for (const line of setupValue(step.lines) || []) body.appendChild(setupText("p", "setup-line", line));
  const plan = setupValue(step.plan);
  if (plan) {
    // What's about to happen, in order
    const list = setupEl("ol", "setup-plan");
    list.setAttribute("role", "list");
    for (const line of plan) list.appendChild(setupText("li", "", line));
    body.appendChild(list);
  }
  const aside = setupValue(step.aside);
  if (aside && !step.link) body.appendChild(setupText("p", "setup-line setup-aside", aside));
  if (step.facts) {
    // The few things worth knowing, as tiles to take in at a glance rather than sentences to read
    const facts = setupEl("div", "setup-facts");
    for (const f of step.facts) {
      const note = setupEl("div", "setup-fact");
      note.appendChild(setupEl("span", "setup-fact-text", f.text));
      note.insertAdjacentHTML("beforeend",
        '<svg class="setup-swash" viewBox="0 0 140 14" preserveAspectRatio="none" aria-hidden="true"><path d="M3 9 C 30 4, 70 4, 137 7"/></svg>');
      facts.appendChild(note);
    }
    body.appendChild(facts);
  }

  let ready = true;     // can they go on yet?

  if (step.input) {
    const input = setupEl("input", "setup-input");
    input.type = "text";
    input.placeholder = step.input.placeholder;
    input.setAttribute("aria-labelledby", "setup-title");
    input.autocomplete = step.input.autocomplete || "off";
    input.value = setup.answers[step.input.field] || "";
    input.maxLength = 40;
    input.addEventListener("input", () => {
      setup.answers[step.input.field] = input.value.trim();
      next.disabled = !input.value.trim();
    });
    input.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.isComposing && input.value.trim()) setupNext();
    });
    body.appendChild(input);
    ready = !!input.value.trim();
    setTimeout(() => input.focus(), 50);
  }

  if (step.link) {
    const link = setupEl("a", "setup-link-button", `${step.link.label} ↗`);
    link.href = step.link.url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    body.appendChild(link);
    if (aside) body.appendChild(setupText("p", "setup-line setup-aside", aside));
  }

  if (step.clip) {
    // In a small browser window with the site's address, so it reads as "this happens in your browser"
    const frame = setupEl("div", "setup-browser");
    const bar = setupEl("div", "setup-browser-bar");
    for (let i = 0; i < 3; i++) bar.appendChild(setupEl("i"));
    bar.appendChild(setupEl("div", "setup-browser-address", step.site || ""));
    frame.appendChild(bar);
    const video = setupEl("video", "setup-clip");
    // Its final shape from the start (the sign-in clips are a whole 1280x800 page, the rest the page cropped to
    // 1280x634), so the frame doesn't grow when the video loads: the plane picks its perch around the frame
    video.style.aspectRatio = /_1$/.test(step.clip) ? "1280 / 800" : "1280 / 634";
    video.src = `/static/img/walkthrough/${step.clip}.mp4`;
    video.poster = `/static/img/walkthrough/${step.clip}.png`;
    video.autoplay = true;
    video.loop = true;
    video.muted = true;
    video.playsInline = true;
    video.setAttribute("aria-label", String(setupValue(step.title)).replace(/[*“”\[\]]/g, ""));
    frame.appendChild(video);
    body.appendChild(frame);
  }

  if (step.paste) {
    ready = setupPasteBox(body, step.paste, next);
  }

  if (step.picture) {
    const pic = setupEl("img", "setup-picture");
    pic.src = step.picture.src;
    pic.alt = step.picture.alt;
    body.appendChild(pic);
  }
  if (step.extras) {
    const extras = step.extras.filter((x) => !x.when || x.when());
    if (extras.length) {
      const box = setupEl("div", "setup-extras");
      box.appendChild(setupEl("p", "setup-extras-title", extras.length > 1 ? "Two extras, whenever you like:" : "One extra, whenever you like:"));
      for (const x of extras) {
        const b = setupEl("button", "setup-chip", x.label);
        b.type = "button";
        b.addEventListener("click", () => setupGo(x.go));
        box.appendChild(b);
      }
      body.appendChild(box);
    }
  }
  if (step.copied && setup.guideHere) setupWatchCopied(step.copied);
  if (step.qr) setupQr(body, step.qr);
  if (step.watch) {
    ready = false;
    setupWatch(body, step, next);
  }

  // The buttons: Back (not on the first step), then Next or the step's own choices
  back.style.visibility = setup.history.length ? "visible" : "hidden";
  const choices = document.getElementById("setup-choices");
  choices.replaceChildren();
  if (step.choices) {
    next.style.display = "none";
    for (const c of step.choices) {
      const b = setupEl("button", c.quiet ? "setup-button quiet" : "setup-button", c.label);
      b.type = "button";
      b.addEventListener("click", () => {
        if (c.aloud !== undefined) setupAloud(c.aloud);
        setupGo(c.go);
      });
      choices.appendChild(b);
    }
  } else {
    next.style.display = "";
    next.textContent = setupValue(step.next) || "Next";
    next.disabled = !ready;
    // No box to type in: Next has the keyboard, so Enter goes on
    if (!step.input && !step.paste) setTimeout(() => next.focus(), 50);
  }
  // Other ways through this step (the plane points and they click, or the pictures): small links under the words,
  // so the step's own button stands alone at the bottom (three buttons there wrapped onto two lines)
  const alts = [].concat(step.alt || []).filter((a) => !a.when || a.when());
  if (alts.length) {
    const row = setupEl("div", "setup-alts");
    for (const a of alts) {
      const alt = setupEl("button", a.hear ? "setup-chip" : a.point ? "setup-alt-link setup-point" : "setup-alt-link", a.label);
      alt.type = "button";
      alt.addEventListener("click", () => {
        if (a.hear) return hearVoice({});
        return a.point ? setupGuideStart(step, false) : setupGo(a.go);
      });
      row.appendChild(alt);
    }
    body.appendChild(row);
  }
  // A way out of a step that waits on something they might not manage right now
  const skipTo = setupValue(step.skip);
  if (skipTo) {
    const skip = setupEl("button", "setup-button quiet setup-skip", "Skip for now");
    skip.type = "button";
    skip.addEventListener("click", () => setupGo(skipTo));
    choices.appendChild(skip);
  }
}

// ---------------- The plane's guide to the free Google key (core/setup_guide.py) ----------------

// Only where Lite can draw over the screen (Windows). Asked once, as setup opens, so the Google step is drawn the
// right way from the start; if the answer comes late, a Google step that's already up is drawn again.
async function setupGuideCheck() {
  let ok = false;
  try {
    const here = await (await fetch("/api/setup/guide")).json();
    ok = !!here.available;
    setup.planeHere = !!here.plane;
    setup.voiceHere = setup.planeHere && (await (await fetch("/api/voice")).json()).voices.length > 0;
  } catch (e) {
    ok = false;
  }
  const was = setup.guideHere;
  setup.guideHere = ok;
  // The first step only needs its stages redrawn; the Google step says something else altogether
  if ((was !== ok && SETUP_STEPS[setup.current].guide && !setup.guideOn) || setup.current === 0) setupShow(setup.current);
}

// "Do it for me" (auto) or "I'll click myself": Lite opens Google in their browser and the plane shows each button;
// with auto, Lite clicks it too. This step stays up, saying what's happening, until the key arrives; then it goes on
// to the paste step with the key already in.
async function setupGuideStart(step, auto) {
  const next = document.getElementById("setup-next");
  const body = document.getElementById("setup-step");
  setup.got.gemini = false;
  setup.autoClicked = false;
  next.disabled = true;
  next.textContent = auto ? "Working in your browser…" : "Waiting for you in your browser…";
  // Running now: "I'll click myself" would start it over in a second tab (they take over by moving the mouse)
  document.querySelectorAll("#setup-step .setup-point").forEach((el) => el.remove());
  let status = body.querySelector(".setup-key-status");
  if (!status) {
    status = setupEl("div", "setup-key-status watch busy");
    body.appendChild(status);
  }
  const say = (kind, text) => {
    status.className = `setup-key-status watch ${kind}`;
    status.replaceChildren(setupText("span", "", text));
  };
  say("busy", "Opening Google in your browser…");
  try {
    const r = await (await fetch("/api/setup/guide/start", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ provider: step.guide, auto: !!auto }),
    })).json();
    if (!r.started) throw new Error("not started");
  } catch (e) {
    return setupGo(step.fallback);
  }
  setup.guideOn = true;
  const id = setup.watchId;
  let said = "";
  const poll = async () => {
    if (id !== setup.watchId) return;
    try {
      const s = await (await fetch("/api/setup/guide/status")).json();
      if (id !== setup.watchId) return;
      if (s.key) {
        setup.guideOn = false;
        setup.got.gemini = true;
        setup.autoClicked = !!s.auto;
        setup.answers.geminiKey = s.key;
        say("ok", s.say || "Got it!");
        return setTimeout(() => { if (id === setup.watchId) setupGo("g-paste"); }, 900);
      }
      if (s.stage === "gave_up") {
        setup.guideOn = false;
        next.disabled = false;
        next.textContent = "Try again";
        return say("bad", s.say);
      }
      if (s.say && s.say !== said) {
        said = s.say;
        say("busy", s.say);
      }
    } catch (e) {
      // keeps trying: Lite's server is local, a missed answer is just a moment
    }
    setup.guideTimer = setTimeout(poll, 1000);
  };
  poll();
}

// The picture steps on Windows: once they've clicked Copy, the key is picked up and Lite goes on by itself. Whatever was
// on the clipboard before this step doesn't count.
async function setupWatchCopied(want) {
  const id = setup.watchId;
  const look = async () => (await (await fetch("/api/setup/copied", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ provider: want.provider }),
  })).json()).key || "";
  let before = null;
  const check = async () => {
    if (id !== setup.watchId) return;
    try {
      const key = await look();
      if (id !== setup.watchId) return;
      if (before === null) before = key;
      else if (key && key !== before) {
        setup.answers[want.field] = key;
        setup.got[want.provider] = true;
        return setupGo(want.to);
      }
    } catch (e) {
      return;                                   // no picking up here: they paste it, as the next step says
    }
    setup.watchTimer = setTimeout(check, 900);
  };
  check();
}

function setupGuideStop() {
  setup.guideOn = false;
  clearTimeout(setup.guideTimer);
  fetch("/api/setup/guide/stop", { method: "POST" }).catch(() => {});
}

// ---------------- Tailscale: the phone, anywhere ----------------

// Where Tailscale's icon lives, in their words
const SETUP_TRAY = /Mac/.test(navigator.platform || navigator.userAgent)
  ? "in the menu bar at the top of the screen"
  : "near the clock (it may be under the ^ arrow)";

// What a Tailscale step says, from /api/tailscale/status: { kind: busy | ok | bad, text, ready, link? }
function setupTailscaleSays(watch, ts) {
  if (watch === "pc") {
    switch (ts.state) {
      case "running": return { kind: "ok", text: "This computer is on Tailscale!", ready: true };
      case "needs_login": return { kind: "busy", ready: false, link: ts.auth_url,
        text: `Installed! Now sign in: click the Tailscale icon ${SETUP_TRAY}, then “Log in”.` };
      case "stopped": return { kind: "busy", ready: false,
        text: `Tailscale is off. Click its icon ${SETUP_TRAY} and choose “Connect”.` };
      case "not_installed": return { kind: "busy", ready: false, text: "Waiting for Tailscale to be installed…" };
      default: return { kind: "busy", ready: false, text: "Tailscale is starting…" };
    }
  }
  if (!ts.running) {
    return { kind: "bad", ready: false, text: "Tailscale isn't on for this computer. Go Back to finish that first." };
  }
  const phone = ts.phones[0];
  if (!phone) return { kind: "busy", ready: false, text: "Waiting for your phone to join…" };
  if (phone.online) return { kind: "ok", ready: true, text: `Found ${phone.name}!` };
  return { kind: "ok", ready: true, text: `Found ${phone.name}! Open Tailscale on it and make sure it's on.` };
}

// Checks Tailscale every couple of seconds while the step is up, and turns Next on once that part is done. If it's
// done already, the step says so (its `ready` words) and drops what was for doing it: the download, the QR, Skip.
function setupWatch(body, step, next) {
  const watch = step.watch;
  let readyShown = false;
  const showReady = () => {
    readyShown = true;
    const title = body.querySelector(".setup-title");
    if (title) title.replaceWith(setupText("h2", "setup-title", setupValue(step.ready.title)));
    body.querySelectorAll(".setup-line").forEach((el) => el.remove());
    const after = body.querySelector(".setup-title");
    for (const line of [...setupValue(step.ready.lines)].reverse()) after.after(setupText("p", "setup-line", line));
    body.querySelectorAll(".setup-link-button, .setup-qr").forEach((el) => el.remove());
    document.querySelectorAll("#setup-choices .setup-skip").forEach((el) => el.remove());
    if (step.ready.quiet) status.remove();
  };
  // "watch": the whole row and two lines from the start, as its words grow after the plane has picked its perch
  const status = setupEl("div", "setup-key-status watch busy");
  status.appendChild(document.createTextNode("Checking…"));
  body.appendChild(status);
  const id = setup.watchId;
  let said = "";
  const check = async () => {
    try {
      const ts = await (await fetch("/api/tailscale/status")).json();
      if (id !== setup.watchId) return;               // they've moved on
      const r = setupTailscaleSays(watch, ts);
      const key = `${r.kind}|${r.text}|${r.link || ""}`;
      if (key !== said) {                              // only redraw on a change, so a link isn't pulled from under them
        said = key;
        status.className = `setup-key-status ${r.kind}`;
        status.replaceChildren();
        const words = setupText("span", "", r.text);
        if (r.link) {
          words.appendChild(document.createTextNode(" Or "));
          const a = setupEl("a", "setup-inline-link", "sign in here ↗");
          a.href = r.link;
          a.target = "_blank";
          a.rel = "noopener noreferrer";
          words.appendChild(a);
        }
        status.appendChild(words);
      }
      next.disabled = !r.ready;
      if (r.ready && step.ready && !readyShown) showReady();
    } catch (e) {
      if (id !== setup.watchId) return;
    }
    setup.watchTimer = setTimeout(check, 2000);
  };
  check();
}

// A QR code on the step: Tailscale's download page for the phone, or the phone's own link to Lite. The phone link
// opens Lite set up, so their answers so far are saved first (setupFinish saves them again at the end)
async function setupQr(body, which) {
  const box = setupEl("div", "setup-qr");
  const img = setupEl("img");
  img.alt = which === "pair" ? "QR code that opens your assistant on your phone" : "QR code for Tailscale's download page";
  box.appendChild(img);
  const caption = setupEl("div", "setup-qr-caption");
  box.appendChild(caption);
  body.appendChild(box);
  const id = setup.watchId;
  try {
    let data;
    if (which === "pair") {
      box.classList.add("loading");
      await setupSave();
      data = await (await fetch("/api/pair")).json();
    } else {
      data = await (await fetch("/api/tailscale/phone_qr")).json();
    }
    if (id !== setup.watchId) return;
    box.classList.remove("loading");
    img.src = data.qr_image;
    caption.textContent = which === "pair"
      ? (data.anywhere ? "" : "Tailscale isn't on here, so this link only works on your Wi-Fi.")
      : "or go to tailscale.com/download";
  } catch (e) {
    if (id !== setup.watchId) return;
    box.classList.remove("loading");
    caption.textContent = "The code couldn't be made. You can find it later under Connect Phone.";
  }
}

// The paste step: one big box that checks the key as soon as it's pasted, in plain words
function setupPasteBox(body, paste, next) {
  const input = setupEl("input", "setup-input setup-key");
  // Picked up by the guide: there's nothing for them to read in it, so it shows as dots
  input.type = setup.got[paste.provider] ? "password" : "text";
  input.setAttribute("aria-labelledby", "setup-title");
  input.placeholder = "Paste it here";
  input.autocomplete = "off";
  input.spellcheck = false;
  input.value = setup.answers[paste.field] || "";
  const status = setupEl("div", "setup-key-status");
  status.setAttribute("role", "status");

  // way: a button under the words, for what to do about it
  const say = (kind, text, way) => {
    status.className = `setup-key-status ${kind}`;
    status.textContent = text;
    body.querySelectorAll(".setup-way").forEach((el) => el.remove());
    if (way) {
      const b = setupEl("button", "setup-chip setup-way", way.label);
      b.type = "button";
      b.addEventListener("click", way.go);
      status.after(b);
    }
  };

  const check = async () => {
    const key = input.value.trim();
    setup.answers[paste.field] = key;
    next.disabled = true;
    if (!key) return say("", "");
    if (setup.keyOk[paste.provider] === key) {
      next.disabled = false;
      return say("ok", setupValue(paste.ok));
    }
    say("busy", `Checking your key with ${paste.name}…`);
    try {
      const res = await fetch("/api/onboarding/test_key", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ provider: paste.provider, key }),
      });
      const data = await res.json();
      if (input.value.trim() !== key) return;          // they changed it meanwhile
      if (data.valid) {
        setup.keyOk[paste.provider] = key;
        next.disabled = false;
        say("ok", setupValue(paste.ok));
        next.focus();
      } else if (data.reason === "account" && paste.account) {
        say("bad", paste.account, { label: "Use Groq instead", go: () => setupGo("q-open") });
      } else if (data.reason === "key") {
        say("bad", setupValue(paste.retry));
      } else {
        say("bad", data.reason === "offline" ? `I couldn't reach ${paste.name}. Check your internet connection.`
          : `${paste.name} is having trouble right now. Give it a minute.`, { label: "Check again", go: check });
      }
    } catch (e) {
      say("bad", "Something went wrong while I checked it.", { label: "Check again", go: check });
    }
  };

  input.addEventListener("input", () => {
    clearTimeout(setup.testTimer);
    setup.testTimer = setTimeout(check, 500);
  });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.isComposing && !next.disabled) setupNext();
  });
  body.appendChild(input);
  body.appendChild(status);
  setTimeout(() => input.focus(), 50);

  if (input.value.trim()) check();
  return setup.keyOk[paste.provider] === input.value.trim() && !!input.value.trim();
}

// Saves their answers (safe to repeat: the phone-link step saves early so the phone opens Lite already set up)
async function setupSave() {
  const a = setup.answers;
  const res = await fetch("/api/onboarding/save", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      user_name: a.userName || "Friend",
      assistant_name: a.assistantName || "Nova",
      gemini_api_key: a.geminiKey,
      groq_api_key: a.groqKey,
      use_semantic_memory: false,     // a choice for later, in Connections
    }),
  });
  const data = await res.json();
  if (!data.onboarded) throw new Error("not saved");
}

async function setupFinish() {
  const next = document.getElementById("setup-next");
  next.disabled = true;
  next.textContent = "Getting things ready…";
  const a = setup.answers;
  try {
    await setupSave();
    state.userName = a.userName;
    state.assistantName = a.assistantName;
    if (WINDOW_MODE === "splash") {
      // The launch window fades out and the app window opens, with the welcome in its chat
      leaveLaunchWindow(() => callApp("setup_done", false));
      return;
    }
    elements.onboardingModal.style.display = "none";
    await checkStatus();
    showWelcome(true);
  } catch (err) {
    next.disabled = false;
    next.textContent = setupValue(SETUP_STEPS[setup.current].next);
    tell("Your answers couldn't be saved. Please try again.");
  }
}

document.addEventListener("DOMContentLoaded", () => {
  const next = document.getElementById("setup-next");
  const back = document.getElementById("setup-back");
  if (next) next.addEventListener("click", setupNext);
  if (back) back.addEventListener("click", setupBack);
});
