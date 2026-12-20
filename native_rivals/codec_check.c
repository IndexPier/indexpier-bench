/* Exercise the exact simdcomp C objects linked into PISA, including unaligned blocks. */
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "simdbitpacking.h"

int main(void) {
    uint32_t source[128], out[128], state = 1;
    uint8_t buf[528];
    for (int width = 0; width <= 32; ++width) {
        uint32_t mask = (uint32_t)((UINT64_C(1) << width) - 1);
        for (int i = 0; i < 512; ++i) {
            for (int j = 0; j < 128; ++j) {
                state = state * 1664525u + 1013904223u;
                source[j] = i < 128 ? 0 : (state >> 8) & mask;
            }
            source[i % 128] = mask;
            uint32_t bits = maxbits(source);
            if (bits != (uint32_t)width) return 1;
            __m128i* block = (__m128i*)(buf + i % 16);
            simdpackwithoutmask(source, block, bits);
            simdunpack(block, out, bits);
            if (memcmp(out, source, sizeof(source))) {
                fprintf(stderr, "simdcomp mismatch at width %d, case %d\n", width, i);
                return 1;
            }
        }
    }
    puts("simdcomp round trips passed (33 widths x 512 blocks)");
    return 0;
}
