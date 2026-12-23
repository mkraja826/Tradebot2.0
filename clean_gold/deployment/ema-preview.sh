#!/bin/bash
set -eu

export GOLD_DEMO_ACCOUNT_ID="${RECOVER_GOLD_V2_ACCOUNT:?}"
export GOLD_DEMO_API_KEY="${RECOVER_GOLD_DEMO_KEY:?}"
export GOLD_DEMO_API_SECRET="${RECOVER_GOLD_DEMO_SECRET:?}"

: "${GOLD_DEMO_PRODUCT_ID:?Verified product ID required}"

export GOLD_LEDGER_PATH=/var/lib/recover-gold-clean/orders.sqlite
export GOLD_HEARTBEAT_PATH=/var/lib/recover-gold-clean/ema_status.json

exec /usr/bin/python3 -m clean_gold
