/**
 * AlwaysOnAgent Lite - Core Client Application
 */

// Application State
const state = {
  onboarded: false,
  userName: "Friend",
  assistantName: "Nova",
  activeTab: "tab-chat",
  isSending: false,
  currentTaskFilter: "pending",
  settingsChanged: false,
};

// DOM Elements
const elements = {
  statusIndicator: document.getElementById("status-indicator"),
  sidebarModelName: document.getElementById("sidebar-model-name"),
  viewTitle: document.getElementById("current-view-title"),
  chatMessages: document.getElementById("chat-messages"),
  chatInput: document.getElementById("chat-input"),
  btnSendChat: document.getElementById("btn-send-chat"),
  btnClearChat: document.getElementById("btn-clear-chat"),
  proactiveBanner: document.getElementById("proactive-notice-banner"),
  proactiveBannerText: document.getElementById("proactive-banner-text"),
  btnDismissBanner: document.getElementById("btn-dismiss-banner"),
  btnBannerDone: document.getElementById("btn-banner-done"),

  // Sidebar drawer (narrow screens)
  btnMenu: document.getElementById("btn-menu"),
  sidebarScrim: document.getElementById("sidebar-scrim"),

  // Chat composer is a <form> with a growing <textarea>
  chatForm: document.getElementById("chat-form"),

  // Tasks (separate from notes)
  tasksContainer: document.getElementById("tasks-list-container"),
  upcomingContainer: document.getElementById("upcoming-container"),
  newTaskTitle: document.getElementById("new-task-title"),
  newTaskPriority: document.getElementById("new-task-priority"),
  newTaskDue: document.getElementById("new-task-due"),
  addTaskForm: document.getElementById("add-task-form"),
  navTaskCount: document.getElementById("nav-task-count"),

  // Integrations Hub
  integrationsContainer: document.getElementById("integrations-cards-container"),

  // Phone Connect
  phoneQrImg: document.getElementById("phone-qr-img"),
  phoneUrlText: document.getElementById("phone-url-text"),

  // Memory & Notes
  memoriesGrid: document.getElementById("memories-grid"),
  notesGrid: document.getElementById("notes-grid"),
  btnAddNoteModal: document.getElementById("btn-add-note-modal"),

  // Settings
  settingUserName: document.getElementById("setting-user-name"),
  settingAssistantName: document.getElementById("setting-assistant-name"),
  settingGeminiKey: document.getElementById("setting-gemini-key"),
  settingGroqKey: document.getElementById("setting-groq-key"),
  settingMinimizeToTray: document.getElementById("setting-minimize-to-tray"),
  settingPointMe: document.getElementById("setting-point-me"),
  btnTestGeminiSettings: document.getElementById("btn-test-gemini-settings"),
  btnTestGroqSettings: document.getElementById("btn-test-groq-settings"),
  msgGeminiSettings: document.getElementById("msg-gemini-settings"),
  msgGroqSettings: document.getElementById("msg-groq-settings"),
  tabSettings: document.getElementById("tab-settings"),
  saveBar: document.getElementById("save-bar"),
  saveBarText: document.getElementById("save-bar-text"),
  btnUndoSettings: document.getElementById("btn-undo-settings"),
  btnSaveSettings: document.getElementById("btn-save-settings"),
  btnQuitApp: document.getElementById("btn-quit-app"),

  // Google Workspace modal
  googleModal: document.getElementById("google-modal"),
  googleStatusBanner: document.getElementById("google-status-banner"),
  btnCloseGoogleModal: document.getElementById("btn-close-google-modal"),
  btnGoogleSigninBuiltin: document.getElementById("btn-google-signin-builtin"),
  btnGoogleSigninCustom: document.getElementById("btn-google-signin-custom"),
  btnSaveGoogleCreds: document.getElementById("btn-save-google-creds"),
  googleCredFileInput: document.getElementById("google-cred-file-input"),

  // Image lightbox
  lightbox: document.getElementById("image-lightbox"),
  lightboxImg: document.getElementById("lightbox-img"),

  // First-run setup (its steps: setup.js)
  onboardingModal: document.getElementById("onboarding-modal"),
};

// ---------------- "Are you sure?" and messages ----------------
// The native <dialog id="confirm-dialog"> in place of confirm()/alert(): it matches the app, the browser handles focus,
// the inert page, Esc and returning focus to the button that opened it, and nothing freezes the page while it waits.
// One at a time: a second request waits for the first to be answered.
let appDialogQueue = Promise.resolve();

function openAppDialog(message, { ask, confirmLabel = "OK", cancelLabel = "Cancel" }) {
  const run = () => {
    const dialog = document.getElementById("confirm-dialog");
    if (!dialog || typeof dialog.showModal !== "function") {
      // No dialog on this page: the browser's own box rather than no answer at all
      if (ask) return Promise.resolve(window.confirm(message));
      window.alert(message);
      return Promise.resolve(true);
    }
    const ok = document.getElementById("confirm-dialog-ok");
    const cancel = document.getElementById("confirm-dialog-cancel");
    document.getElementById("confirm-dialog-message").textContent = message;
    ok.textContent = confirmLabel;
    cancel.textContent = cancelLabel;
    cancel.hidden = !ask;
    // Focus starts on the safe choice for a question (Cancel), on OK for a message
    cancel.toggleAttribute("autofocus", ask);
    ok.toggleAttribute("autofocus", !ask);

    const { promise, resolve } = Promise.withResolvers();
    dialog.addEventListener("close", () => {
      const answer = dialog.returnValue;
      dialog.returnValue = "";        // Esc sets no value, and browsers differ on clearing the last one
      resolve(answer === "ok");
    }, { once: true });
    dialog.returnValue = "";
    dialog.showModal();
    return promise;
  };
  const result = appDialogQueue.then(run, run);
  appDialogQueue = result.catch(() => {});
  return result;
}

// Resolves true for OK, false for Cancel or Esc
function askConfirm(message, options = {}) {
  return openAppDialog(message, { ...options, ask: true });
}

// A message with an OK button; callers needn't wait for it
function tell(message) {
  return openAppDialog(message, { ask: false });
}

// One of the page's own icons (the <symbol>s at the top of index.html)
function icon(name) {
  return `<svg class="${name === "plane" ? "i-plane" : "i"}" aria-hidden="true"><use href="#i-${name}"/></svg>`;
}

// Settings > Things it taught you: the "How do I...?" lessons Lite kept, each with a Remove button
async function loadLessons() {
  const box = document.getElementById("my-lessons");
  const list = document.getElementById("my-lessons-list");
  if (!box || !list) return;
  try {
    const res = await fetch("/api/lessons");
    if (!res.ok) return;
    const { lessons } = await res.json();
    list.textContent = "";
    for (const lesson of lessons) {
      const row = document.createElement("li");
      const name = document.createElement("span");
      name.textContent = `How do I ${lesson.goal}?`;
      if (lesson.aliases?.length) {
        const words = document.createElement("div");
        words.textContent = "Also recognizes “" + lesson.aliases.join("”, “") + "”";
        const clear = document.createElement("button");
        clear.type = "button";
        clear.className = "btn-quiet";
        clear.textContent = "Forget other wording";
        clear.addEventListener("click", async () => {
          const result = await fetch(`/api/lessons/${lesson.id}/aliases`, { method: "DELETE" });
          if (result.ok) return loadLessons();
          clear.textContent = "Couldn't forget wording. Try again";
        });
        name.append(words, clear);
      }
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "btn-quiet";
      remove.textContent = "Remove";
      remove.setAttribute("aria-label", `Remove the lesson: ${lesson.goal}`);
      remove.addEventListener("click", async () => {
        await fetch(`/api/lessons/${lesson.id}`, { method: "DELETE" });
        loadLessons();
      });
      row.append(name, remove);
      list.append(row);
    }
    box.hidden = lessons.length === 0;
  } catch (err) {
    console.warn("Couldn't load the lessons:", err);
  }
}

// Text made safe to put in HTML: anything stored (task titles, memories, notes, chat) can come from an email or a
// web page, and must show as text, never run as code
function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

