#!/usr/bin/env bash
# PostToolUse hook: auto-format + autofix any Python file Claude just edited.
set -euo pipefail
file=$(jq -r '.tool_input.file_path // empty')
[[ "$file" == *.py ]] || exit 0
cd "$CLAUDE_PROJECT_DIR"
uv run --frozen ruff format --quiet "$file" >/dev/null 2>&1 || true
uv run --frozen ruff check --fix --quiet "$file" >/dev/null 2>&1 || true
exit 0
