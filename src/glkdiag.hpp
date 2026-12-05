#pragma once
// Démarre le diagnostic différé de l'affichage (voir glkdiag.cpp).
void glkDiagStart();
#include <Headers/kern_patcher.hpp>
// 2.0 : résultat d'onProcLoad pour le patch IGC (-glkfbigc), défini dans GLKFBPatch.cpp ; -1 = non demandé.
extern int glkIgcStatus;
// Route les fonctions tracées du FB KBL (à appeler au chargement du FB, après les patches).
void glkDiagRoute(KernelPatcher &patcher, size_t index, mach_vm_address_t address, size_t size);
// 1.6 : trace la topologie GT vue par l'accélérateur KBL (getGPUInfo / initHardwareCaps). Appeler au chargement de l'accel.
void glkDiagRouteAccel(KernelPatcher &patcher, size_t index, mach_vm_address_t address, size_t size);