// The Markdown the AI writes: paragraphs, lists, headings, tables, code, bold, italic and web links. Everything is
// escaped first, so the only HTML that comes out is what's written here.
function parseMarkdown(text) {
  if (!text) return "";
  // Code is set aside while the rest is worked on, so a * or # inside it stays as it is
  const kept = [];
  const keep = (html) => `\u0000${kept.push(html) - 1}\u0000`;
  const source = escapeHtml(String(text).replace(/\u0000/g, "").replace(/\r\n?/g, "\n"))
    .replace(/```[^\S\n]*(?:[\w+-]*\n)?([\s\S]*?)```/g, (match, code) => `\n${keep(`<pre><code>${code.trim()}</code></pre>`)}\n`)
    .replace(/`([^`\n]+)`/g, (match, code) => keep(`<code>${code}</code>`));

  const inline = (s) => s
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/\*([^*\s][^*]*)\*/g, "<em>$1</em>")
    // Only web links become links: a javascript: or data: link shows as plain text
    .replace(/\[([^\]]+)\]\(([^)]+)\)/g, (match, label, url) => /^https?:\/\//i.test(url)
      ? `<a href="${url}" target="_blank" rel="noopener noreferrer">${label}</a>`
      : `${label} (${url})`);

  const out = [];
  let words = [];                          // the lines of the paragraph being read
  let list = null;                         // { tag, start, items } while in a list
  let rows = [];                           // the lines of a table
  const endWords = () => { if (words.length) out.push(`<p>${words.map(inline).join("<br>")}</p>`); words = []; };
  const endList = () => {
    if (list) out.push(`<${list.tag}${list.start > 1 ? ` start="${list.start}"` : ""}>${list.items.map((i) => `<li${i.deep ? ' class="deep"' : ""}>${i.html}</li>`).join("")}</${list.tag}>`);
    list = null;
  };
  const endRows = () => {
    if (!rows.length) return;
    const cells = rows.map((r) => r.trim().replace(/^\||\|$/g, "").split("|").map((c) => inline(c.trim())));
    const ruled = cells.length > 1 && cells[1].every((c) => /^:?-+:?$/.test(c));
    if (ruled) {
      const line = (row, tag) => `<tr>${row.map((c) => `<${tag}>${c}</${tag}>`).join("")}</tr>`;
      out.push(`<div class="table-scroll"><table><thead>${line(cells[0], "th")}</thead><tbody>${cells.slice(2).map((r) => line(r, "td")).join("")}</tbody></table></div>`);
    } else {
      out.push(`<p>${rows.map(inline).join("<br>")}</p>`);
    }
    rows = [];
  };

  for (const line of source.split("\n")) {
    if (/^\s*\|.*\|\s*$/.test(line)) { endWords(); endList(); rows.push(line); continue; }
    endRows();
    const item = line.match(/^(\s*)(?:([-*•])|(\d{1,3})[.)])\s+(.*)$/);
    const heading = line.match(/^#{1,6}\s+(.*)$/);
    if (item) {
      endWords();
      const tag = item[2] ? "ul" : "ol";
      const deep = item[1].length >= 2 && !!list;
      if (list && list.tag !== tag && !deep) endList();
      if (!list) list = { tag, start: Number(item[3]) || 1, items: [] };
      list.items.push({ html: inline(item[4]), deep });
    } else if (!line.trim()) {
      endWords();                          // a list goes on over a blank line, if more of it follows
    } else if (heading) {
      endWords(); endList();
      out.push(`<h3>${inline(heading[1])}</h3>`);
    } else if (/^\s*(?:-{3,}|\*{3,})\s*$/.test(line)) {
      endWords(); endList();
      out.push("<hr>");
    } else if (/^\u0000\d+\u0000$/.test(line.trim()) && kept[Number(line.trim().slice(1, -1))].startsWith("<pre>")) {
      endWords(); endList();
      out.push(line.trim());
    } else if (list && /^\s{2,}/.test(line) && !words.length) {
      list.items.at(-1).html += `<br>${inline(line.trim())}`;       // the rest of a list item, on its own line
    } else {
      endList();
      words.push(line);
    }
  }
  endWords(); endList(); endRows();
  return out.join("").replace(/\u0000(\d+)\u0000/g, (match, n) => kept[Number(n)]);
}

// ---------------- SKYWRITING ANIMATED LOGO SPLASH ----------------

let splashAnimationDone = false;

function initSkywritingLogo() {
  const fullFlightPath = document.getElementById("fullFlightPath");
  const maskStroke = document.getElementById("maskStroke");
  const skyLettersGroup = document.getElementById("skyLettersGroup");
  const stardustLayer = document.getElementById("stardustLayer");
  const penTrail = document.getElementById("penTrail");
  const goldCheck = document.getElementById("goldCheck");
  const paperPlane = document.getElementById("paperPlane");
  const planeBody = document.getElementById("planeBody");
  const planeWingLeft = document.getElementById("planeWingLeft");
  const planeWingRight = document.getElementById("planeWingRight");
  const logoScene = document.getElementById("logoScene");

  if (!fullFlightPath || !maskStroke || typeof motion === "undefined") {
    splashAnimationDone = true;
    return;
  }

  const TOTAL_LEN = fullFlightPath.getTotalLength();
  const CHECK_LEN = maskStroke.getTotalLength();
  const CHECK_START_DIST = TOTAL_LEN - CHECK_LEN;

  const LETTER_VARIATIONS = [
    { ch: 'A', size: 58, rot: -6, dy: 1, dx: 0, color: '#FF007F' },
    { ch: 'l', size: 60, rot: 4, dy: -3, dx: 30 },
    { ch: 'w', size: 54, rot: -4, dy: 3, dx: 49 },
    { ch: 'a', size: 55, rot: 5, dy: -2, dx: 80 },
    { ch: 'y', size: 57, rot: -6, dy: 4, dx: 108 },
    { ch: 's', size: 53, rot: 3, dy: -2, dx: 134 },
    { ch: 'O', size: 60, rot: -5, dy: -2, dx: 165, color: '#FF007F' },
    { ch: 'n', size: 54, rot: 6, dy: 3, dx: 199 },
    { ch: 'A', size: 59, rot: -5, dy: -3, dx: 236, color: '#FF007F' },
    { ch: 'g', size: 56, rot: 4, dy: 5, dx: 272 },
    { ch: 'e', size: 52, rot: -4, dy: -1, dx: 301 },
    { ch: 'n', size: 55, rot: 5, dy: 2, dx: 328 },
    { ch: 't', size: 58, rot: -3, dy: -3, dx: 360 },
    { ch: '-', size: 50, rot: 7, dy: -6, dx: 384 },
    { ch: 'L', size: 60, rot: -6, dy: -3, dx: 406 },
    { ch: 'i', size: 55, rot: 3, dy: 2, dx: 434 },
    { ch: 'T', size: 62, rot: -4, dy: -4, dx: 454 },
    { ch: 'e', size: 54, rot: 6, dy: 1, dx: 486 },
  ];

  const START_X = 136;
  const BASELINE_Y = 114;

  const letterPlan = LETTER_VARIATIONS.map((v) => ({
    ...v,
    targetX: START_X + v.dx,
    targetY: BASELINE_Y + v.dy,
    revealed: false
  }));

  const DUST_COLOURS = ["#FF007F", "#00F0FF", "#FFD700", "#FFFFFF", "#38BDF8"];
  let lastDustX = null;
  let lastDustY = null;

  function shedStardust(x, y) {
    if (!stardustLayer) return;
    if (lastDustX !== null && Math.hypot(x - lastDustX, y - lastDustY) < 20) return;
    lastDustX = x;
    lastDustY = y;

    const g = document.createElementNS("http://www.w3.org/2000/svg", "g");
    const rx = x + motion.between(-6, 6);
    const ry = y + motion.between(-6, 6);
    g.setAttribute("transform", `translate(${rx} ${ry})`);

    const color = motion.oneOf(DUST_COLOURS);
    const node = document.createElementNS("http://www.w3.org/2000/svg", "circle");
    node.setAttribute("cx", "0");
    node.setAttribute("cy", "0");
    node.setAttribute("r", motion.between(1.2, 2.2).toFixed(1));
    node.setAttribute("fill", color);
    node.style.filter = `drop-shadow(0 0 3px ${color})`;
    g.appendChild(node);
    stardustLayer.appendChild(g);

    drift(g, node, 0.95, motion.between(-8, 8), motion.between(-2, 12), 0.38);
  }

  // A speck of dust growing as it floats off and fades
  function drift(g, node, bright, toX, toY, duration) {
    motion.play({
      duration,
      update: (k) => {
        node.setAttribute("transform", `translate(${toX * k} ${toY * k}) scale(${k})`);
        node.style.opacity = motion.mix(bright, 0, k);
      },
      done: () => g.remove(),
    });
  }

  function popTipSparkles(x, y) {
    if (!stardustLayer) return;
    for (let i = 0; i < 20; i++) {
      const g = document.createElementNS("http://www.w3.org/2000/svg", "g");
      g.setAttribute("transform", `translate(${x} ${y})`);

      const color = motion.oneOf(["#FFD700", "#FFAA00", "#FF007F", "#00F0FF", "#FFFFFF"]);
      const node = document.createElementNS("http://www.w3.org/2000/svg", "circle");
      node.setAttribute("cx", "0");
      node.setAttribute("cy", "0");
      node.setAttribute("r", motion.between(1.4, 2.6).toFixed(1));
      node.setAttribute("fill", color);
      node.style.filter = `drop-shadow(0 0 4px ${color})`;
      g.appendChild(node);
      stardustLayer.appendChild(g);

      const angle = (i / 20) * Math.PI * 2 + motion.between(-0.15, 0.15);
      const dist = motion.between(14, 38);
      const tx = Math.cos(angle) * dist;
      const ty = Math.sin(angle) * dist - 3;

      drift(g, node, 1, tx, ty, motion.between(0.40, 0.65));
    }
  }

  function revealLetter(lp) {
    if (!skyLettersGroup) return;
    const letterG = document.createElementNS("http://www.w3.org/2000/svg", "g");
    letterG.setAttribute("transform", `translate(${lp.targetX} ${lp.targetY}) rotate(${lp.rot})`);
    
    const textNode = document.createElementNS("http://www.w3.org/2000/svg", "text");
    textNode.setAttribute("class", "sky-letter");
    textNode.setAttribute("font-size", lp.size);
    textNode.textContent = lp.ch;

    if (lp.color) {
      textNode.style.fill = lp.color;
      textNode.style.stroke = lp.color;
      textNode.style.filter = `drop-shadow(0 0 4px ${lp.color}) drop-shadow(0 0 12px ${lp.color}) drop-shadow(0 0 26px rgba(255, 0, 127, 0.85))`;
    }

    letterG.appendChild(textNode);
    skyLettersGroup.appendChild(letterG);

    // It grows from its own middle, where it stands
    const place = letterG.getAttribute("transform");
    const box = letterG.getBBox();
    const [mx, my] = [box.x + box.width / 2, box.y + box.height / 2];
    motion.play({
      duration: 0.22,
      ease: "back.out",
      update: (k) => {
        letterG.setAttribute("transform", `${place} translate(${mx} ${my}) scale(${motion.mix(0.85, 1, k)}) translate(${-mx} ${-my})`);
        letterG.style.opacity = Math.min(1, k);
      },
    });
  }

  const flight = { dist: 0 };
  let smoothedHeading = 0;
  let smoothedBank = 0;
  let smoothedYaw = 0;
  let smoothedPitch = 0;

  function updateFlight() {
    const dist = flight.dist;
    const pt = fullFlightPath.getPointAtLength(dist);

    const a = fullFlightPath.getPointAtLength(Math.max(0, dist - 6));
    const b = fullFlightPath.getPointAtLength(Math.min(TOTAL_LEN, dist + 6));
    const rawHeading = Math.atan2(b.y - a.y, b.x - a.x) * 180 / Math.PI;

    let angleDiff = (rawHeading - smoothedHeading + 180) % 360 - 180;
    smoothedHeading += angleDiff * 0.40;

    const lookAheadDist = Math.min(TOTAL_LEN, dist + 24);
    const lookBehindDist = Math.max(0, dist - 24);
    const ptAhead = fullFlightPath.getPointAtLength(lookAheadDist);
    const ptBehind = fullFlightPath.getPointAtLength(lookBehindDist);

    const hAhead = Math.atan2(ptAhead.y - pt.y, ptAhead.x - pt.x) * 180 / Math.PI;
    const hBehind = Math.atan2(pt.y - ptBehind.y, pt.x - ptBehind.x) * 180 / Math.PI;
    let turnRate = (hAhead - hBehind + 180) % 360 - 180;

    const targetYaw = Math.max(-24, Math.min(24, turnRate * 0.95));
    smoothedYaw += (targetYaw - smoothedYaw) * 0.28;

    const climbAngle = -Math.atan2(b.y - a.y, Math.abs(b.x - a.x) + 0.1) * (180 / Math.PI);
    const turnElevatorPitch = Math.min(18, Math.pow(Math.abs(turnRate) / 6, 1.4) * 2.2);
    const targetPitch = Math.max(-32, Math.min(35, climbAngle * 0.55 + turnElevatorPitch));
    smoothedPitch += (targetPitch - smoothedPitch) * 0.25;

    const finalHeading = smoothedHeading + smoothedYaw;

    const targetBank = Math.max(-55, Math.min(55, turnRate * 2.85));
    smoothedBank += (targetBank - smoothedBank) * 0.24;

    const pitchRad = smoothedPitch * Math.PI / 180;
    const bankRad = smoothedBank * Math.PI / 180;
    const yawRad = smoothedYaw * Math.PI / 180;

    const bankScaleY = Math.cos(bankRad) * 0.42 + 0.58;
    const pitchScaleX = Math.cos(pitchRad) * 0.28 + 0.72;
    const bankSkewX = -Math.sin(bankRad) * 15;
    const yawSkewY = Math.sin(yawRad) * 8;

    const headingRad = finalHeading * Math.PI / 180;
    const tailX = pt.x - Math.cos(headingRad) * (30 * pitchScaleX);
    const tailY = pt.y - Math.sin(headingRad) * (30 * pitchScaleX);

    paperPlane.setAttribute("transform", `translate(${pt.x.toFixed(2)}, ${pt.y.toFixed(2)}) rotate(${finalHeading.toFixed(2)})`);
    paperPlane.style.opacity = dist < 25 ? (dist / 25).toFixed(2) : "1";

    planeBody.setAttribute("transform", `scale(${pitchScaleX.toFixed(3)}, ${bankScaleY.toFixed(3)}) skewX(${bankSkewX.toFixed(2)}) skewY(${yawSkewY.toFixed(2)})`);

    if (planeWingLeft && planeWingRight) {
      const bankRatio = Math.max(-1, Math.min(1, smoothedBank / 40));
      const pitchBonus = Math.max(-0.2, Math.min(0.2, smoothedPitch / 60));
      if (bankRatio < -0.05) {
        const t = -bankRatio;
        planeWingLeft.style.fill = `rgb(${Math.round(234 - 50*t)}, ${Math.round(244 - 35*t)}, 255)`;
        planeWingRight.style.fill = "#FFFFFF";
        planeWingLeft.style.opacity = (1 - 0.25 * t).toFixed(2);
        planeWingRight.style.opacity = "1";
      } else if (bankRatio > 0.05) {
        const t = bankRatio;
        planeWingLeft.style.fill = "#FFFFFF";
        planeWingRight.style.fill = `rgb(${Math.round(234 - 50*t)}, ${Math.round(244 - 35*t)}, 255)`;
        planeWingLeft.style.opacity = "1";
        planeWingRight.style.opacity = (1 - 0.25 * t).toFixed(2);
      } else {
        planeWingLeft.style.fill = pitchBonus > 0 ? "#F4FAFF" : "#EAF4FD";
        planeWingRight.style.fill = "#FFFFFF";
        planeWingLeft.style.opacity = "1";
        planeWingRight.style.opacity = "1";
      }
    }

    shedStardust(tailX, tailY);

    if (dist < CHECK_START_DIST) {
      letterPlan.forEach((lp) => {
        if (tailX >= lp.targetX && !lp.revealed) {
          lp.revealed = true;
          revealLetter(lp);
        }
      });

      const trailLen = 95;
      const trailEnd = Math.max(0, dist - 24);
      const trailStart = Math.max(0, dist - trailLen);
      penTrail.style.strokeDasharray = `${Math.max(0, trailEnd - trailStart)} ${TOTAL_LEN * 2}`;
      penTrail.style.strokeDashoffset = `${-trailStart}`;
      maskStroke.style.strokeDashoffset = `${CHECK_LEN}`;
    } else {
      letterPlan.forEach((lp) => {
        if (!lp.revealed) {
          lp.revealed = true;
          revealLetter(lp);
        }
      });

      penTrail.style.strokeDasharray = `0 9999`;
      const checkDist = dist - CHECK_START_DIST;
      maskStroke.style.strokeDashoffset = `${Math.max(0, CHECK_LEN - checkDist)}`;

      if (dist >= TOTAL_LEN - 4) {
        if (!goldCheck.sparkled) {
          goldCheck.sparkled = true;
          popTipSparkles(pt.x, pt.y);
        }
        paperPlane.style.opacity = "0";
      }
    }
  }

  // Pre-set initial states
  logoScene.style.opacity = 1;
  maskStroke.style.strokeDasharray = `${CHECK_LEN} ${CHECK_LEN}`;
  maskStroke.style.strokeDashoffset = `${CHECK_LEN}`;
  penTrail.style.strokeDasharray = `0 9999`;

  const initA = fullFlightPath.getPointAtLength(0);
  const initB = fullFlightPath.getPointAtLength(6);
  smoothedHeading = Math.atan2(initB.y - initA.y, initB.x - initA.x) * 180 / Math.PI;

  // Plane begins flight immediately upon splash appearing
  motion.play({
    delay: 0.2,
    duration: 5.2,
    ease: "power1.inOut",
    update: (k) => {
      flight.dist = TOTAL_LEN * k;
      if (k > 0) updateFlight();
    },
  });

  // Checkmark complete + reveal ready state
  motion.play({ delay: 5.4, done: () => {
    maskStroke.style.strokeDashoffset = "0";
    penTrail.style.strokeDasharray = `0 9999`;
    paperPlane.style.opacity = "0";
    splashAnimationDone = true;
    window.dispatchEvent(new CustomEvent("splash_ready_to_exit"));
  } });
}

// ---------------- WINDOWS ----------------
// The desktop app (run.py) opens this page in two windows, named in the address:
//   ?window=splash  the borderless launch window: the splash with Enter, then on first run setup, in place
//   ?window=main    the app itself, no splash
// No ?window= (a browser, --browser): the splash and setup show over the app, as before.
const WINDOW_MODE = new URLSearchParams(location.search).get("window") || "";

// run.py's functions for the launch window (pywebview's js_api): splash_loaded, enter, setup_done, quit
function callApp(name, ...args) {
  const go = () => {
    const api = window.pywebview && window.pywebview.api;
    if (api && api[name]) api[name](...args);
  };
  if (window.pywebview && window.pywebview.api) go();
  else window.addEventListener("pywebviewready", go, { once: true });
}

// Enter appears once the logo is done; clicking it (or pressing Enter) goes on
function showEnterButton(onEnter) {
  const button = document.getElementById("splash-enter");
  if (!button) return onEnter();
  button.classList.add("show");
  button.focus();
  button.addEventListener("click", () => {
    button.disabled = true;
    onEnter();
  }, { once: true });
}

// Waits for the logo's first play (the skywriting flight + checkmark), then goes on
function whenSplashDone(then) {
  let done = false;
  const once = () => {
    if (done) return;
    done = true;
    then();
  };
  if (splashAnimationDone) return once();
  window.addEventListener("splash_ready_to_exit", once, { once: true });
  setTimeout(once, 12000);     // never stuck if the animation fails
}

// Enter on first run: the logo lifts away and setup arrives in the same window (body.to-setup, style.css)
function splashToSetup() {
  const body = document.body;
  const splash = document.getElementById("app-splash");
  // The lift starts on the click; setup is built a moment later, under the fading splash (building it first held
  // the animation back by half a second)
  if (splash) splash.classList.add("leaving");
  setTimeout(() => {
    body.classList.add("setup-window", "to-setup");
    startSetup();
    const close = document.getElementById("setup-close");
    if (close) close.addEventListener("click", () => callApp("quit"), { once: true });
  }, 120);
  setTimeout(() => {
    if (splash) splash.style.display = "none";
    body.classList.remove("splash-window");
  }, 1200);
  setTimeout(() => body.classList.remove("to-setup"), 1800);
}

// Leaving the launch window for the app: it fades to black first, then the app window opens
function leaveLaunchWindow(then) {
  document.body.classList.add("launch-leaving");
  setTimeout(then, 450);
}

// An empty chat: a hello in Lite's own handwriting, the plane on its way in, and a few things to press, so nobody
// has to think of what to type. It goes as soon as something is said.
const STARTERS = ["What can you help me with?", "Remind me to drink some water in 10 minutes", "Add buying milk to my to-do list"];

function hello(justSetUp) {
  const name = state.userName && state.userName !== "Friend" ? `, ${state.userName}` : "";
  if (justSetUp) return `Welcome${name}!`;
  const hour = new Date().getHours();
  return `Good ${hour < 5 || hour >= 18 ? "evening" : hour < 12 ? "morning" : "afternoon"}${name}.`;
}

function showWelcome(justSetUp = false) {
  const box = document.createElement("div");
  box.className = "welcome";
  box.id = "welcome";
  box.innerHTML = `
    <svg class="flight" viewBox="0 0 720 210" aria-hidden="true">
      <defs><mask id="flown" maskUnits="userSpaceOnUse" x="0" y="0" width="720" height="210"><path class="flight-mask" pathLength="1" d="M4 150C110 178 236 168 330 126S456 58 530 58a33 33 0 1 1-.1 0c44 0 82 0 114-10"/></mask></defs>
      <path class="flight-trail" mask="url(#flown)" d="M4 150C110 178 236 168 330 126S456 58 530 58a33 33 0 1 1-.1 0c44 0 82 0 114-10"/>
      <g class="flight-plane"><use href="#i-plane" x="-38" y="-38" width="76" height="76"/></g>
    </svg>
    <h2 class="hello"></h2>
    <p class="hello-sub"></p>
    <div class="starters"></div>`;
  box.querySelector(".hello").textContent = hello(justSetUp);
  box.querySelector(".hello-sub").textContent = `I'm ${state.assistantName}. Ask me anything in plain words, or start with one of these.`;
  const starters = box.querySelector(".starters");
  for (const text of STARTERS) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "starter";
    b.textContent = text;
    b.addEventListener("click", () => sendMessage(text));
    starters.append(b);
  }
  elements.chatMessages.replaceChildren(box);
  planeTour().then(({ available, met }) => {
    if (!available || met) return;                     // later it's in the menu on the left
    const b = document.createElement("button");
    b.type = "button";
    b.className = "starter starter-plane";
    b.innerHTML = icon("plane");
    b.append("Take the tour");
    b.addEventListener("click", async () => { if (await meetPlane()) b.remove(); });
    starters.prepend(b);
  });
}

