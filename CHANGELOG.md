# Changelog

All notable changes to AlwaysOnAgent Lite are recorded here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.3.0] - 2026-12-30

### Added

- Told what to do, Lite does it; asked how, it teaches it. New things it does when told: make a folder, copy, paste, undo,
  print (up to the print window), scroll, zoom, browser tabs, volume and mute, screenshots, put a window away or fill the
  screen with it, reminders and to-dos, and looking something up on the web.
- Your own words. When the plain words don't settle what's meant, the AI picks which of the things Lite can do it is.
  What it comes to has to be real: an app that's on the computer, a site Lite knows. Anything Lite can't do itself, it
  shows you how to do.
- Quick questions get an answer (*how many cups in a quart?*). The time and the day come from the computer's own clock.
  Anything that changes, like the weather, is looked up, never made up.
- A note says how it went when nothing on the screen shows it: *I'll remind you tomorrow at 10:00 AM*.

### Changed

- What you type in the question bar goes to the AI you chose when the plain words don't settle it, with the sort of
  window you're in ("a web browser"), never its title.
- The opening animation and the installer are made from open source parts only, and the installer is smaller.

### Fixed

- "Open a notepad" looked for an app called "a notepad", and then for a website.
- What Lite said after doing something was never seen, not even that it didn't work.
- "Press page down", "press page up" and "press backspace" did nothing.
- Installing over an older version left some of its files behind, which could stop Lite from opening. They're cleared first
  now. What you've saved is kept somewhere else and isn't touched.

## [1.2.0] - 2026-12-30

### Added

- 30 lessons Lite knows from the first day (Windows 11 in English): bigger words, getting the sound back, Wi-Fi, printing,
  screenshots, copy and paste, getting back a deleted file and more. They're quick, they work when the free AI is busy,
  and they work before there's an AI key. Ask in your own words (*the text is too small*). When a button isn't where the
  lesson expects, the AI takes over; with no key, Lite says the step in words.
- Lite can read each step aloud, with the voices that come with Windows: free, and the words stay on your computer.
  Setup asks once, and Settings > On-screen help has the voice and how fast it talks.
- Buttons under a lesson's note, for when a step goes wrong: *I don't see it* says where to look, then finds another
  way there; *Go back* leads to the step before; *That's not right* never suggests that again. The loudspeaker reads the
  step out. When Lite is stuck, it offers to try another way.
- *Tell the maker*, in Settings and on a lesson that got stuck: a short report of what was asked, where it stopped, and
  the versions of Lite and Windows. You read it, change it, and press Send it. Nothing goes until you do, and your name
  isn't on it. Add your email address if you'd like an answer, or send it from your own email instead.

### Changed

- The last note of a lesson stays as long as it takes to read. It went after 5 seconds, however much it said.

### Fixed

- Lessons in File Explorer lost sight of most of the window after the first step, so they fell back on the AI, were slow,
  or ended early.
- *Open the personalization in settings* opens that page. It was looked up on the web.
- Windows turned "Do not disturb" on during a lesson, because Lite's dimmed background covered the whole screen, as a
  film does.

## [1.1.0] - 2026-12-29

The first public release.

### Added

- "How do I…?" lessons on Windows: ask the Ctrl + Alt + Space bar *how do I change my wallpaper?* and the plane circles
  each thing to click, one at a time, with a note beside it and the rest of the screen dimmed. You do the clicking; it
  follows what's really on your screen, wrong turns included, and makes small windows fill the screen. It opens
  apps like Settings for you instead of going through the Start menu, which nothing can be drawn on. It can show you
  how to drag a slider, never points at a greyed-out button, and won't have you switch something like Wi-Fi off unless
  that's what you asked for. When you're done, the plane writes a gold tick and flies off.
- Telling and asking are different now. *Show me the desktop* shows it, *how do I see my desktop?* teaches you, and
  *where is…?* still circles it. It knows the desktop (and *bring my windows back*), your folders, the common Settings
  pages, and apps you already have open (*switch to Chrome*), and it reads past small typing slips.
