#!/usr/bin/env bash
# Sets up AlwaysOnAgent Lite on a Mac or Linux computer, then starts it.
#
# Started by "Install on Mac.command" (double-click) or "install-on-linux.sh". It checks for Python 3.10 or newer,
# makes a private Python environment in this folder (.venv), installs what Lite needs into it, makes a "Start Lite"
# file for next time, and opens Lite. Nothing outside this folder is changed, except Lite's own settings folder
# (~/.alwayson_lite), which Lite makes the first time it runs, and (Linux) an entry in the app menu.
#
#   --no-start   set everything up but don't open Lite (used by the release checks)

set -u

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV="$APP_DIR/.venv"
LOG="$APP_DIR/install-log.txt"
START_LITE=1
[ "${1:-}" = "--no-start" ] && START_LITE=0

OS="$(uname -s)"
case "$OS" in
  Darwin) OS_NAME="Mac" ;;
  Linux)  OS_NAME="Linux" ;;
  *)      OS_NAME="$OS" ;;
esac

say()  { printf '\n%s\n' "$*"; }
stop() {
  # A clear explanation instead of an error dump; the details are in install-log.txt
  printf '\n----------------------------------------------------------------\n'
  printf 'Lite could not be set up.\n\n%s\n' "$*"
  printf '\nThe full details are in this file: %s\n' "$LOG"
  printf -- '----------------------------------------------------------------\n'
  if [ "$OS_NAME" = "Mac" ]; then read -r -p "Press Return to close this window. " _ || true; fi
  exit 1
}

: > "$LOG"
say "Setting up AlwaysOnAgent Lite in: $APP_DIR"

# 1. Python 3.10 or newer --------------------------------------------------------------------------------------------
PYTHON=""
CANDIDATES="python3.13 python3.12 python3.11 python3.10 python3"
if [ "$OS_NAME" = "Mac" ]; then
  # The python.org installer puts Python here; Finder-started windows don't always find it on their own
  for v in 3.13 3.12 3.11 3.10; do
    CANDIDATES="$CANDIDATES /Library/Frameworks/Python.framework/Versions/$v/bin/python3"
  done
  CANDIDATES="$CANDIDATES /opt/homebrew/bin/python3 /usr/local/bin/python3"
fi
for c in $CANDIDATES; do
  if command -v "$c" >/dev/null 2>&1; then
    if "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; then
      PYTHON="$(command -v "$c")"
      break
    fi
  fi
done

if [ -z "$PYTHON" ]; then
  if [ "$OS_NAME" = "Mac" ]; then
    stop "Lite needs Python 3.10 or newer, and this Mac doesn't have it yet.

What to do:
  1. Go to https://www.python.org/downloads/ and click the yellow \"Download Python\" button.
  2. Open the file you downloaded and click Continue until it says it's installed.
  3. Double-click \"Install on Mac.command\" again."
  else
    stop "Lite needs Python 3.10 or newer, and it wasn't found.

What to do (Ubuntu, Debian, Linux Mint): copy this line into the terminal, press Enter, and type your password:
  sudo apt install python3 python3-venv python3-pip
Fedora:  sudo dnf install python3 python3-pip
Then run this installer again."
  fi
fi
say "Found Python: $("$PYTHON" --version 2>&1) ($PYTHON)"

# 2. A private Python environment for Lite ---------------------------------------------------------------------------
if [ ! -x "$VENV/bin/python" ]; then
  say "Making Lite's own Python environment (one time only)..."
  if ! "$PYTHON" -m venv "$VENV" >>"$LOG" 2>&1; then
    rm -rf "$VENV"
    if [ "$OS_NAME" = "Linux" ]; then
      stop "Python is installed, but its \"venv\" part is missing.

What to do (Ubuntu, Debian, Linux Mint): copy this line into the terminal, press Enter, and type your password:
  sudo apt install python3-venv
Then run this installer again."
    fi
    stop "Python couldn't make a private environment for Lite in this folder.
Check that this folder isn't read-only (for example, move it out of Downloads into your home folder), then try again."
  fi
fi

# 3. What Lite needs ---------------------------------------------------------------------------------------------------
say "Downloading what Lite needs. This takes a few minutes the first time..."
"$VENV/bin/python" -m pip install --upgrade pip >>"$LOG" 2>&1
if ! "$VENV/bin/python" -m pip install -r "$APP_DIR/requirements.txt" >>"$LOG" 2>&1; then
  stop "Downloading Lite's parts failed.

What to do: check that you're connected to the internet, then run this installer again.
If it fails again, open an issue at https://github.com/TheVibeCheckProject/AlwaysOnAgent-Lite/issues
and attach the file install-log.txt from this folder."
fi
say "Everything Lite needs is installed."

# 4. A "Start Lite" file for next time ---------------------------------------------------------------------------------
if [ "$OS_NAME" = "Mac" ]; then
  LAUNCHER="$APP_DIR/Start Lite.command"
else
  LAUNCHER="$APP_DIR/start-lite.sh"
fi
cat > "$LAUNCHER" <<EOF
#!/usr/bin/env bash
# Starts AlwaysOnAgent Lite. Made by the installer; run the installer again if this stops working.
cd "$APP_DIR" && exec "$VENV/bin/python" run.py "\$@"
EOF
chmod +x "$LAUNCHER"
say "Made \"$(basename "$LAUNCHER")\" in this folder: use it to open Lite next time."

if [ "$OS_NAME" = "Linux" ]; then
  # An entry in the app menu, so Lite can be found like any other app
  APPS="$HOME/.local/share/applications"
  if mkdir -p "$APPS" 2>/dev/null; then
    cat > "$APPS/alwaysonagent-lite.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=AlwaysOnAgent Lite
Comment=Your free desktop AI assistant
Exec="$LAUNCHER"
Terminal=false
Categories=Utility;
EOF
    say "Added AlwaysOnAgent Lite to your app menu."
  fi
fi

# 5. Open Lite -----------------------------------------------------------------------------------------------------
if [ "$START_LITE" = 1 ]; then
  say "Opening Lite now. You should see its welcome screen in a moment.
(Keep this window open while you use Lite: closing it closes Lite.)"
  cd "$APP_DIR" && exec "$VENV/bin/python" run.py
fi
say "Setup finished."