// ---------------- "Meet your agent's plane" (core/tour.py): it introduces itself on the desktop ----------------

// Only on the computer Lite runs on, and only where the plane does (Windows): a phone gets no
async function planeTour() {
  try {
    const res = await fetch("/api/plane/tour");
    return res.ok ? await res.json() : {};
  } catch (e) {
    return {};
  }
}

// The window steps aside by itself, and comes back when the plane is done
async function meetPlane() {
  try {
    return (await (await fetch("/api/plane/tour", { method: "POST" })).json()).started;
  } catch (e) {
    return false;
  }
}

// ---------------- INITIALIZATION ----------------

async function init() {
  if (WINDOW_MODE) document.body.classList.add(`${WINDOW_MODE}-window`);

  if (WINDOW_MODE === "splash") {
    callApp("splash_loaded");
    initSkywritingLogo();
    await checkStatus(true);
    whenSplashDone(() => showEnterButton(() => (state.onboarded ? leaveLaunchWindow(() => callApp("enter")) : splashToSetup())));
    return;
  }

  // The onboarding dialog bridge must be live before anything reads or writes the
  // wizard's style.display (checkStatus and setup.js both do).
  observeOnboardingDialog();

  setupEventListeners();

  if (WINDOW_MODE === "main") {
    // The splash had its own window: this one opens straight into the app
    const splash = document.getElementById("app-splash");
    if (splash) splash.style.display = "none";
  } else {
    // Launch skywriting animated logo over background video
    initSkywritingLogo();
  }

  // Background initialization tasks (fast local API calls)
  await checkStatus(true);
  const saved = await loadMessages();
  await loadPairingInfo();
  checkForUpdates();                       // not awaited: GitHub may be slow or unreachable
  await checkProactiveNotices();
  // Reminders and notices that come up while the app is open (on the phone too)
  setInterval(checkProactiveNotices, 20000);

  const showSetupIfNeeded = () => {
    if (!state.onboarded) startSetup();
  };

  if (WINDOW_MODE === "main") {
    // Just set up in the setup window: the welcome goes in this chat
    const welcomed = new URLSearchParams(location.search).get("welcomed");
    if (welcomed && state.onboarded) {
      if (!saved) showWelcome(true);
    }
    showSetupIfNeeded();
    return;
  }

  // In a browser: the splash over the app until Enter, then it fades out
  whenSplashDone(() => showEnterButton(() => {
    const splash = document.getElementById("app-splash");
    if (splash) {
      splash.classList.add("fade-out");
      setTimeout(() => {
        splash.style.display = "none";
      }, 650);
    }
    showSetupIfNeeded();
  }));
}

async function checkStatus(isStartup = false) {
  try {
    const res = await fetch("/api/status");
    const data = await res.json();
    state.onboarded = data.onboarded;
    state.userName = data.user_name || "Friend";
    state.assistantName = data.assistant_name || "Nova";

    // Only on the chat tab: after Save Settings (or a restore) this ran while Settings was open and retitled it
    if (elements.viewTitle && document.getElementById("tab-chat")?.classList.contains("active")) {
      elements.viewTitle.textContent = `Chat with ${state.assistantName}`;
    }
    showAssistantName();
    showStatus(data);
    showTaskCount(data.total_tasks);
    fillSettings(data);
    // Backup and restore only work on the computer Lite runs on
    const backupSection = document.getElementById("backup-section");
    if (backupSection) backupSection.hidden = data.on_this_computer === false;
    document.getElementById("tell-section").hidden = data.on_this_computer === false;
    const versionEl = document.getElementById("app-version");
    if (versionEl && data.version) versionEl.textContent = `version ${data.version}`;
    loadLessons();
    loadVoices();

    // Show onboarding if not configured (skip immediate display if splash screen is currently active during startup)
    const splash = document.getElementById("app-splash");
    const isSplashActive = splash && !splash.classList.contains("fade-out") && splash.style.display !== "none";

    if (!state.onboarded) {
      // The dialog is open if it is open OR setup.js has asked for it (style.display) but
      // the bridge observer has not run yet.
      const setupShowing = elements.onboardingModal && (elements.onboardingModal.open || elements.onboardingModal.style.display === "flex");
      if (!isStartup && !isSplashActive && !setupShowing) startSetup();
    } else {
      // Hide the onboarding dialog. setup.js drives it through style.display, so clearing
      // that is what the bridge observer mirrors into close(); do not call close() here,
      // or the two would disagree about whether it is showing.
      if (elements.onboardingModal) {
        elements.onboardingModal.style.display = "none";
      }
    }
  } catch (err) {
    console.error("Failed to load status:", err);
    showStatus(null);
  }
}

// The assistant's own name, wherever the page says it
function showAssistantName() {
  const name = state.assistantName;
  document.querySelectorAll("[data-agent]").forEach((el) => { el.textContent = name; });
  document.getElementById("chat-input-label").textContent = `Message ${name}`;
  elements.chatInput.placeholder = `Ask ${name} anything`;
}

// The bottom of the sidebar: which free AI answers, or that it still needs a key. null: Lite isn't answering
function showStatus(data) {
  const el = elements.statusIndicator;
  const name = state.assistantName;
  const hasKey = data && (data.has_gemini || data.has_groq);
  el.dataset.state = !data ? "off" : hasKey ? "ready" : "needs-key";
  document.getElementById("status-title").textContent =
    !data ? "Lite isn't answering" : hasKey ? `${name} is ready` : `${name} needs a free key`;
  elements.sidebarModelName.textContent = !data ? "Try closing and opening it again"
    : data.has_gemini && data.has_groq ? "Using Gemini and Groq"
      : data.has_gemini ? "Using Gemini" : data.has_groq ? "Using Groq" : "Add one in Settings";
}

