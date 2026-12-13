#!/usr/bin/env bash
# No repository credentials, remote clones or signed build required.
set -euo pipefail
cd "$(dirname "$0")"
for script in *.sh; do
  bash -n "$script"
done
for test in test-*.py; do
  echo "Testing $test"
  python3 -B "$test"
done
node --test pr-gate.test.mjs
