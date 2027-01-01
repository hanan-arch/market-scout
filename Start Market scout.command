#!/bin/bash
# Double-click me on a Mac. The first time I install what is needed, then I open the app in your browser.
cd "$(dirname "$0")" || exit 1
PORT=${PORT:-8321}
URL="http://127.0.0.1:$PORT"

stop() { echo; echo "$1"; [[ -t 0 ]] && read -r -p "Press Enter to close."; exit 1; }
show() { [[ -n "${NO_BROWSER:-}" ]] || open "$URL"; }

if curl -s -o /dev/null -m 2 "$URL"; then echo "Already running at $URL"; show; exit 0; fi

if [[ ! -f .venv/.ready ]]; then
  PYTHON=$(command -v python3.13 || command -v python3.14 || command -v python3.12 || command -v python3.11 || command -v python3)
  "$PYTHON" -c 'import sys; sys.exit(not (3, 11) <= sys.version_info < (3, 15))' 2>/dev/null ||
    stop "This needs Python 3.11 to 3.14. Get 3.13 from https://www.python.org/downloads/ and double-click me again."
  echo "First start: installing, which takes a few minutes..."
  "$PYTHON" -m venv --clear .venv && .venv/bin/pip install -q -r requirements.txt && touch .venv/.ready ||
    stop "The install did not finish. Check your internet connection and double-click me again."
fi

# open the browser once the app answers
( for _ in $(seq 60); do curl -s -o /dev/null -m 2 "$URL" && { show; break; }; sleep 1; done ) &

echo "Market scout is at $URL. Close this window to stop it."
exec .venv/bin/python -m scout web --port "$PORT"