// What's saved, into the Settings boxes. Not while they're in the middle of changing something
function fillSettings(data) {
  document.getElementById("key-saved-gemini").hidden = !data.has_gemini;
  document.getElementById("key-saved-groq").hidden = !data.has_groq;
  elements.settingGeminiKey.placeholder = data.has_gemini ? "Paste a new key to replace it" : "Paste your key";
  elements.settingGroqKey.placeholder = data.has_groq ? "Paste a new key to replace it" : "Paste your key";
  if (typeof data.plane_keys === "string") showPlaneKeys(data.plane_keys);
  if (state.settingsChanged) return;
  elements.settingUserName.value = state.userName;
  elements.settingAssistantName.value = state.assistantName;
  if (data.minimize_to_tray !== undefined) elements.settingMinimizeToTray.checked = data.minimize_to_tray;
  if (data.check_for_updates !== undefined) document.getElementById("setting-check-updates").checked = data.check_for_updates;
  if (data.point_me) {
    elements.settingPointMe.checked = data.point_me.enabled === true;
    document.getElementById("setting-plane-button").checked = data.point_me.button !== false;
    showAloud(data.point_me);
  }
}

// Settings > Read the steps aloud: the switch, and under it (once it's on) the voice, the speed and a way to hear them
async function loadVoices() {
  const list = document.getElementById("setting-voice");
  if (list.options.length) return;
  try {
    const { voices, favorite } = await (await fetch("/api/voice")).json();
    for (const name of voices) list.add(new Option(name, name, name === favorite, name === favorite));
    document.getElementById("aloud").hidden = voices.length === 0;
    if (!state.settingsChanged && state.aloud) showAloud(state.aloud);
  } catch (err) {
    console.warn("Couldn't ask about the voices:", err);
  }
}

function showAloud(saved) {
  state.aloud = saved;
  const list = document.getElementById("setting-voice");
  document.getElementById("setting-aloud").checked = saved.aloud === true;
  document.getElementById("aloud-options").hidden = saved.aloud !== true;
  if ([...list.options].some((o) => o.value === saved.voice)) list.value = saved.voice;
  const speed = document.querySelector(`input[name="speed"][value="${CSS.escape(saved.speed || "normal")}"]`);
  if (speed) speed.checked = true;
}

function chosenVoice() {
  return {
    voice: document.getElementById("setting-voice").value,
    speed: document.querySelector('input[name="speed"]:checked').value,
  };
}

function hearVoice(choice) {
  return fetch("/api/voice/try", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(choice),
  }).catch((err) => console.warn("Couldn't play the voice:", err));
}

// The shortcut that works: another app may have taken Ctrl + Alt + Space, and then Lite uses a spare one
function showPlaneKeys(keys) {
  const box = document.getElementById("plane-keys");
  if (!keys) return box.replaceChildren("Click the round button at the edge of your screen");
  box.replaceChildren("Press ", ...keys.split(" + ").flatMap((name) => {
    const key = document.createElement("kbd");
    key.textContent = name;
    return [key, " "];
  }), "anywhere");
}

// The Save bar shows up with the first change, and goes once it's saved or undone
let saveBarTimer = 0;
function settingsChanged(changed, words = "You have unsaved changes.") {
  clearTimeout(saveBarTimer);
  state.settingsChanged = changed;
  elements.saveBar.classList.remove("saved");
  elements.saveBarText.textContent = words;
  elements.saveBar.hidden = !changed;
}

function settingsSaved() {
  settingsChanged(false, "Saved.");
  elements.saveBar.hidden = false;
  elements.saveBar.classList.add("saved");
  saveBarTimer = setTimeout(() => { elements.saveBar.hidden = true; }, 2200);
}

// ---------------- SIDEBAR DRAWER (narrow screens) ----------------
// On a narrow screen the sidebar is an overlay drawer (navigation-drawer pattern).
// It opens from the topbar menu button and dismisses by Esc, the scrim, the menu button
// again, or picking a section (switchTab). On wide screens it is just the sidebar and
// these are inert (the menu button is hidden and the body class has no effect).

function openSidebarDrawer() {
  document.body.classList.add("sidebar-open");
  if (elements.btnMenu) elements.btnMenu.setAttribute("aria-expanded", "true");
}

function closeSidebarDrawer() {
  if (!document.body.classList.contains("sidebar-open")) return;
  document.body.classList.remove("sidebar-open");
  if (elements.btnMenu) elements.btnMenu.setAttribute("aria-expanded", "false");
}

function toggleSidebarDrawer() {
  if (document.body.classList.contains("sidebar-open")) closeSidebarDrawer();
  else openSidebarDrawer();
}

// ---------------- ONBOARDING DIALOG BRIDGE ----------------
// The first-run wizard lives in setup.js (not editable here), which still shows and hides
// #onboarding-modal by setting style.display = "flex" / "none". That element is a native
// <dialog> now, so its visibility is owned by showModal()/close() — a style change alone
// does not open or close it. This bridge mirrors the wizard's style change into the
// dialog's open state. setup.js and app.js both drive it ONLY through style.display, so
// the two can never disagree about whether it is showing. The dialog has
// closedby="none" (blocking first-run setup), so Esc and light-dismiss do nothing; this
// listener only reacts to style.display changes, never to a keypress.

function syncOnboardingDialog() {
  const dlg = elements.onboardingModal;
  if (!dlg) return;
  const wantOpen = dlg.style.display === "flex";
  if (wantOpen && !dlg.open) {
    dlg.showModal();
  } else if (!wantOpen && dlg.open) {
    dlg.close();
  }
}

function observeOnboardingDialog() {
  const dlg = elements.onboardingModal;
  if (!dlg) return;
  new MutationObserver(syncOnboardingDialog).observe(dlg, {
    attributes: true,
    attributeFilter: ["style"],
  });
  syncOnboardingDialog();
}

// ---------------- TAB NAVIGATION ----------------

function switchTab(tabId) {
  state.activeTab = tabId;

  // Update nav buttons
  document.querySelectorAll(".nav-item").forEach((btn) => {
    const isActive = btn.dataset.tab === tabId;
    btn.classList.toggle("active", isActive);
    if (isActive) btn.setAttribute("aria-current", "page");
    else btn.removeAttribute("aria-current");
  });

  // Update tab content
  document.querySelectorAll(".tab-content").forEach((tab) => {
    tab.classList.toggle("active", tab.id === tabId);
  });

  // Each screen's own actions beside its title
  document.querySelectorAll(".topbar-actions [data-for]").forEach((el) => { el.hidden = el.dataset.for !== tabId; });

  // On a narrow screen the sidebar is a drawer; picking a section closes it.
  closeSidebarDrawer();

  // Update header title & trigger loaders
  if (tabId === "tab-chat") {
    elements.viewTitle.textContent = `Chat with ${state.assistantName}`;
    checkProactiveNotices();
  } else if (tabId === "tab-tasks") {
    elements.viewTitle.textContent = "To-do";
    loadTasks(state.currentTaskFilter);
    loadUpcoming();
  } else if (tabId === "tab-integrations") {
    elements.viewTitle.textContent = "Connections";
    loadIntegrations();
  } else if (tabId === "tab-memory") {
    elements.viewTitle.textContent = "Memory & notes";
    loadMemoriesAndNotes();
  } else if (tabId === "tab-phone") {
    elements.viewTitle.textContent = "Connect Phone";
    loadPairingInfo();
  } else if (tabId === "tab-settings") {
    elements.viewTitle.textContent = "Settings";
  }
}

// ---------------- PROACTIVE NOTICES ----------------

async function checkProactiveNotices() {
  try {
    const res = await fetch("/api/proactive/notices?limit=5");
    const data = await res.json();
    const unread = (data.notices || []).filter((n) => n.status === "unread");
    if (unread.length > 0 && elements.proactiveBanner) {
      const top = unread[0];
      // As text, never HTML: a notice can quote an email's subject, and that must not run as code in the app
      const subject = document.createElement("strong");
      subject.textContent = top.subject;
      elements.proactiveBannerText.replaceChildren(subject, document.createTextNode(`: ${top.content.replace(/\n/g, " ")}`));
      elements.proactiveBanner.style.display = "flex";
      elements.proactiveBanner.dataset.noticeId = top.id;
      // One about something they're waiting on is a question, so it can be answered right here
      elements.proactiveBanner.dataset.loopId = top.loop_id || "";
      elements.btnBannerDone.hidden = !top.loop_id;
      elements.btnDismissBanner.textContent = top.loop_id ? "Not yet" : "Got it";
    } else if (elements.proactiveBanner) {
      elements.proactiveBanner.style.display = "none";
    }
  } catch (err) {
    console.error("Failed to fetch proactive notices:", err);
  }
}

// ---------------- TASKS LOGIC (Separate from notes) ----------------

function filterTasks(filter) {
  state.currentTaskFilter = filter;
  document.querySelectorAll(".segment[data-filter]").forEach((s) => {
    const on = s.dataset.filter === filter;
    s.classList.toggle("active", on);
    s.setAttribute("aria-pressed", String(on));
  });
  loadTasks(filter);
  loadUpcoming();
}

function showTaskCount(count) {
  if (count === undefined) return;
  elements.navTaskCount.textContent = count;
  elements.navTaskCount.hidden = !count;
  elements.navTaskCount.setAttribute("aria-label", `${count} to do`);
}

async function refreshTaskCount() {
  try {
    showTaskCount((await (await fetch("/api/tasks?status=pending")).json()).tasks.length);
  } catch (err) {
    console.warn("Couldn't count the to-dos:", err);
  }
}

// When a to-do is due, in words: which group it goes under, and what to say beside it. The AI writes some dates
// itself ("Friday evening"), so anything that isn't a plain date is shown as it is.
const TASK_GROUPS = ["Overdue", "Today", "Tomorrow", "Next 7 days", "Later", "No set day", "Done"];

function whenDue(task, now = new Date()) {
  if (task.status === "completed") return { group: "Done", label: "", order: -task.id };
  const due = String(task.due_date || "").trim();
  const m = due.match(/^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2}))?/);
  if (!m) return { group: "No set day", label: due, order: -task.id };
  const day = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const days = Math.round((day - today) / 86400000);
  const group = days < 0 ? "Overdue" : days === 0 ? "Today" : days === 1 ? "Tomorrow" : days <= 7 ? "Next 7 days" : "Later";
  const time = m[4] && `${m[4]}:${m[5]}` !== "00:00"
    ? new Date(2000, 0, 1, Number(m[4]), Number(m[5])).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : "";
  const date = days === 0 || days === 1 ? "" : day.toLocaleDateString([], {
    weekday: Math.abs(days) <= 7 ? "long" : undefined, month: "short", day: "numeric",
    year: day.getFullYear() === today.getFullYear() || days < 330 && days > 0 ? undefined : "numeric",
  });
  return { group, label: [date, time].filter(Boolean).join(", "), order: day.getTime() + (Number(m[4] || 0) * 60 + Number(m[5] || 0)) * 60000 };
}

const NO_TASKS = {
  pending: ["All clear.", (name) => `Add something above, or tell ${name} in the chat.`],
  completed: ["Nothing ticked off yet.", () => "What you finish shows up here."],
  all: ["All clear.", (name) => `Add something above, or tell ${name} in the chat.`],
};

function taskRow(t, label) {
  const done = t.status === "completed";
  const item = document.createElement("li");
  item.className = `task-item${done ? " completed" : ""}`;
  const priority = !done && t.priority === "high" ? '<span class="priority-high">High priority</span>'
    : !done && t.priority === "low" ? "<span>Low priority</span>" : "";
  const meta = [label && `<span>${escapeHtml(label)}</span>`, priority, t.description && `<span>${escapeHtml(t.description)}</span>`].filter(Boolean).join("");
  item.innerHTML = `
    <input type="checkbox" class="task-checkbox" ${done ? "checked" : ""} data-action="toggle-task" data-task-id="${Number(t.id)}"
      aria-label="Mark '${escapeHtml(t.title)}' as ${done ? "not done" : "done"}">
    <div class="task-body">
      <div class="task-title">${escapeHtml(t.title)}</div>
      ${meta ? `<div class="task-meta">${meta}</div>` : ""}
    </div>
    <button class="btn-icon" type="button" title="Delete" data-action="delete-task" data-task-id="${Number(t.id)}" aria-label="Delete '${escapeHtml(t.title)}'">${icon("trash")}</button>`;
  return item;
}

