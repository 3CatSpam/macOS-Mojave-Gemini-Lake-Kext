// avxtest : exécute UNE instruction AVX (vaddps). Sur le N4120 : SIGILL attendu, et GLKFBPatch 2.3 doit afficher sa fenêtre.
#include <stdio.h>
int main(void) {
    printf("running one AVX instruction...\n"); fflush(stdout);
    __asm__ volatile("vaddps %%ymm1, %%ymm1, %%ymm0" ::: "xmm0", "xmm1");
    printf("no crash: AVX present?\n");
    return 0;
}
