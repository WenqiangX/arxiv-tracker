#!/usr/bin/env bash
# First-time setup on macOS or Linux. The counterpart of setup.cmd.
# Safe to re-run: an existing venv is reused.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
venv="$here/.venv"

py=""
for c in python3 python; do
  if command -v "$c" >/dev/null 2>&1; then py="$c"; break; fi
done
if [[ -z "$py" ]]; then
  echo "Python 3.9 or newer was not found. On macOS: brew install python3" >&2
  exit 1
fi
echo "Checking Python..."
"$py" --version

if [[ ! -x "$venv/bin/python" ]]; then
  echo "Creating the virtual environment in .venv ..."
  "$py" -m venv "$venv"
fi

echo "Installing scikit-learn and flask ..."
"$venv/bin/python" -m pip install --upgrade pip --quiet
"$venv/bin/python" -m pip install scikit-learn flask

chmod +x "$here/arxiv-tracker" 2>/dev/null || true

cat <<'EOF'

Done. Next:

  1. Copy papers.jsonl from your other machine into this folder
  2. ./arxiv-tracker sync --dry-run     (see what the merge would do)
  3. ./arxiv-tracker sync              (do it)
  4. ./arxiv-tracker ui --open         (open the pages)

If there is no papers.jsonl yet, run: ./arxiv-tracker migrate
EOF