async function loadTasks(filter = "pending") {
  try {
    const statusParam = filter === "all" ? "" : `?status=${filter}`;
    const res = await fetch(`/api/tasks${statusParam}`);
    const tasks = (await res.json()).tasks || [];
    if (filter === "pending") showTaskCount(tasks.length);
    if (filter !== state.currentTaskFilter) return;               // they've picked another one meanwhile
    elements.tasksContainer.replaceChildren();

    if (!tasks.length) {
      const [words, more] = NO_TASKS[filter];
      elements.tasksContainer.append(emptyState(words, more(state.assistantName)));
      return;
    }

    const groups = Map.groupBy(tasks.map((t) => ({ t, ...whenDue(t) })), (x) => x.group);
    for (const name of TASK_GROUPS) {
      const rows = groups.get(name);
      if (!rows) continue;
      rows.sort((a, b) => a.order - b.order);
      const section = document.createElement("section");
      section.className = `task-group${name === "Overdue" ? " overdue" : ""}`;
      const heading = document.createElement("h2");
      heading.textContent = name;
      const list = document.createElement("ul");
      list.append(...rows.map(({ t, label }) => taskRow(t, label)));
      section.append(heading, list);
      elements.tasksContainer.append(section);
    }
  } catch (err) {
    console.error("Error loading tasks:", err);
  }
}

// Nothing here yet: said in Lite's handwriting, with what to do about it in print
function emptyState(words, more) {
  const box = document.createElement("div");
  box.className = "empty";
  const said = document.createElement("p");
  said.className = "empty-words";
  said.textContent = words;
  const next = document.createElement("p");
  next.textContent = more;
  box.append(said, next);
  return box;
}

async function toggleTask(id, complete) {
  const endpoint = complete ? `/api/tasks/${id}/complete` : `/api/tasks/${id}/reopen`;
  // The gold check gets a moment to be seen before the row moves on
  const seen = new Promise((resolve) => { setTimeout(resolve, 420); });
  await fetch(endpoint, { method: "POST" });
  await seen;
  loadTasks(state.currentTaskFilter);
  if (state.currentTaskFilter !== "pending") refreshTaskCount();
}

async function deleteTask(id) {
  if (!(await askConfirm("Delete this to-do?", { confirmLabel: "Delete" }))) return;
  await fetch(`/api/tasks/${id}`, { method: "DELETE" });
  loadTasks(state.currentTaskFilter);
  if (state.currentTaskFilter !== "pending") refreshTaskCount();
}

// ---------------- REMINDERS & WAITING ON (under the to-dos) ----------------

// "Today, 3:00 PM", "Friday, Jan 2, 9:00 AM"
function whenAt(seconds, now = new Date()) {
  const at = new Date(seconds * 1000);
  const days = Math.round((new Date(at.getFullYear(), at.getMonth(), at.getDate())
    - new Date(now.getFullYear(), now.getMonth(), now.getDate())) / 86400000);
  const day = days === 0 ? "Today" : days === 1 ? "Tomorrow" : days === -1 ? "Yesterday" : at.toLocaleDateString([], {
    weekday: Math.abs(days) <= 7 ? "long" : undefined, month: "short", day: "numeric",
    year: at.getFullYear() === now.getFullYear() || days > 0 && days < 330 ? undefined : "numeric",
  });
  return `${day}, ${at.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}`;
}

// What a date-and-time box wants: this computer's own time, to the minute
function forDateBox(seconds) {
  const at = new Date(seconds * 1000);
  return new Date(at.getTime() - at.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

function quietButton(words, label, press, className = "btn-quiet") {
  const button = document.createElement("button");
  button.type = "button";
  button.className = className;
  button.textContent = words;
  button.setAttribute("aria-label", label);
  button.addEventListener("click", press);
  return button;
}

function binButton(label, press) {
  const button = quietButton("", label, press, "btn-icon");
  button.title = label.split(" '")[0];
  button.innerHTML = icon("trash");
  return button;
}

// Everything in these rows goes in as text: it can quote an email
function upcomingRow(iconName, title, details, buttons) {
  const item = document.createElement("li");
  item.className = "task-item";
  const mark = document.createElement("span");
  mark.className = "task-mark";
  mark.innerHTML = icon(iconName);
  const body = document.createElement("div");
  body.className = "task-body";
  const name = document.createElement("div");
  name.className = "task-title";
  name.textContent = title;
  const meta = document.createElement("div");
  meta.className = "task-meta";
  meta.append(...details.filter(Boolean).map((words) => {
    const span = document.createElement("span");
    span.textContent = words;
    return span;
  }));
  body.append(name, meta);
  item.append(mark, body, ...buttons);
  return item;
}

function reminderRow(r) {
  const row = upcomingRow("bell", r.message, [whenAt(r.trigger_at)], [
    quietButton("Change", `Change '${r.message}'`, () => {
      const form = reminderForm(r, row);
      row.replaceWith(form);
      form.querySelector("input").focus();
    }),
    binButton(`Delete '${r.message}'`, async () => {
      if (!(await askConfirm("Delete this reminder?", { confirmLabel: "Delete" }))) return;
      await fetch(`/api/reminders/${r.id}`, { method: "DELETE" });
      loadUpcoming();
    }),
  ]);
  return row;
}

// Changing one happens where it is, in its own row
function reminderForm(r, row) {
  const item = document.createElement("li");
  item.className = "task-item";
  item.innerHTML = `
    <form class="reminder-form">
      <label for="reminder-words-${Number(r.id)}">Remind me to</label>
      <input type="text" class="form-input" id="reminder-words-${Number(r.id)}" autocomplete="off" required>
      <label for="reminder-when-${Number(r.id)}">When</label>
      <input type="datetime-local" class="form-input" id="reminder-when-${Number(r.id)}" required>
      <p class="reminder-problem" role="alert"></p>
      <div class="reminder-actions">
        <button class="btn-primary" type="submit">Save</button>
        <button class="btn-quiet" type="button">Keep as it was</button>
      </div>
    </form>`;
  const form = item.firstElementChild;
  const [words, when] = form.querySelectorAll("input");
  const was = forDateBox(r.trigger_at);
  words.value = r.message;
  when.value = was;
  const back = () => {
    item.replaceWith(row);
    row.querySelector("button").focus();
  };
  form.querySelector(".btn-quiet").addEventListener("click", back);
  form.addEventListener("keydown", (e) => { if (e.key === "Escape") back(); });
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const change = { message: words.value };
    if (when.value !== was) change.trigger_at = new Date(when.value).getTime() / 1000;      // or its seconds would be lost
    const problem = form.querySelector(".reminder-problem");
    try {
      const res = await fetch(`/api/reminders/${r.id}`, {
        method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(change),
      });
      if (res.ok) return loadUpcoming();
      problem.textContent = (await res.json()).detail;
    } catch (err) {
      console.error("Couldn't change the reminder:", err);
      problem.textContent = "That didn't save. Try again.";
    }
  });
  return item;
}

function loopRow(loop) {
  const found = String(loop.evidence || "").split("\n").filter(Boolean).pop();
  const row = upcomingRow("eye", loop.subject,
    [found ? `Found: ${found}` : loop.details, `Next check: ${whenAt(loop.check_after)}`], [
      quietButton("It's done", `'${loop.subject}' is done`, async () => {
        await fetch(`/api/loops/${loop.id}/done`, { method: "POST" });
        loadUpcoming();
      }, "btn-secondary"),
      binButton(`Delete '${loop.subject}'`, async () => {
        if (!(await askConfirm(`Stop keeping an eye on "${loop.subject}"?`, { confirmLabel: "Stop" }))) return;
        await fetch(`/api/loops/${loop.id}`, { method: "DELETE" });
        loadUpcoming();
      }),
    ]);
  row.classList.add("waiting-item");
  return row;
}

async function loadUpcoming() {
  try {
    const box = elements.upcomingContainer;
    if (state.currentTaskFilter === "completed") return box.replaceChildren();
    const [reminders, loops] = await Promise.all([
      fetch("/api/reminders").then((r) => r.json()).then((d) => d.reminders || []),
      fetch("/api/loops").then((r) => r.json()).then((d) => d.loops || []),
    ]);
    if (state.currentTaskFilter === "completed") return box.replaceChildren();       // they've picked it meanwhile
    box.replaceChildren();
    for (const [name, rows] of [["Reminders", reminders.map(reminderRow)], ["Waiting on", loops.map(loopRow)]]) {
      if (!rows.length) continue;
      const section = document.createElement("section");
      section.className = "task-group";
      const heading = document.createElement("h2");
      heading.textContent = name;
      const list = document.createElement("ul");
      list.append(...rows);
      section.append(heading, list);
      box.append(section);
    }
  } catch (err) {
    console.error("Couldn't load the reminders:", err);
  }
}

// ---------------- INTEGRATIONS HUB ----------------

const CONNECTION_ICONS = { semantic_memory: "memory", google: "calendar", local_files: "folder", proactive: "eye" };

async function loadIntegrations() {
  try {
    const res = await fetch("/api/integrations");
    const data = await res.json();
    elements.integrationsContainer.replaceChildren(...(data.integrations || []).map((intg) => {
      const row = document.createElement("li");
      row.className = "connection";
      const id = escapeHtml(intg.id);
      const google = intg.id === "google";
      const on = google ? intg.status === "Connected" : intg.enabled;
      const control = google
        ? `<button class="btn-secondary" type="button" data-action="open-google-modal">${on ? "Manage" : intg.status === "Sign-in expired" ? "Sign in again" : "Connect"}</button>`
        : `<input type="checkbox" class="switch" role="switch" id="connection-${id}" data-action="toggle-integration" data-intg-id="${id}" ${on ? "checked" : ""}>`;
      row.innerHTML = `
        <span class="connection-icon${on ? " on" : ""}">${icon(CONNECTION_ICONS[intg.id] || "link")}</span>
        <div class="connection-body">
          <h2>${google ? escapeHtml(intg.name) : `<label for="connection-${id}">${escapeHtml(intg.name)}</label>`}</h2>
          <p>${escapeHtml(intg.description)}</p>
          <p class="connection-state${on ? " on" : ""}">${escapeHtml(intg.status)}</p>
        </div>
        ${control}`;
      return row;
    }));
  } catch (err) {
    console.error("Error loading integrations:", err);
  }
}

