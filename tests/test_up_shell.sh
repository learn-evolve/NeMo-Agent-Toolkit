#!/usr/bin/env bash
# test_up_shell.sh — pure-shell smoke for `harness up|down|status|agents`.
# Asserts CLI dispatch is correct WITHOUT running docker/ros2/python.
set -u

HARNESS_ROOT="${HARNESS_ROOT:-$HOME/.learning-harness}"
LIB="$HARNESS_ROOT/lib"
BIN="$HARNESS_ROOT/bin/harness"
fails=0
pass()  { printf '  ok   %s\n' "$1"; }
fail()  { printf '  FAIL %s\n' "$1"; fails=$((fails+1)); }

echo "== bash -n parse-validation =="
for f in "$LIB/up.sh" "$LIB/redis.sh" "$BIN"; do
  if bash -n "$f" 2>/dev/null; then
    pass "parse: $f"
  else
    fail "parse: $f (bash -n failed)"
  fi
done

echo "== help text =="
if "$BIN" up --help 2>&1 | grep -q -- '--no-ros'; then
  pass "up --help mentions --no-ros"
else
  fail "up --help missing --no-ros"
fi
if "$BIN" up --help 2>&1 | grep -q -- '--no-agents'; then
  pass "up --help mentions --no-agents"
else
  fail "up --help missing --no-agents"
fi
if "$BIN" help 2>&1 | grep -q 'agents <sub>'; then
  pass "top-level help lists agents"
else
  fail "top-level help missing agents subcommand"
fi
if "$BIN" agents help 2>&1 | grep -q 'harness_agent'; then
  pass "agents help lists harness_agent"
else
  fail "agents help missing harness_agent"
fi

echo "== error paths =="
if "$BIN" restart 2>&1 | grep -qi 'usage'; then
  pass "restart with no arg shows usage"
else
  fail "restart with no arg should show usage"
fi
if "$BIN" logs 2>&1 | grep -qi 'usage'; then
  pass "logs with no arg shows usage"
else
  fail "logs with no arg should show usage"
fi
if "$BIN" up bogus_component 2>&1 | grep -qi 'unknown component'; then
  pass "up bogus_component rejected"
else
  fail "up bogus_component should be rejected"
fi

echo "== agents list (no docker required) =="
if "$BIN" agents list 2>&1 | grep -q 'harness_agent'; then
  pass "agents list enumerates harness_agent"
else
  fail "agents list missing harness_agent"
fi
if "$BIN" agents list 2>&1 | grep -q 'role_agent'; then
  pass "agents list enumerates role_agent"
else
  fail "agents list missing role_agent"
fi

echo
if [ "$fails" -eq 0 ]; then
  echo "ALL GOOD"
  exit 0
else
  echo "$fails FAILURES"
  exit 1
fi