- Type *help* in the bar (or *?*, *what can you do?*, *I'm stuck*) and Lite writes out what it can do, with examples to
  click. A click puts one in the bar, to send or to change first. It works before there's an AI key, too.
- Finding files: *find any mp4 files*, *find my resume*, *look in my downloads for the tax pdf*. File Explorer opens with
  the results, newest first (or biggest, or oldest), without programs' own files. When something you ask for isn't on the
  screen, the bar offers to look in your files.
- Writing: *type a 200 word story*, *write a thank you email to my boss*. The AI writes it, and it goes where your cursor
  is, or on a new page in Notepad. Your clipboard stays as it was.
- *Type my name, address and phone number* types your saved details, each in its own box when it's a form. They stay on
  your computer: the AI never gets them.
- *Close the notepad* closes it, the way its X does, so it can still ask about saving. Lite asks first about a browser
  with all its tabs, or when more than one window could be meant.
- *Open Antigravity in my taskbar* goes to the window that's open, and *type in the box, hello* types only "hello".
- A paper plane button at the edge of the screen (Windows): click it to ask, instead of remembering a keyboard shortcut.
  Drag it anywhere. It hides during lessons and full-screen films and games; switch it off in Settings.
- My lessons: a lesson that went well is kept on your computer and offered as a button under the bar. The next time it
  shows the same steps at once and asks the AI only at the end, so it still gets you there when the free AI is busy.
  If something has moved, the AI takes over from there. Remove any of them in Settings.
- "What's this?": rest the mouse on something and ask, for a plain explanation beside it.
- Setup on Windows can show you how to get the free Google key: choose **Show me** and Lite opens Google AI Studio
  in your browser, then the paper plane circles each button to click, with a magnifying lens beside it showing that
  button up close. When you click Copy, Lite picks the key up by itself and tests it; there's nothing to paste. The
  picture-by-picture steps are still one click away, and are what Mac and Linux use.
- **Do it for me** on that step: after you sign in and agree to Google's terms, Lite clicks the key buttons itself
  (Create API key, Create key, Copy). It only clicks inside the browser, never signs in or accepts terms for you, and
  stops the moment you move the mouse.
- *Take the tour* (Windows), at the end of setup, in the first chat and in the menu on the left. Your windows
  step aside, the desktop dims, and the paper plane writes on it by hand: where it waits, what you can ask, and then it's
  your turn to click it and try. Every window comes back as it was. The chat starts with a few things to press, too.
- Google's "agree to the terms" box, which everyone new to AI Studio gets, is pointed out by the plane. Lite never ticks
  or presses it.
- No Google account? Setup shows where to make one. A school or work account that Google won't give free AI to is told
  so, and offered Groq instead. On the picture steps Windows picks the copied key up by itself.

### Changed

- The app has a new look, made from its own icon: a night sky, a paper plane and a gold tick. What you write is on paper,
  what the assistant says is plain text on the sky, and gold marks the one thing to press. It has the same screens as
  before, with less on them, and works in a phone's narrow window too.
- To-dos are grouped by when they're due (overdue, today, tomorrow and so on), with the number left to do in the menu.
  Adding one no longer opens a string of boxes, and neither does writing a note.
- Settings has a **Save changes** bar that shows up only when you've changed something, with an Undo.
- *Integrations* is now **Connections**, in plain words, with switches. Lite asks before it installs anything for one.
- Answers show lists, tables, headings and code properly, and a long answer opens at its beginning.
- The app's page loads nothing from the internet any more (its lettering used to come from Google), and a phone can zoom it.
- Setup is shorter: what's needed comes first, in plain words, and the backup AI and the phone are extras at the end.
- The paper plane has a new look: it banks into turns, leaves a dashed trail, and draws its circle like a marker pen.
  Everything it draws now reads on white pages as well as dark ones, is sized for high-resolution screens, and skips
  the flying when Windows' "Animation effects" are off. It also flies more smoothly: over twice as fast to draw, and over four times on 4K screens.
- Setup's wording no longer assumes you know what an "API key" is: the step is now "Connect to Google's free AI".

### Fixed

- Text from an email, a file or a web page still counts on the messages after it. The "Allow" check forgot it with every
  new message, so a trick email could get a false memory saved, or something searched for, one message later. What you
  typed yourself is searched for without asking.
- *Go to my bank* looks it up and you pick the right one. Lite asked the AI for the address, which could be wrong.
- *Press enter* no longer sends a form or a message, and *press delete* no longer deletes a file: Lite says that key is
  yours. In a search box, a list or a document they work as before.
- Filling in a form puts your details only where they belong. It took any box with "city" or "state" somewhere in its
  name, so "Ethnicity" got your city, "Statement date" your state, and "Emergency contact phone" your own number. It
  leaves card and ID numbers to you, skips "Address line 2", and uses the answers you've given it in the chat.
- Reminders can be seen, changed and deleted, under **To-do** or in the chat.
- "Waiting on" things can be marked done or deleted, under **To-do** or in the chat. An email that seems to fit no longer
  closes one: Lite shows it to you and asks.
- Reminders go off at the time you said. The AI had to work out how many minutes away "tomorrow at 10" was, and could get
  it wrong: one was saved for 12:00 while Lite said 10:00. Lite works it out itself now, and a time that has already
  passed is asked about.
- "How do I…?" in a small window: Lite made the window big, then read its own question box instead of the window, and
  could send you to another app. It reads the window now, and keeps its answer when the button is still there, which
  also saves a few seconds.
- When another program has Lite's port, Lite uses another. Its window used to open showing that program.
- When another app has Ctrl + Alt + Space, Lite uses a spare shortcut, tells you once, and shows the one that works in
  Settings, help and the tour.
- *Help me print this*, *I don't know how to copy and paste*, *I can't hear anything*, *the words are too small* and
  other everyday ways to ask start a lesson. Only *how do I…* and a few others did.
- Backups have the plane's lessons in them.
- Lessons and other short answers work when Google is busy. The backup models think before they answer, and that used up
  the room for the answer, so it was cut off and a lesson ended "stuck". When one model is slow, Lite now asks the next
  one too and takes the first answer, instead of waiting up to a minute.
- *Write a thank-you note to my neighbor* and the like are written by the AI. The bar typed those very words instead.
- A long question stays inside the bar: it slides along as you type.
- Memory search no longer says it's on when it's switched off.
- Good keys are no longer called bad. Groq keys were tested with a model Groq had shut down, so every one failed, and a
  Google key failed whenever one model was busy or over its limit. Only a key the provider refuses is a bad key now.
- Google's new keys, which start with "AQ." instead of "AIza", now work: setup recognizes them when you click Copy
  (it used to keep waiting and then say the button hadn't worked), and Lite talks to Google the way those keys
  require, for the key test, chat and pictures.

## 1.0.0 - 2026-11-21

The first version. It was never published.

### Added

- Desktop assistant for Windows, macOS and Linux: chat with long-term memory (keyword search built in, optional
  meaning-based search with Ollama), notes, tasks, reminders, and open loops that Lite re-checks against new evidence.
- Runs on free AI tiers: Google Gemini first, Groq as a backup, switching automatically when one hits its limit.
- Step-by-step setup with short videos for getting the free Google and Groq keys, and a test of each key.
- "Where is…?" on Windows: Ctrl + Alt + Space from any app opens a small bar; a paper plane circles what you ask
  about. The same bar opens apps and websites, searches, clicks, types, writes notes, and fills in or checks forms
  from your details (never a password, never submits). Asks before the first look at your screen.
- Phone companion: scan a code to chat from your phone on the same Wi-Fi, or anywhere with Tailscale.
- Optional Gmail and Calendar (read-only), and reading documents in Documents, Desktop and Downloads (text, Markdown,
  CSV, code, PDF and Word).
- Web search through DuckDuckGo, with a confirmation step after Lite has read email, files or web pages.
- Backup & Restore of chats, memories, notes, tasks and settings (keys and sign-ins left out).
- Update notice when a newer release is published (can be turned off in Settings).
- Windows installer (per-user, no admin rights), with an optional desktop shortcut and start-with-Windows.
- One-step installers for Mac (`Install on Mac.command`) and Linux (`install-on-linux.sh`) that check for Python,
  set up a private environment and open Lite.

### Changed

- `requirements.txt` pins the exact library versions Lite is tested with; `requirements-dev.txt` lists the test,
  lint and build tools.
- The README starts with a plain-language quickstart and troubleshooting; developer docs moved to `docs/dev/`.

### Removed

- The unused `google-auth-oauthlib` dependency.

[Unreleased]: https://github.com/TheVibeCheckProject/AlwaysOnAgent-Lite/compare/v1.1.0...HEAD
[1.1.0]: https://github.com/TheVibeCheckProject/AlwaysOnAgent-Lite/releases/tag/v1.1.0