async function toggleIntegration(name, enable) {
  // This one puts a program on their computer, so it isn't a thing to switch on by accident
  if (name === "semantic_memory" && enable && !(await askConfirm(
    "This installs Ollama, a free program, and a small AI model that runs on this computer. It downloads in the background and you can keep using Lite.",
    { confirmLabel: "Install and turn on" }))) {
    loadIntegrations();
    return;
  }
  try {
    const res = await fetch(`/api/integrations/${name}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled: enable }),
    });
    if (!res.ok) throw new Error(`Lite answered ${res.status}`);
  } catch (err) {
    tell(`That couldn't be changed (${err.message}). Try again.`);
  }
  loadIntegrations();
  checkStatus();
}

// ---------------- UPDATES ----------------

// Is a newer Lite out (server: core/updates.py)? Shows a link at the bottom of the sidebar, and the answer in Settings.
async function checkForUpdates(force = false) {
  const link = document.getElementById("sidebar-update");
  const status = document.getElementById("update-status");
  try {
    const res = await fetch(`/api/updates${force ? "?force=true" : ""}`);
    if (!res.ok) throw new Error(String(res.status));
    const data = await res.json();
    if (link) {
      link.hidden = !data.update_available;
      if (data.update_available) {
        link.href = data.url;
        link.textContent = `Version ${data.latest} is out ↗`;
      }
    }
    if (status) {
      if (data.disabled) status.textContent = "Update checks are off.";
      else if (data.update_available) status.textContent = `Version ${data.latest} is out.`;
      else if (data.checked) status.textContent = "That's the latest.";
      else status.textContent = force ? "Couldn't reach GitHub just now." : "";
    }
  } catch (err) {
    if (status && force) status.textContent = "Couldn't check just now.";
  }
}

// ---------------- CHAT LOGIC ----------------

// What the assistant did to get its answer, in words (the tools: core/tools.py)
const TOOL_WORDS = {
  search_web: "Searched the web",
  get_system_status: "Checked this computer",
  save_note: "Saved a note",
  list_notes: "Looked at your notes",
  remember_fact: "Remembered that",
  set_reminder: "Set a reminder",
  list_reminders: "Looked at your reminders",
  change_reminder: "Changed a reminder",
  cancel_reminder: "Cancelled a reminder",
  add_task: "Added to your to-do list",
  list_tasks: "Looked at your to-do list",
  complete_task: "Ticked off a to-do",
  track_open_loop: "Keeping an eye on it",
  list_open_loops: "Checked what it's keeping an eye on",
  close_open_loop: "Marked it as done",
  get_unread_emails: "Read your unread email",
  search_emails: "Searched your email",
  get_calendar_events: "Checked your calendar",
  search_local_documents: "Searched your files",
  read_local_document: "Read a file",
  list_recent_documents: "Looked at your recent files",
};

function appendMessage(role, text, toolCalls = []) {
  document.getElementById("welcome")?.remove();
  const row = document.createElement("div");
  row.className = `message-row ${role}`;
  if (role === "assistant") row.innerHTML = `<span class="message-avatar">${icon("plane")}</span>`;

  const bubble = document.createElement("div");
  bubble.className = "message-bubble";
  const who = document.createElement("span");
  who.className = "visually-hidden";
  who.textContent = role === "assistant" ? `${state.assistantName}: ` : "You: ";
  bubble.append(who);

  const did = new Set((toolCalls || []).map((tc) => TOOL_WORDS[tc.tool] || `Used ${String(tc.tool).replaceAll("_", " ")}`));
  if (did.size) {
    const line = document.createElement("p");
    line.className = "did";
    line.innerHTML = icon("check");
    line.append([...did].join(", "));
    bubble.append(line);
  }

  const words = document.createElement("div");
  words.className = "words";
  words.innerHTML = parseMarkdown(text);
  bubble.append(words);

  row.append(bubble);
  elements.chatMessages.append(row);
  elements.chatMessages.scrollTop = elements.chatMessages.scrollHeight;
  return bubble;
}

// The agent's answer, with an Allow / Don't card for each tool that waited for the user's OK
function showReply(data) {
  const bubble = appendMessage("assistant", data.reply || "I didn't get an answer that time. Please ask me again.", data.tool_calls_made || []);
  (data.approvals || []).forEach((approval) => bubble.appendChild(approvalCard(approval)));
  if ((data.tool_calls_made || []).some((tc) => tc.tool.includes("task"))) refreshTaskCount();
  // A long answer is read from its start; one that needs an OK shows the buttons
  const area = elements.chatMessages;
  const row = bubble.closest(".message-row");
  const long = row.offsetHeight > area.clientHeight - 24 && !(data.approvals || []).length;
  area.scrollTop = long ? row.offsetTop - area.offsetTop - 16 : area.scrollHeight;
}

// After the chat has read email, files or web pages, searching the web or saving a memory waits for a click here:
// that text could have been written to steer the assistant, and the card shows exactly what would happen.
function approvalCard(approval) {
  const card = document.createElement("div");
  card.className = "approval-card";
  card.setAttribute("role", "group");
  card.setAttribute("aria-label", "Needs your OK");

  const what = document.createElement("p");
  what.className = "approval-what";
  what.textContent = approval.what;

  const why = document.createElement("p");
  why.className = "approval-why";
  const sources = (approval.because || []).join(" and ") || "outside text";
  why.textContent = `I asked for this after reading ${sources}, which could contain text written to steer me. Allow it only if it's what you want.`;

  const actions = document.createElement("div");
  actions.className = "approval-actions";
  const allow = document.createElement("button");
  allow.type = "button";
  allow.className = "btn-primary";
  allow.textContent = "Allow";
  const deny = document.createElement("button");
  deny.type = "button";
  deny.className = "btn-secondary";
  deny.textContent = "Don't";
  actions.append(allow, deny);

  const status = document.createElement("p");
  status.className = "approval-status";
  status.setAttribute("role", "status");

  async function decide(ok) {
    if (state.isSending) return;
    allow.disabled = deny.disabled = true;
    status.textContent = ok ? "Allowed." : "Not allowed.";
    state.isSending = true;
    showTypingIndicator();
    try {
      const res = await fetch(`/api/chat/approvals/${encodeURIComponent(approval.id)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ allow: ok }),
      });
      removeTypingIndicator();
      if (res.status === 404) {
        status.textContent = "This was already answered, or it's too old. Ask again if you still want it.";
        return;
      }
      if (!res.ok) throw new Error(String(res.status));
      showReply(await res.json());
    } catch (err) {
      removeTypingIndicator();
      status.textContent = `That didn't work (${err.message}).`;
      allow.disabled = deny.disabled = false;
    } finally {
      state.isSending = false;
    }
  }
  allow.addEventListener("click", () => decide(true));
  deny.addEventListener("click", () => decide(false));

  card.append(what, why, actions, status);
  return card;
}

// The plane circles while it works on the answer
function showTypingIndicator() {
  const row = document.createElement("div");
  row.className = "message-row assistant thinking";
  row.id = "typing-row";
  row.innerHTML = `
    <span class="message-avatar"><span class="orbit">${icon("plane")}</span></span>
    <div class="message-bubble">${escapeHtml(state.assistantName)} is on it</div>`;
  elements.chatMessages.append(row);
  elements.chatMessages.scrollTop = elements.chatMessages.scrollHeight;
}

function removeTypingIndicator() {
  const typing = document.getElementById("typing-row");
  if (typing) typing.remove();
}

async function loadMessages() {
  try {
    const res = await fetch("/api/messages?limit=30");
    const data = await res.json();
    if (!data.messages || data.messages.length === 0) {
      showWelcome();
      return 0;
    }
    elements.chatMessages.replaceChildren();

    data.messages.forEach((msg) => {
      appendMessage(msg.role, msg.content);
    });
    return data.messages.length;
  } catch (err) {
    console.error("Error loading messages:", err);
  }
}

// The chat textarea grows to its content. CSS field-sizing: content does this natively
// (form-fields-automatically-fit-contents guide); this JS is only a fallback for older
// WebView2 builds, guarded by the feature query — that is the rule's dropWhen, so the
// legacy scan does not flag it.
function autogrowChatInput() {
  if (typeof CSS !== "undefined" && CSS.supports && CSS.supports("field-sizing", "content")) return;
  const input = elements.chatInput;
  if (!input) return;
  input.style.height = "auto";
  input.style.height = Math.min(input.scrollHeight, 180) + "px";
}

async function sendMessage(text) {
  text = (text || elements.chatInput.value).trim();
  if (!text || state.isSending) return;

  elements.chatInput.value = "";
  // The textarea collapses back to one line when cleared (field-sizing does it natively;
  // autogrowChatInput is the fallback for older WebView2 builds).
  autogrowChatInput();
  state.isSending = true;
  elements.btnSendChat.classList.add("sent");             // the plane takes off, and the next one rolls in
  setTimeout(() => elements.btnSendChat.classList.remove("sent"), 700);
  appendMessage("user", text);
  showTypingIndicator();

  try {
    const res = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: text, source: "desktop" }),
    });
    // A server error comes back as a plain-text page, not JSON: say so instead of a JSON parse error
    if (!res.ok) throw new Error(`Lite answered ${res.status}. The details are in lite.log`);
    const data = await res.json();
    removeTypingIndicator();
    showReply(data);
  } catch (err) {
    removeTypingIndicator();
    appendMessage("assistant", `I couldn't answer that: ${err.message}. Please try again.`);
  } finally {
    state.isSending = false;
  }
}

// ---------------- PAIRING INFO ----------------

// Disconnect all phones: a new pairing code, so every phone (a lost one too) has to scan again
async function resetPhones() {
  const status = document.getElementById("reset-phones-status");
  if (!(await askConfirm("Disconnect all phones? Each phone you still use will need to scan the new code.", { confirmLabel: "Disconnect phones" }))) return;
  try {
    const res = await fetch("/api/pair/reset", { method: "POST" });
    if (!res.ok) throw new Error(String(res.status));
    await loadPairingInfo();
    if (status) status.textContent = "Done. Every phone is disconnected; the code above is new.";
  } catch (err) {
    if (status) status.textContent = "That didn't work. It can only be done on the computer Lite runs on.";
  }
}

// Phone access on or off (on makes Windows ask about the network, the first time)
async function setPhoneAccess(enabled) {
  if (!enabled && !(await askConfirm("Turn off phone access? Your phone won't reach your assistant until you turn it back on.", { confirmLabel: "Turn off" }))) return;
  try {
    await fetch("/api/phone_access", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ enabled }),
    });
  } catch (err) {
    console.error("Couldn't change phone access:", err);
  }
  setTimeout(loadPairingInfo, 600);       // the phones' door takes a moment to open
}

document.addEventListener("DOMContentLoaded", () => {
  const btn = document.getElementById("btn-reset-phones");
  if (btn) btn.addEventListener("click", resetPhones);
  const on = document.getElementById("btn-phone-on");
  if (on) on.addEventListener("click", () => setPhoneAccess(true));
  const off = document.getElementById("btn-phone-off");
  if (off) off.addEventListener("click", () => setPhoneAccess(false));
});

async function loadPairingInfo() {
  try {
    const res = await fetch("/api/pair");
    const data = await res.json();
    // Phone access off: show what turning it on means instead of a code
    const on = data.enabled !== false;
    const show = (id, visible) => {
      const el = document.getElementById(id);
      if (el) el.style.display = visible ? "" : "none";
    };
    show("phone-off-view", !on);
    show("phone-on-qr", on);
    show("phone-on-steps", on);
    show("phone-on-reset", on);
    show("phone-anywhere-hint", on && !data.anywhere);
    if (!on) return;
    if (elements.phoneQrImg) elements.phoneQrImg.src = data.qr_image;
    if (elements.phoneUrlText) elements.phoneUrlText.textContent = data.url;
    // With Tailscale on, the code works anywhere the phone has Tailscale on; without it, only on the same Wi-Fi
    const say = (id, text) => {
      const el = document.getElementById(id);
      if (el) el.textContent = text;
    };
    if (data.anywhere) {
      say("phone-intro", `Talk to ${state.assistantName} from your phone, at home or away. It goes through Tailscale, privately.`);
      say("phone-step1-title", "Turn on Tailscale");
      say("phone-step1-text", "Open the Tailscale app on your phone and make sure it's on, signed in with the same account as this computer.");
    } else {
      say("phone-intro", `Talk to ${state.assistantName} from your phone, over your home Wi-Fi. There's no app to install.`);
      say("phone-step1-title", "Use the same Wi-Fi");
      say("phone-step1-text", "Your phone and this computer need to be on the same Wi-Fi.");
    }
  } catch (err) {
    console.error("Error loading pairing info:", err);
  }
}

// ---------------- MEMORIES & NOTES ----------------

async function loadMemoriesAndNotes() {
  try {
    const memories = (await (await fetch("/api/memories")).json()).memories || [];
    elements.memoriesGrid.replaceChildren(...memories.map((m) => {
      const row = document.createElement("li");
      row.className = "fact";
      row.innerHTML = `
        <span class="fact-words">${escapeHtml(m.fact)}</span>
        <span class="fact-kind">${escapeHtml(m.category || "general")}</span>
        <button class="btn-icon" type="button" title="Forget this" data-action="delete-memory" data-memory-id="${Number(m.id)}" aria-label="Forget: ${escapeHtml(m.fact)}">${icon("trash")}</button>`;
      return row;
    }));
    if (!memories.length) {
      const row = document.createElement("li");
      row.append(emptyState("We've only just met.", `Tell ${state.assistantName} things like "I have a dog named Biscuit" and it remembers.`));
      elements.memoriesGrid.append(row);
    }
  } catch (err) {
    console.error("Error loading memories:", err);
  }

  try {
    const notes = (await (await fetch("/api/notes")).json()).notes || [];
    elements.notesGrid.replaceChildren(...notes.map((n) => {
      const card = document.createElement("article");
      card.className = "note";
      card.innerHTML = `
        <header>
          <h3>${escapeHtml(n.title)}</h3>
          <button class="btn-icon" type="button" title="Delete" data-action="delete-note" data-note-id="${Number(n.id)}" aria-label="Delete the note '${escapeHtml(n.title)}'">${icon("trash")}</button>
        </header>
        <div class="words">${parseMarkdown(n.content)}</div>`;
      return card;
    }));
    if (!notes.length) {
      elements.notesGrid.append(emptyState("A clean page.", `Press New note, or ask ${state.assistantName} to write one down.`));
    }
  } catch (err) {
    console.error("Error loading notes:", err);
  }
}

async function deleteMemory(id) {
  if (!(await askConfirm(`Should ${state.assistantName} forget this?`, { confirmLabel: "Forget it" }))) return;
  await fetch(`/api/memories/${id}`, { method: "DELETE" });
  loadMemoriesAndNotes();
}

async function deleteNote(id) {
  if (!(await askConfirm("Delete this note?", { confirmLabel: "Delete" }))) return;
  await fetch(`/api/notes/${id}`, { method: "DELETE" });
  loadMemoriesAndNotes();
}

