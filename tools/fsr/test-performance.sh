#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Local regression tests for the development build documented in README.md.
set -eu
cd "$(dirname "$0")/../.."
gen=${LSFG_FSR_DIR:-out/fsr}
if [ ! -s "$gen/lsfg_pipe_ft_res.h" ] || [ ! -s "$gen/fsr_lean.h" ]; then
    echo "Build the toggle + lean + sharpening sequence first or set LSFG_FSR_DIR to its output directory." >&2
    exit 1
fi
build=$(mktemp -d)
trap 'rm -rf -- "$build"' EXIT
compiler=${CC:-cc}
python3 -B tools/fsr/test-session.py
python3 -B tools/fsr/test-soliz.py
"$compiler" -std=c11 -O2 -Wall -Wextra -Werror tools/fsr/test-soliz-switch.c -o "$build/test-soliz-switch"
"$build/test-soliz-switch"
if [ -s "$gen/soliz_graph.h" ]; then
    "$compiler" -std=c11 -O2 -Wall -Wextra -Werror -I"$gen" -Ilpz/source/mihawk \
        tools/fsr/test-soliz-graph.c -o "$build/test-soliz-graph"
    "$build/test-soliz-graph"
    if [ -s "$gen/soliz_fg_layout.h" ]; then
        "$compiler" -std=c11 -O2 -Wall -Wextra -Werror -DSL_SHARED_TEST -DFSR_SOLIZ_SHARED -isystem "$gen" \
            -Ilpz/source/mihawk -Ilpz/source/lsfg tools/fsr/soliz-replay.c -o "$build/test-soliz-native"
        "$build/test-soliz-native" >/dev/null
    fi
fi
python3 -B tools/fsr/test-flow-layout.py "$gen"
"$compiler" -std=c11 -O2 -Wall -Wextra -Werror tools/fsr/test-quality.c -o "$build/test-quality"
"$build/test-quality"
"$compiler" -std=c11 -O2 -Wall -Wextra -Werror tools/fsr/test-pacing.c -o "$build/test-pacing"
"$build/test-pacing"
"$compiler" -O2 -Wall -Wextra -Werror -DFSR_LPZ13 tools/fsr/test-res.c -o "$build/test-res"
"$build/test-res"

test_menu_variant() {
    "$compiler" -O2 -Wall -Wextra -Werror "$@" tools/lpz/test-menu.c -lm -o "$build/test-menu"
    "$build/test-menu"
}
test_menu_variant
test_menu_variant -DLPZ_FSR -DFSR_SHARP
test_menu_variant -DLPZ_FSR -DFSR_RES_TOGGLE -DFSR_LPZ13 -DFSR_PADFIX=2 -DFSR_LEAN -DFSR_SHARP -DFSR_DRS -DFSR_SOLIZ
test_menu_variant -DLPZ_FSR -DFSR_SHARP -DFSR_RES_TOGGLE
test_menu_variant -DLPZ_FSR -DFSR_RES_TOGGLE -DFSR_LPZ13 -DFSR_PADFIX=2 -DFSR_LEAN
test_menu_variant -DLPZ_FSR -DFSR_RES_TOGGLE -DFSR_LPZ13 -DFSR_PADFIX=2 -DFSR_LEAN -DFSR_SHARP

test_menu_variant -DLPZ_FSR -DFSR_RES_TOGGLE -DFSR_LPZ13 -DFSR_PADFIX=2 -DFSR_LEAN -DFSR_SHARP -DFSR_DRS
test_menu_variant -DLPZ_FSR -DFSR_RES_TOGGLE -DFSR_LPZ13 -DFSR_PADFIX=2 -DFSR_LEAN -DFSR_SHARP -DFSR_DRS -DFSR_PROF
"$compiler" -std=c11 -O2 -Wall -Wextra -Werror -DLPZ_FSR -DFSR_HOOK_COPY -DFSR_FG_WAIT -DFSR_DEPTH_HOOK \
    -isystem "$gen" -Ilpz/source/lsfg -Itools/fsr tools/fsr/test-drs.c -o "$build/test-drs"
"$build/test-drs"
"$compiler" -std=c11 -O2 -Wall -Wextra -Werror -DLPZ_FSR -DFSR_HOOK_COPY -DFSR_FG_WAIT -DFSR_DEPTH_HOOK -DFSR_SOLIZ_SHARED \
    -isystem "$gen" -Ilpz/source/lsfg -Itools/fsr tools/fsr/test-drs.c -o "$build/test-drs-soliz"
"$build/test-drs-soliz"
"$compiler" -std=c11 -O2 -Wall -Wextra -Werror -DFSR_DRS tools/fsr/test-drs-flip.c -o "$build/test-drs-flip"
"$build/test-drs-flip"

PYTHONPATH=tools/fsr python3 -B -c 'import listlint, sys; listlint.helpers(sys.argv[1])' "$build"
# Recreate the same command list geometry as the selected build.
profile_flag=$(python3 -B -c 'import json,sys; print("-DFSR_PROF" if json.load(open(sys.argv[1])).get("prof") else "")' "$gen/fsr_manifest.json")
"$compiler" $profile_flag -O1 -Wall -Werror -Wno-unused-function -Wno-unused-variable \
    -DLPZ_FSR -DFSR_RES_TOGGLE -DFSR_LEAN -DFSR_SHARP -DFSR_HOOK_COPY -DFSR_HUD_LAYER -DFSR_BARRIER_LEAN \
    -I"$gen" -I"$build" -Ilpz/source/lsfg -Ilpz/source/mihawk -Itools/fsr \
    tools/fsr/test-leaninject.c -o "$build/test-lean"
"$build/test-lean"
