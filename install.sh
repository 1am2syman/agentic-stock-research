#!/usr/bin/env bash
set -euo pipefail
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$repo"
if [[ ! -x .venv/bin/python ]]; then uv venv --python '>=3.11' .venv; fi
uv pip install --python .venv/bin/python -e ".[research,charts${DSE_DEV:+,dev}]"
for base in "$HOME/.pi/agent/skills" "$HOME/.gemini/config/skills"; do
  mkdir -p "$base"
  for name in dse-deep-research dse-trade-analyst dse-technical-research; do
    target="$base/$name"
    if [[ -e "$target" || -L "$target" ]]; then
      if [[ "$(readlink -f "$target" || true)" == "$repo/skills/$name" ]]; then continue; fi
      backup="$(mktemp -d "$HOME/.dse-skill-backup.XXXXXXXX")"
      mv "$target" "$backup/$name"
      printf 'Previous skill preserved in %s\n' "$backup"
    fi
    ln -s "$repo/skills/$name" "$target"
  done
done
printf 'Installed %s/.venv/bin/dse-{research,trade,technical} and three skills. Live collection also uses dse-data.\n' "$repo"