// ---------------- KEY VALIDATION ----------------

async function testApiKey(provider, key, msgEl, btnEl) {
  if (!key.trim()) {
    msgEl.className = "key-validation-msg error";
    msgEl.textContent = "Paste a key first.";
    return false;
  }

  const originalText = btnEl.textContent;
  btnEl.textContent = "Testing…";
  btnEl.disabled = true;
  msgEl.className = "key-validation-msg";
  msgEl.textContent = "Trying it…";

  try {
    const res = await fetch("/api/onboarding/test_key", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ provider, key: key.trim() }),
    });
    const data = await res.json();

    if (data.valid) {
      msgEl.className = "key-validation-msg success";
      msgEl.textContent = "It works. Press Save to use it.";
      return true;
    } else {
      msgEl.className = "key-validation-msg error";
      msgEl.textContent = data.error || "That key didn't work.";
      return false;
    }
  } catch (err) {
    msgEl.className = "key-validation-msg error";
    msgEl.textContent = `Couldn't test it: ${err.message}`;
    return false;
  } finally {
    btnEl.textContent = originalText;
    btnEl.disabled = false;
  }
}

// ---------------- EVENT LISTENERS ----------------

function setupEventListeners() {
  // Navigation tabs
  const navPlane = document.getElementById("nav-plane");
  navPlane.addEventListener("click", () => { closeSidebarDrawer(); meetPlane(); });
  planeTour().then(({ available }) => { navPlane.hidden = !available; });
  document.querySelectorAll(".nav-item[data-tab]").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  // Sidebar drawer (narrow screens): menu button, scrim, and Esc close it.
  if (elements.btnMenu) {
    elements.btnMenu.addEventListener("click", toggleSidebarDrawer);
  }
  if (elements.sidebarScrim) {
    elements.sidebarScrim.addEventListener("click", closeSidebarDrawer);
  }
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeSidebarDrawer();
  });

  // The status line leads to where it can be changed: straight to the key box when there isn't one yet
  elements.statusIndicator.addEventListener("click", () => {
    switchTab("tab-settings");
    if (elements.statusIndicator.dataset.state === "needs-key") elements.settingGeminiKey.focus();
  });

  // Dismiss proactive banner
  if (elements.btnDismissBanner) {
    elements.btnDismissBanner.addEventListener("click", async () => {
      const nid = elements.proactiveBanner.dataset.noticeId;
      if (nid) {
        await fetch(`/api/proactive/notices/${nid}/read`, { method: "POST" });
      }
      elements.proactiveBanner.style.display = "none";
      checkProactiveNotices();
    });
  }
  elements.btnBannerDone.addEventListener("click", async () => {
    await fetch(`/api/loops/${elements.proactiveBanner.dataset.loopId}/done`, { method: "POST" });
    elements.proactiveBanner.style.display = "none";
    checkProactiveNotices();
  });

  // Add a to-do (a <form>, so Enter adds it too)
  elements.addTaskForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const title = elements.newTaskTitle.value.trim();
    if (!title) {
      elements.newTaskTitle.focus();
      return;
    }
    await fetch("/api/tasks", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title, priority: elements.newTaskPriority.value || "medium", due_date: elements.newTaskDue.value || "" }),
    });
    elements.addTaskForm.reset();
    elements.newTaskTitle.focus();
    if (state.currentTaskFilter === "completed") filterTasks("pending");       // where the new one is
    else loadTasks(state.currentTaskFilter);
    refreshTaskCount();
  });

  // Clear chat
  if (elements.btnClearChat) {
    elements.btnClearChat.addEventListener("click", async () => {
      if (!(await askConfirm("Clear this chat? Your to-dos, notes and memories stay.", { confirmLabel: "Clear chat" }))) return;
      await fetch("/api/messages", { method: "DELETE" });
      showWelcome();
    });
  }

  // Ideas: pressing one asks it
  const ideas = document.getElementById("ideas");
  ideas.addEventListener("click", (e) => {
    const idea = e.target.closest("[data-prompt]");
    if (!idea) return;
    ideas.hidePopover();
    sendMessage(idea.dataset.prompt);
  });

  // The composer is a real <form> (forms guide): the submit button is type="submit",
  // so Enter submits and the form's submit event is the single send path. The textarea
  // grows to its content via CSS field-sizing: content; autogrowChatInput (top level)
  // is only a fallback for older WebView2 builds.
  if (elements.chatForm) {
    elements.chatForm.addEventListener("submit", (e) => {
      e.preventDefault();
      sendMessage();
    });
  }
  if (elements.chatInput) {
    elements.chatInput.addEventListener("input", autogrowChatInput);
    elements.chatInput.addEventListener("keydown", (e) => {
      // IME-safe Enter (ime-safe-enter-submit guide): an IME keystroke has keyCode 229
      // while it is composing, and the browser lets Enter through before isComposing
      // becomes true, so check both. Shift+Enter is a newline, not a send.
      if (e.key === "Enter" && !e.shiftKey) {
        if (e.isComposing || e.keyCode === 229) return;
        e.preventDefault();
        if (elements.chatForm) elements.chatForm.requestSubmit();
        else sendMessage();
      }
    });
  }

  // Test Key - Settings
  elements.btnTestGeminiSettings.addEventListener("click", () => {
    testApiKey("gemini", elements.settingGeminiKey.value, elements.msgGeminiSettings, elements.btnTestGeminiSettings);
  });
  elements.btnTestGroqSettings.addEventListener("click", () => {
    testApiKey("groq", elements.settingGroqKey.value, elements.msgGroqSettings, elements.btnTestGroqSettings);
  });

  document.getElementById("btn-check-updates")?.addEventListener("click", () => checkForUpdates(true));

  // Restore: pick the .zip, confirm (it replaces what's here; the server keeps a copy of it), upload
  const restoreFile = document.getElementById("restore-file");
  document.getElementById("btn-restore")?.addEventListener("click", () => restoreFile?.click());
  restoreFile?.addEventListener("change", async () => {
    const file = restoreFile.files[0];
    restoreFile.value = "";                       // picking the same file again still fires "change"
    if (!file) return;
    const status = document.getElementById("backup-status");
    const ok = await askConfirm(
      `Restore from ${file.name}? Your chats, memories, notes and tasks will be replaced by the ones in the backup. ` +
      "A copy of what's here now is kept, in case it's the wrong file.",
      { confirmLabel: "Restore" });
    if (!ok) return;
    status.textContent = "Restoring…";
    try {
      const form = new FormData();
      form.append("file", file);
      const res = await fetch("/api/backup/restore", { method: "POST", body: form });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `the server answered ${res.status}`);
      const when = data.created ? ` from ${new Date(data.created).toLocaleString()}` : "";
      status.textContent = `Restored the backup${when}. Add your API keys again if this is a new computer.`;
      await checkStatus();
      await loadMessages();
    } catch (err) {
      status.textContent = `Couldn't restore it: ${err.message}`;
    }
  });

  // Settings: any change brings up the Save bar
  for (const kind of ["input", "change"]) {
    elements.tabSettings.addEventListener(kind, (e) => {
      if (e.target !== restoreFile) settingsChanged(true);
    });
  }
  elements.btnUndoSettings.addEventListener("click", () => {
    elements.settingGeminiKey.value = "";
    elements.settingGroqKey.value = "";
    elements.msgGeminiSettings.textContent = elements.msgGroqSettings.textContent = "";
    settingsChanged(false);
    checkStatus();
  });

  document.getElementById("setting-aloud").addEventListener("change", (e) => {
    document.getElementById("aloud-options").hidden = !e.target.checked;
  });
  document.getElementById("btn-try-voice").addEventListener("click", () => hearVoice(chosenVoice()));

  // Save Settings
  elements.btnSaveSettings.addEventListener("click", async () => {
    const userName = elements.settingUserName.value.trim() || "Friend";
    const assistantName = elements.settingAssistantName.value.trim() || "Nova";
    const geminiKey = elements.settingGeminiKey.value.trim();
    const groqKey = elements.settingGroqKey.value.trim();
    const minimizeToTray = elements.settingMinimizeToTray ? elements.settingMinimizeToTray.checked : true;
    const pointMeEnabled = elements.settingPointMe ? elements.settingPointMe.checked : true;
    const checkUpdatesEl = document.getElementById("setting-check-updates");
    const planeButtonEl = document.getElementById("setting-plane-button");

    const settings = {
      user_name: userName,
      assistant_name: assistantName,
      minimize_to_tray: minimizeToTray,
      check_for_updates: checkUpdatesEl ? checkUpdatesEl.checked : true,
      // the "Where is...?" switch, and the plane at the edge of the screen
      point_me: {
        enabled: pointMeEnabled, button: planeButtonEl ? planeButtonEl.checked : true,
        aloud: document.getElementById("setting-aloud").checked, ...chosenVoice(),
      },
    };
    // The key boxes start empty (the keys are never sent to the page), so a box left empty means "keep my key"
    if (geminiKey) settings.gemini_api_key = geminiKey;
    if (groqKey) settings.groq_api_key = groqKey;

    try {
      const res = await fetch("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(settings),
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.detail || `the server answered ${res.status}`);
      }
      elements.settingGeminiKey.value = "";
      elements.settingGroqKey.value = "";
      elements.msgGeminiSettings.textContent = elements.msgGroqSettings.textContent = "";
      settingsSaved();
      await checkStatus();
      checkForUpdates();
    } catch (err) {
      tell(`Your changes couldn't be saved: ${err.message}`);
    }
  });

  // Quit Application Handler
  async function quitApplication() {
    if (!(await askConfirm("Quit Lite? Reminders, on-screen help and your phone stop working until you open it again.", { confirmLabel: "Quit Lite" }))) return;
    try {
      await fetch("/api/shutdown", { method: "POST" });
    } catch (e) {
      // Ignored if socket drops immediately
    }
    const bye = emptyState("See you soon.", "Lite has stopped. You can close this window.");
    bye.classList.add("goodbye");
    document.body.replaceChildren(bye);
    setTimeout(() => {
      window.close();
    }, 1200);
  }

  if (elements.btnQuitApp) {
    elements.btnQuitApp.addEventListener("click", quitApplication);
  }

  // Which to-dos to show (To do / Done / All)
  document.querySelectorAll(".segment[data-filter]").forEach((segment) => {
    segment.addEventListener("click", () => filterTasks(segment.dataset.filter));
  });

  // Tasks list: one delegated listener for the toggle checkbox and the delete button
  // (the rows are re-rendered on every load, so per-row listeners would be lost).
  if (elements.tasksContainer) {
    elements.tasksContainer.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-action='delete-task']");
      if (btn) deleteTask(Number(btn.dataset.taskId));
    });
    elements.tasksContainer.addEventListener("change", (e) => {
      const cb = e.target.closest("[data-action='toggle-task']");
      if (cb) toggleTask(Number(cb.dataset.taskId), cb.checked);
    });
  }

  // Connections: one delegated listener for the switches, one for Google's button
  elements.integrationsContainer.addEventListener("change", (e) => {
    if (e.target.dataset.action === "toggle-integration") toggleIntegration(e.target.dataset.intgId, e.target.checked);
  });
  elements.integrationsContainer.addEventListener("click", (e) => {
    if (e.target.closest("[data-action='open-google-modal']")) openGoogleModal();
  });

  // Memory & Notes grids: one delegated listener per grid for the delete button.
  if (elements.memoriesGrid) {
    elements.memoriesGrid.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-action='delete-memory']");
      if (btn) deleteMemory(Number(btn.dataset.memoryId));
    });
  }
  if (elements.notesGrid) {
    elements.notesGrid.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-action='delete-note']");
      if (btn) deleteNote(Number(btn.dataset.noteId));
    });
  }

  // Google Workspace modal: its own buttons, plus one delegated listener for the
  // walkthrough images, copy buttons, and the
  // Disconnect button in the status banner (all rendered or re-rendered dynamically).
  if (elements.googleModal) {
    // Refresh the integrations list and status whenever the dialog closes, however
    // it closed (button, Esc, or clicking outside).
    elements.googleModal.addEventListener("close", () => {
      loadIntegrations();
      checkStatus();
    });
  }
  if (elements.btnCloseGoogleModal) {
    elements.btnCloseGoogleModal.addEventListener("click", closeGoogleModal);
  }
  if (elements.btnGoogleSigninBuiltin) {
    elements.btnGoogleSigninBuiltin.addEventListener("click", startGoogleOAuth);
  }
  if (elements.btnGoogleSigninCustom) {
    elements.btnGoogleSigninCustom.addEventListener("click", startGoogleOAuth);
  }
  if (elements.btnSaveGoogleCreds) {
    elements.btnSaveGoogleCreds.addEventListener("click", saveGoogleCredentials);
  }
  if (elements.googleCredFileInput) {
    elements.googleCredFileInput.addEventListener("change", handleGoogleCredUpload);
  }
  if (elements.googleModal) {
    elements.googleModal.addEventListener("click", (e) => {
      const img = e.target.closest(".walkthrough-img");
      if (img) {
        openLightbox(img.src);
        return;
      }
      const copyBtn = e.target.closest("[data-copy]");
      if (copyBtn) {
        copyToClipboard(copyBtn);
        return;
      }
      const disconnectBtn = e.target.closest("[data-action='disconnect-google']");
      if (disconnectBtn) disconnectGoogle();
    });
  }

  // Image lightbox: clicking the image closes it (the backdrop click is already
  // handled by the dialog's closedby="any"; Esc also closes it).
  if (elements.lightbox) {
    elements.lightbox.addEventListener("click", (e) => {
      if (e.target === elements.lightboxImg) closeLightbox();
    });
  }

  setupReport();

  // New note
  const noteDialog = document.getElementById("note-dialog");
  const noteForm = document.getElementById("note-form");
  const noteError = document.getElementById("note-error");
  elements.btnAddNoteModal.addEventListener("click", () => {
    noteForm.reset();
    noteError.textContent = "";
    noteDialog.showModal();
  });
  document.getElementById("note-cancel").addEventListener("click", () => noteDialog.close());
  noteForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const title = document.getElementById("note-title").value.trim();
    const content = document.getElementById("note-content").value.trim();
    if (!title || !content) {
      noteError.textContent = "A note needs a title and some words.";
      return;
    }
    try {
      const res = await fetch("/api/notes", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title, content }),
      });
      if (!res.ok) throw new Error(`Lite answered ${res.status}`);
      noteDialog.close();
      loadMemoriesAndNotes();
    } catch (err) {
      noteError.textContent = `It couldn't be saved (${err.message}). Your words are still here; try again.`;
    }
  });
}

