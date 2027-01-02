#!/usr/bin/env python3
"""Stands in for Claude Code in the tests. FAKE_CLAUDE picks how it behaves."""
import json
import os
import sys
import time

mode = os.environ.get("FAKE_CLAUDE", "")
if sys.argv[1:3] == ["auth", "status"]:
    method = {"signedout": "none", "api": "api_key"}.get(mode, "claude.ai")
    print(json.dumps({"loggedIn": mode != "signedout", "authMethod": method}))
    sys.exit(mode == "signedout")
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(json.dumps({"args": sys.argv[1:], "keys": [k for k in os.environ if k.startswith("ANTHROPIC_")]}) + "\n")
turn = 0
for line in sys.stdin:
    turn += 1
    text = json.loads(line)["message"]["content"]
    facts, words = text.split("THE DRIVER SAYS\n")
    facts = json.loads(facts.split("DATA\n", 1)[1])
    time.sleep(30 if mode == "hang" else .6 if "slow" in words else 0)
    print(json.dumps({"type": "system", "subtype": "init"}), flush=True)
    if mode == "limit":
        print(json.dumps({"type": "result", "is_error": True, "result": "You've hit your session limit, resets 9pm"}), flush=True)
    else:
        print(json.dumps({"type": "result", "is_error": False, "result": "**Turn %d.** You asked: %s. Corner 4 at %s." % (turn, words, facts["track"])}), flush=True)
