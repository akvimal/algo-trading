#!/usr/bin/env bash
# Creates or updates the SDLC labels from docs/sdlc/labels.json. Safe to re-run.
set -euo pipefail
file="${1:-docs/sdlc/labels.json}"
command -v gh >/dev/null || { echo "Install the GitHub CLI (gh) and run 'gh auth login' first." >&2; exit 1; }

if command -v jq >/dev/null 2>&1; then
  rows="$(jq -r '.[] | [.name, .color, .description] | @tsv' "$file")"
elif command -v python3 >/dev/null 2>&1; then
  rows="$(python3 -c 'import json,sys
for l in json.load(open(sys.argv[1])): print("\t".join([l["name"], l["color"], l["description"]]))' "$file")"
else
  rows="$(node -e 'for (const l of require(require("path").resolve(process.argv[1]))) console.log([l.name, l.color, l.description].join("\t"))' "$file")"
fi

while IFS=$'\t' read -r name color desc; do
  [ -z "$name" ] && continue
  gh label create "$name" --color "$color" --description "$desc" --force >/dev/null
  echo "label: $name"
done <<< "$rows"