// ---------------- TELL THE MAKER ----------------

// Also called by run.py, from the button on a lesson that got stuck
async function openReport() {
  const dialog = document.getElementById("report-dialog");
  const text = document.getElementById("report-text");
  if (dialog.open) return;
  reportSent(false);
  document.getElementById("report-status").textContent = "";
  try {
    const report = await (await fetch("/api/report")).json();
    state.reportTo = report.to;
    text.value = report.text;
  } catch (err) {
    return tell(`That couldn't be opened: ${err.message}`);
  }
  state.reportNumber = crypto.randomUUID();       // the same for every try, so one report never arrives twice
  dialog.showModal();
  // Straight to the empty line under "in my own words"
  const at = text.value.indexOf("\n") + 1;
  text.focus();
  text.setSelectionRange(at, at);
}

// Once it has gone there's nothing left to press but Close
function reportSent(sent) {
  document.getElementById("report-fields").hidden = sent;
  document.getElementById("report-actions").hidden = sent;
  document.getElementById("report-done").hidden = !sent;
}

function postReport(path) {
  return fetch(path, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      text: document.getElementById("report-text").value,
      reply: document.getElementById("report-reply").value.trim(),
      number: state.reportNumber,
    }),
  }).then((res) => (res.ok ? res.json() : Promise.reject(new Error(`Lite answered ${res.status}`))));
}

async function reportByEmail() {
  const status = document.getElementById("report-status");
  const opened = await postReport("/api/report/email").then((r) => r.opened, () => false);
  if (opened) {
    status.textContent = `Now press Send in your email. Didn't it open? Send your words to ${state.reportTo}`;
    return;
  }
  try {
    await navigator.clipboard.writeText(document.getElementById("report-text").value);
    status.textContent = `Your words are copied. Paste them into an email to ${state.reportTo}`;
  } catch (err) {
    status.textContent = `Copy the words above into an email to ${state.reportTo}`;
  }
}

function setupReport() {
  const dialog = document.getElementById("report-dialog");
  const status = document.getElementById("report-status");
  const send = document.getElementById("report-send");
  document.getElementById("btn-tell").addEventListener("click", openReport);
  document.getElementById("report-cancel").addEventListener("click", () => dialog.close());
  document.getElementById("report-close").addEventListener("click", () => dialog.close());
  document.getElementById("report-email").addEventListener("click", reportByEmail);
  document.getElementById("report-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    send.disabled = true;
    status.textContent = "Sending…";
    try {
      const { sent, problem } = await postReport("/api/report");
      reportSent(sent);
      const answer = document.getElementById("report-reply").value.trim() ? " I'll write back if I can." : "";
      status.textContent = sent ? `Sent. Thank you! This is how Lite gets better.${answer}` : problem;
      if (sent) document.getElementById("report-close").focus();
    } catch (err) {
      status.textContent = `It couldn't be sent (${err.message}). Your words are still here.`;
    } finally {
      send.disabled = false;
    }
  });
}

// ---------------- LIGHTBOX ----------------

function openLightbox(src) {
  const lb = elements.lightbox || document.getElementById("image-lightbox");
  const img = elements.lightboxImg || document.getElementById("lightbox-img");
  if (lb && img) {
    img.src = src;
    if (!lb.open) lb.showModal();
  }
}

function closeLightbox() {
  const lb = elements.lightbox || document.getElementById("image-lightbox");
  if (lb && lb.open) lb.close();
}

// ---------------- GOOGLE WORKSPACE MODAL & FLOW ----------------

async function openGoogleModal() {
  const modal = elements.googleModal || document.getElementById("google-modal");
  if (!modal) return;
  if (!modal.open) modal.showModal();
  await refreshGoogleModalState();
}

function closeGoogleModal() {
  const modal = elements.googleModal || document.getElementById("google-modal");
  if (modal && modal.open) modal.close();
  // The refresh (loadIntegrations + checkStatus) lives on the dialog's "close" event,
  // so it runs exactly once no matter how the dialog closed (button, Esc, or backdrop).
}

async function refreshGoogleModalState() {
  try {
    const res = await fetch("/api/google/status");
    const data = await res.json();

    const banner = document.getElementById("google-status-banner");
    const builtinView = document.getElementById("google-builtin-view");
    const customView = document.getElementById("google-custom-view");
    const inputClientId = document.getElementById("google-input-client-id");

    if (banner) {
      if (data.connected) {
        banner.innerHTML = `
          <div class="state-line good">
            <p><strong>Connected.</strong> Lite can read your Gmail and Calendar.</p>
            <button class="btn-secondary btn-danger" type="button" data-action="disconnect-google">Disconnect</button>
          </div>`;
      } else if (data.expired) {
        // Google refused to renew the sign-in: 7 days is the limit while the Cloud project is still in Testing
        banner.innerHTML = `
          <div class="state-line warn">
            <p><strong>Your Google sign-in ran out.</strong> Sign in again below. If that happens every week, your Google Cloud project is still in Testing: open
            <a href="https://console.cloud.google.com/auth/audience" target="_blank" rel="noopener noreferrer">Audience</a> and click <strong>Publish app</strong> first.</p>
          </div>`;
      } else {
        banner.replaceChildren();
      }
    }

    if (data.is_builtin) {
      if (builtinView) builtinView.style.display = "block";
      if (customView) customView.style.display = "none";
    } else {
      if (builtinView) builtinView.style.display = "none";
      if (customView) customView.style.display = "block";
      if (inputClientId && data.client_id_preview && !inputClientId.value) {
        inputClientId.placeholder = `Configured: ${data.client_id_preview}`;
      }
    }
  } catch (err) {
    console.error("Error fetching Google status:", err);
  }
}

async function copyToClipboard(button) {
  try {
    await navigator.clipboard.writeText(button.dataset.copy);
    button.textContent = "Copied";
    setTimeout(() => { button.textContent = "Copy"; }, 1600);
  } catch {
    tell(`Copy this yourself:\n${button.dataset.copy}`);
  }
}

async function saveGoogleCredentials() {
  const clientId = (document.getElementById("google-input-client-id").value || "").trim();
  const clientSecret = (document.getElementById("google-input-client-secret").value || "").trim();
  const feedback = document.getElementById("google-cred-feedback");

  if (!clientId) {
    if (feedback) {
      feedback.className = "key-validation-msg error";
      feedback.textContent = "Paste your Client ID first.";
    }
    return;
  }

  try {
    const res = await fetch("/api/google/client_credentials", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ client_id: clientId, client_secret: clientSecret }),
    });
    const data = await res.json();
    if (feedback) {
      feedback.className = "key-validation-msg success";
      feedback.textContent = "Saved. Now press Sign in with Google.";
    }
    await refreshGoogleModalState();
  } catch (err) {
    if (feedback) {
      feedback.className = "key-validation-msg error";
      feedback.textContent = `That couldn't be saved: ${err.message}`;
    }
  }
};

function handleGoogleCredUpload(event) {
  const file = event.target.files && event.target.files[0];
  if (!file) return;

  const reader = new FileReader();
  reader.onload = async (e) => {
    const content = e.target.result;
    const feedback = document.getElementById("google-cred-feedback");
    try {
      const res = await fetch("/api/google/upload_credentials", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content }),
      });
      const data = await res.json();
      if (data.client_id) {
        document.getElementById("google-input-client-id").value = data.client_id;
        if (feedback) {
          feedback.className = "key-validation-msg success";
          feedback.textContent = "Got it. Now press Sign in with Google.";
        }
        await refreshGoogleModalState();
      }
    } catch (err) {
      if (feedback) {
        feedback.className = "key-validation-msg error";
        feedback.textContent = `That file didn't work: ${err.message}`;
      }
    }
  };
  reader.readAsText(file);
};

async function startGoogleOAuth() {
  const feedback = document.getElementById("google-cred-feedback");
  try {
    const res = await fetch("/api/google/auth_url");
    const data = await res.json();
    if (!res.ok) {
      if (feedback) {
        feedback.className = "key-validation-msg error";
        feedback.textContent = data.detail || "Save your Client ID first.";
      } else {
        tell(data.detail || "Save your Client ID first.");
      }
      return;
    }

    // Open OAuth in popup window
    const popup = window.open(data.auth_url, "GoogleOAuth", "width=600,height=750,menubar=no,toolbar=no");
    if (!popup) {
      window.location.href = data.auth_url;
      return;
    }

    // Poll status while popup is active
    const pollInterval = setInterval(async () => {
      try {
        const sRes = await fetch("/api/google/status");
        const sData = await sRes.json();
        if (sData.connected) {
          clearInterval(pollInterval);
          if (popup && !popup.closed) popup.close();
          await refreshGoogleModalState();
          loadIntegrations();
          checkStatus();
        }
      } catch (e) {}
    }, 2000);

  } catch (err) {
    tell(`Could not start Google sign in: ${err.message}`);
  }
};

async function disconnectGoogle() {
  if (!(await askConfirm("Disconnect Gmail and Google Calendar?", { confirmLabel: "Disconnect" }))) return;
  try {
    await fetch("/api/google/disconnect", { method: "POST" });
    await refreshGoogleModalState();
    loadIntegrations();
    checkStatus();
  } catch (err) {
    tell(`Error disconnecting: ${err.message}`);
  }
};

// The Google sign-in popup comes back to Lite's own address and says so with postMessage. Only a message from this
// same origin counts: any other window (a site opened from a link, say) can post here too.
function isFromThisOrigin(event) {
  try {
    if ("Origin" in globalThis) {
      let sender;
      try {
        sender = Origin.from(event);
      } catch {
        sender = Origin.from(event.origin);      // a synthetic MessageEvent carries only the origin string
      }
      return sender.isSameOrigin(Origin.from(self));
    }
    // Without the Origin API: compare serialized origins, never letting two opaque "null" origins match
    return event.origin !== "null" && new URL(event.origin).origin === self.location.origin;
  } catch {
    return false;                                // an invalid or opaque origin is never this one
  }
}

// Global OAuth callback message listener
window.addEventListener("message", async (event) => {
  if (!isFromThisOrigin(event)) return;
  if (event.data && event.data.type === "google_connected") {
    await refreshGoogleModalState();
    loadIntegrations();
    checkStatus();
  }
});

// Start application on DOMContentLoaded
document.addEventListener("DOMContentLoaded", init);
