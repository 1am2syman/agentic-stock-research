#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILL_SRC="$REPO_DIR/skills/dse-deep-research"

echo "Installing dse-deep-research skill from: $SKILL_SRC"

# Install into Pi global skills
mkdir -p "$HOME/.pi/agent/skills"
ln -sfn "$SKILL_SRC" "$HOME/.pi/agent/skills/dse-deep-research"
echo "  ✓ Linked $HOME/.pi/agent/skills/dse-deep-research"

# Install into Antigravity global skills
mkdir -p "$HOME/.gemini/config/skills"
ln -sfn "$SKILL_SRC" "$HOME/.gemini/config/skills/dse-deep-research"
echo "  ✓ Linked $HOME/.gemini/config/skills/dse-deep-research"

# Check companion dse-data skill
if [ ! -f "$HOME/.pi/agent/skills/dse-data/dse.py" ] && [ ! -f "$HOME/.gemini/config/skills/dse-data/dse.py" ]; then
  echo ""
  echo "Note: Companion skill 'dse-data' not found."
  echo "Install it via:"
  echo "  git clone https://github.com/1am2syman/dse-data.git \"$HOME/.pi/agent/skills/dse-data\""
  echo "  cd \"$HOME/.pi/agent/skills/dse-data\" && ./setup.sh"
  echo "  ln -sfn \"$HOME/.pi/agent/skills/dse-data\" \"$HOME/.gemini/config/skills/dse-data\""
else
  echo "  ✓ Companion skill 'dse-data' detected."
fi

echo ""
echo "Done! Your agent can now invoke the 'dse-deep-research' skill from any workspace."
