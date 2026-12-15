// SPDX-License-Identifier: GPL-3.0-or-later
#version 450

#ifdef VERTEX
void main() {
    const vec2 vertices[3] = vec2[3](vec2(-1, -1), vec2(3, -1), vec2(-1, 3));
    gl_Position = vec4(vertices[gl_VertexIndex], 0, 1);
}
#else
const uint width = 1024;
layout(set = 0, binding = 0, std430) writeonly buffer Output {
    uint words[];
};

uint runWork(uint index, uint seed, int rounds) {
    uint value = index ^ seed;
    for (int i = 0; i < rounds; ++i) {
        value = (value ^ (value >> 16)) * 0x7feb352du + uint(i);
    }
    return value;
}

#ifdef FRAGMENT
void main() {
    uvec2 pixel = uvec2(gl_FragCoord.xy);
    uint index = pixel.y * width + pixel.x;
    words[index] = runWork(index, 0x12345678u, 8);
}
#else
layout(local_size_x = 64) in;
layout(constant_id = 0) const int computeRounds = 32;
void main() {
    uint index = gl_GlobalInvocationID.x;
    words[index] = runWork(index, 0xabcdef01u, computeRounds);
}
#endif
#endif
