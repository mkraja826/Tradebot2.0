#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
STAGE="$(mktemp -d)"

mkdir -p "$STAGE/tradebot"

git -C "$ROOT" archive HEAD clean_gold recover_trading \
    | tar -x -C "$STAGE"

git -C "$ROOT" show HEAD:src/tradebot/delta.py > "$STAGE/tradebot/delta.py"
touch "$STAGE/tradebot/__init__.py"

cd "$STAGE"

python3 -m unittest discover -s clean_gold/tests -q

echo "STANDALONE BUILD: PASSED"
echo "RELEASE DIRECTORY: $STAGE"
