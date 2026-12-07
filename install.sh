#!/usr/bin/env bash
# Link every skill in this repo into ~/.claude/skills so Claude Code loads it in any project.
# Existing links are refreshed; a real directory with the same name is left alone.
set -euo pipefail

repo_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
target_dir="${CLAUDE_SKILLS_DIR:-$HOME/.claude/skills}"
mkdir -p "$target_dir"

for skill in "$repo_dir"/skills/*/; do
  name="$(basename "$skill")"
  link="$target_dir/$name"
  if [ -e "$link" ] && [ ! -L "$link" ]; then
    echo "skip  $name: $link exists and is not a symlink"
    continue
  fi
  ln -sfn "${skill%/}" "$link"
  echo "link  $name -> ${skill%/}"
done
