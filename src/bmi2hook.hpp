#pragma once
#include <Headers/kern_patcher.hpp>
// Installe l'émulation BMI2 (route de user_trap). À appeler depuis le callback onPatcherLoad de Lilu.
void bmi2HookInstall(KernelPatcher &patcher);
// Écrit un rapport texte (totaux + sites les plus chauds) ; renvoie la longueur.
size_t bmi2Report(char *out, size_t cap);
