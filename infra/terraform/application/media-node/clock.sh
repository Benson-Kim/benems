#!/bin/bash
# Reports nothing while the clock is not synchronised: silence raises the same alarm as a clock that is wrong.
set -euo pipefail

chronyc -c tracking | awk -F, -v node="$1" '$14 != "Not synchronised" {
  offset = $5 < 0 ? -$5 : $5
  printf "{\"event\":\"clock_offset\",\"node\":\"%s\",\"milliseconds\":%.3f}\n", node, offset * 1000
}'
