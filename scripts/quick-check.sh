#!/usr/bin/env bash
# Fast checks (lint + unit tests). Used by the Stop hook in .claude/settings.json and by /sdlc:build.
# As a Stop hook: exit 2 makes Claude keep working and fix the failure; it runs at most once per stop.
input=""
[ -t 0 ] || input="$(cat)"
case "$input" in *'"stop_hook_active":true'*|*'"stop_hook_active": true'*) exit 0 ;; esac

cd "$(git rev-parse --show-toplevel 2>/dev/null || pwd)"

# Nothing changed on this branch → nothing to check.
if [ -z "$(git status --porcelain 2>/dev/null)" ] && \
   [ -z "$(git log --oneline origin/main..HEAD 2>/dev/null | head -1)" ]; then
  exit 0
fi

log="$(mktemp)"
run() { "$@" >>"$log" 2>&1; }

status=0
export CI=true
if [ -f package.json ]; then
  pm=npm; [ -f pnpm-lock.yaml ] && pm=pnpm; [ -f yarn.lock ] && pm=yarn
  run $pm run lint --if-present || status=1
  [ $status -eq 0 ] && { run $pm test --if-present || status=1; }
elif [ -x ./mvnw ]; then
  run ./mvnw -q -B test || status=1
elif [ -x ./gradlew ]; then
  run ./gradlew -q test || status=1
fi

if [ $status -ne 0 ]; then
  echo "Quick check failed (lint or unit tests). Fix before finishing. Last output:" >&2
  tail -n 40 "$log" >&2
  rm -f "$log"
  exit 2
fi
rm -f "$log"
exit 0
