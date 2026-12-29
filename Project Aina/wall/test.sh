#!/bin/bash
# Runs every test, four at a time. Needs Python 3 and Pillow.
cd "$(dirname "$0")"
awk -F'[ (]+' '/^class /{c=$2} /def test_/{print c"."$3}' test_board.py | xargs -P 4 -I{} sh -c \
  'out=$(python3 -W ignore test_board.py {} 2>&1) && echo "ok   {}" || { echo "FAIL {}"; echo "$out" | tail -8; exit 1; }'
