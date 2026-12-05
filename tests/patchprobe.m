// Loads the Metal driver like any Metal app, then prints its in-memory bytes at given offsets (vmaddr in the x86_64 slice).
#import <Metal/Metal.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
int main(int argc, char **argv) {
    id<MTLDevice> dev = MTLCreateSystemDefaultDevice();
    printf("device: %s\n", dev ? [[dev name] UTF8String] : "(none)");
    const char *want = argc > 1 ? argv[1] : "AppleIntelKBLGraphicsMTLDriver";
    for (uint32_t i = 0; i < _dyld_image_count(); i++) {
        const char *n = _dyld_get_image_name(i);
        if (!strstr(n, want)) continue;
        const uint8_t *base = (const uint8_t *)_dyld_get_image_header(i);
        printf("%s @ %p\n", n, base);
        for (int a = 2; a < argc; a++) {
            unsigned long off = strtoul(argv[a], NULL, 16);
            printf("%#lx:", off);
            for (int k = 0; k < 16; k++) printf(" %02x", base[off + k]);
            printf("\n");
        }
        return 0;
    }
    printf("driver not loaded\n");
    return 1;
}
