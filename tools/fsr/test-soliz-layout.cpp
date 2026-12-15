// SPDX-License-Identifier: GPL-3.0-or-later
// Compile with the ViceFX F7c headers. The menu layout and live multiplier
// use distinct numbering. Exercise their interaction for a 60 Hz session.
#include <cassert>
#include <initializer_list>
#include <cstdio>
#include "menu_draw.h"
#include "fsr4/f5_pick.h"

int main()
{
    constexpr int plain = 1, layout3 = 2, layout4 = 3;
    constexpr int x2 = 1, x3 = 2;
    // Reproduce the loss on an unrelated settings save in 30->60 mode.
    assert(md_f4fg_layout(layout3, true, x2, false) == plain);
    for (int initial : {plain, layout3}) {
        int layout = md_f4fg_layout(initial, true, x3, false);
        assert(layout == layout3);
        // Save with MOTION and switch back. The multiplier row is greyed
        // while MOTION is active but the stored value remains unchanged.
        for (bool fsr3 : {false, true, true}) {
            layout = md_f4fg_layout(layout, fsr3, x3, false);
            assert(layout == layout3);
            // 30->60 has neither 120 Hz mode selected. Test the live limit
            // both before and after the second output becomes available.
            for (bool ready : {false, true})
                assert(f5_gens_max(true, ready, false, fsr3, false, false, false, false) == 1);
        }
    }
    assert(md_f4fg_layout(0, true, x3, false) == 0);
    assert(md_f4fg_layout(layout4, true, x3, false) == layout4);
    // Deliberately different at 120 Hz. Do not prescribe X3 for those modes.
    assert(f5_gens_max(true, true, false, true, true, false, false, false) == 2);
    assert(f5_gens_max(true, true, false, true, false, true, false, false) == 2);
    puts("30->60: X3 preserves the 1440p layout across saves and caps generation at one frame");
}
