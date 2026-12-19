#!/bin/bash
# launcher-check.sh -- a hook that is deliberately NOT in switch-rules.conf. The launcher must still run
# it even while the all-off note is valid; the suite and verify-hook-wiring read the 47 as proof.
exit 47
