// LPZ Framegen - frame gen with the game's vectors (vg). Common to all passes.
// The game's texture (vectors/depth): EW x EH (push). Area drawn in this frame (dynamic resolution):
// EXT[0] x EXT[1] (measured by the vg_ext pass). The game's vectors: pixels of EW x EH, from the current to the previous.
#extension GL_EXT_samplerless_texture_functions : require
layout(local_size_x = 8, local_size_y = 8) in;
layout(push_constant) uniform Params { int EW, EH; } pc;
const float T = 0.5;   // instant of the generated frame (0 = previous, 1 = current)
