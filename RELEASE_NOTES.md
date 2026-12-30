# AlwaysOnAgent Lite 1.2.0

Lite is a free AI assistant that shows you how to do things on your own screen. This version is for the moments when
you're stuck: it already knows the things people ask most, it can talk you through them, and it helps when a step goes
wrong.

It's a **beta**: it works well on the Windows 11 laptop it was made on, and it hasn't met yours yet. If something goes
wrong, press **Settings > Tell the maker**.

**New to Lite?** Watch the [3-minute tutorial](https://github.com/TheVibeCheckProject/AlwaysOnAgent-Lite/releases/download/v1.1.0/Lite-tutorial.mp4). It was made
with the last version, so a few things look a little different now.

## What's new

- **30 lessons from the first day.** Bigger words, getting the sound back, Wi-Fi, printing, screenshots, copy and paste,
  getting back a file you deleted, and more. Ask in your own words: *"the text is too small"* works. They're quick, and
  they work even before you have an AI key. (Windows 11 in English. On other computers, the AI teaches you, as before.)
- **Lite can read each step aloud.** Setup asks if you'd like that, and lets you hear the voice first. It's free, and the
  words stay on your computer.
- **Help when a step goes wrong.** Under each note: *I don't see it*, *Go back* and *That's not right*, and a loudspeaker
  to hear it again.
- **Tell the maker.** If something doesn't work, Lite writes a short report. You read it, change it, and press Send it.
  Your name isn't on it, and nothing goes until you press the button.

## What's fixed

- Lessons in File Explorer lost sight of most of the window after the first step. They were slow, and could end early.
- Windows turned "Do not disturb" on during a lesson.
- The last note of a lesson now stays up long enough to read.

## How to get it

- **Windows:** download **AlwaysOnAgent-Lite-Setup-1.2.0.exe** below and open it. If you have an older Lite, this updates it
  and keeps everything you've saved. When Windows says
  "Windows protected your PC," click **More info**, then **Run anyway**.
- **Mac** (early, not fully tested, and without the on-screen help): download **Source code (zip)**
  below, open the folder, and double-click **Install on Mac.command**.
- **Linux** (the same): download **Source code (zip)** below, unzip it, and run `bash install-on-linux.sh` in that folder.

The [README](https://github.com/TheVibeCheckProject/AlwaysOnAgent-Lite#quickstart) has pictures and every step, and
a troubleshooting list if something doesn't work.

## Good to know

- **It's free.** Lite uses the free versions of Google's and Groq's AI. Setup gets you a free key, and on Windows it can
  press the buttons for you. It needs a Google account.
- **Your information stays on your computer.** Lite has no account and no tracking. The only thing that comes to us is
  a report you choose to send with **Tell the maker**. Your messages, and what's
  on your screen when you ask about it, do go to the AI service you pick, to get answers. The
  [README](https://github.com/TheVibeCheckProject/AlwaysOnAgent-Lite#privacy)
  explains exactly what goes where.
- **The free AI is sometimes busy.** If an answer is slow or doesn't come, wait a minute and ask again.
- **The on-screen help is Windows-only** for now. On Linux, Lite opens in your web browser.
- **Does something else use Ctrl + Alt + Space?** Lite notices, uses a spare shortcut and tells you which.
