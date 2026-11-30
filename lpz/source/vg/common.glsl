// LPZ Framegen - frame gen com os vetores do jogo (vg). Comum a todos os passes.
// Textura do jogo (vetores/profundidade): EW x EH (push). Area desenhada nesta frame (resolucao dinamica):
// EXT[0] x EXT[1] (medida pelo passe vg_ext). Vetores do jogo: pixels de EW x EH, do atual para o anterior.
#extension GL_EXT_samplerless_texture_functions : require
layout(local_size_x = 8, local_size_y = 8) in;
layout(push_constant) uniform Params { int EW, EH; } pc;
const float T = 0.5;   // instante do quadro gerado (0 = anterior, 1 = atual)
