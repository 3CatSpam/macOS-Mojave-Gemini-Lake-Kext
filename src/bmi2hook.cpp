// bmi2hook : branche bmi2emu.hpp sur le noyau. On route user_trap (xnu-4903, 18A391) ; pour un #UD (trap 6)
// d'un processus 64 bits dont l'instruction est BMI2, on émule et on rend la main au processus sans signal.
// Sinon on appelle le user_trap d'origine (SIGILL normal).
// Layout x86_saved_state vérifié sur le désassemblage de user_trap du noyau 18A391 :
//   flavor +0x0 (15 = 64 bits), cr2 +0x40, isf.trapno +0xa0, isf.err +0xb0, isf.rip +0xb8.
// Boot-arg : -glkfbnobmi2 (désactive). Statistiques par adresse dans glkfb-TTT-bmi2.txt (via glkdiag).
#include <Headers/kern_api.hpp>
#include <IOKit/IOLib.h>
#include <libkern/OSAtomic.h>
#include <sys/proc.h>
#include "bmi2emu.hpp"
#include "bmi2hook.hpp"

#include <sys/systm.h>
#include <sys/sysctl.h>
#include <UserNotification/KUNCUserNotifications.h>
extern "C" boolean_t ml_set_interrupts_enabled(boolean_t enable);

namespace {

struct Isf64 {
    uint16_t trapno, cpu;
    uint32_t _pad;
    uint64_t trapfn, err, rip, cs, rflags, rsp, ss;
};
struct SavedState64 {
    uint64_t rdi, rsi, rdx, r10, r8, r9, cr2, r15, r14, r13, r12, r11, rbp, rbx, rcx, rax;
    uint32_t gs, fs, ds, es;
    Isf64 isf;
};
struct SavedState {
    uint32_t flavor;
    uint32_t _pad[3];
    SavedState64 ss64;
};
static_assert(__builtin_offsetof(SavedState, ss64.cr2) == 0x40, "layout cr2");
static_assert(__builtin_offsetof(SavedState, ss64.isf.trapno) == 0xa0, "layout trapno");
static_assert(__builtin_offsetof(SavedState, ss64.isf.err) == 0xb0, "layout err");
static_assert(__builtin_offsetof(SavedState, ss64.isf.rip) == 0xb8, "layout rip");

mach_vm_address_t orgUserTrap {0};
bool enabled {false};

// Statistiques
volatile SInt64 total {0}, faults {0}, notBmi2 {0};
struct Site { volatile uint64_t rip; volatile SInt64 count; char op[6]; char proc[20]; };
const size_t nSites = 1024;
Site sites[nSites];

void account(uint64_t rip, const char *op) {
    SInt64 t = OSIncrementAtomic64(&total) + 1;
    size_t h = (rip >> 2) * 0x9E3779B97F4A7C15ULL >> 54;  // 10 bits
    for (size_t k = 0; k < 16; k++) {
        Site &s = sites[(h + k) % nSites];
        uint64_t cur = s.rip;
        if (cur == rip) { OSIncrementAtomic64(&s.count); return; }
        if (cur == 0 && OSCompareAndSwap64(0, rip, reinterpret_cast<volatile UInt64 *>(&s.rip))) {
            strlcpy(s.op, op, sizeof(s.op));
            proc_selfname(s.proc, sizeof(s.proc));
            OSIncrementAtomic64(&s.count);
            if (t <= 64 || (t & (t - 1)) == 0)
                SYSLOG("bmi2", "nouveau site %s @%llx (%s), total %lld", op, rip, s.proc, t);
            return;
        }
    }
    if ((t & (t - 1)) == 0) SYSLOG("bmi2", "total %lld (table des sites pleine)", t);
}

// 2.3 : détecteur AVX. Le N4120 n'a ni AVX ni AVX2 ni AVX-512 : une instruction VEX (C4/C5) ou EVEX (62) qui n'est pas du BMI2
// lève #UD et l'appli va mourir (SIGILL). On le journalise et on affiche une fenêtre une fois par appli et par boot.
// Coût nul en usage normal : ce code ne tourne que sur le chemin #UD, juste avant le plantage. -glkfbnoavxalert : journal seul.
char avxNames[16][32];
volatile SInt32 avxCount {0}, avxBusy {0};
char avxPending[32];
const char *avxIsa {"AVX"};
thread_call_t avxCall {nullptr};

void avxNotify(thread_call_param_t, thread_call_param_t) {
    char hdr[96], msg[480];
    snprintf(hdr, sizeof(hdr), "%s needs %s", avxPending, avxIsa);
    snprintf(msg, sizeof(msg), "\"%s\" tried to use %s instructions. This processor (Intel Celeron N4120, Gemini Lake) "
             "does not have them, so the app is about to quit.\n\nLook for a version of the app that does not require %s "
             "(usually an older release).", avxPending, avxIsa, avxIsa);
    KUNCUserNotificationDisplayNotice(0, kKUNCStopAlertLevel, nullptr, nullptr, nullptr, hdr, msg, const_cast<char *>("OK"));
    OSCompareAndSwap(1, 0, &avxBusy);
}

void avxDetected(uint64_t rip, uint8_t op, const char *isa) {
    char name[32] {};
    proc_selfname(name, sizeof(name));
    SInt32 n = avxCount < 16 ? avxCount : 16;
    for (SInt32 i = 0; i < n; i++) if (!strncmp(avxNames[i], name, sizeof(name))) return;   // déjà signalé
    SInt32 k = OSIncrementAtomic(&avxCount);
    if (k < 16) strlcpy(avxNames[k], name, sizeof(avxNames[k]));
    SYSLOG("glkfb", "%s : %s @%llx (octet %02x) : jeu d'instructions absent de ce processeur -> SIGILL", isa, name, rip, op);
    if (!avxCall || !OSCompareAndSwap(0, 1, &avxBusy)) return;
    strlcpy(avxPending, name, sizeof(avxPending));
    avxIsa = isa;
    if (!thread_call_enter(avxCall)) { /* déjà en file */ }
}

// Premier octet après les préfixes segment / taille d'adresse ; C4/C5 (VEX) ou 62 (EVEX) en mode 64 bits.
uint8_t vexByte(const uint8_t *c, size_t n) {
    size_t i = 0;
    while (i < n && (c[i] == 0x26 || c[i] == 0x2E || c[i] == 0x36 || c[i] == 0x3E || c[i] == 0x64 || c[i] == 0x65 || c[i] == 0x67)) i++;
    return i < n ? c[i] : 0;
}
inline bool isVex(uint8_t b) { return b == 0xC4 || b == 0xC5 || b == 0x62; }
// Nom du jeu d'instructions : EVEX = AVX-512 ; VEX carte 0F38 F2-F7 / 0F3A F0 = famille BMI (BMI1 non émulé) ; sinon AVX.
const char *isaOf(const uint8_t *c, size_t n) {
    size_t i = 0;
    while (i < n && !isVex(c[i])) i++;
    if (i >= n || c[i] == 0x62) return "AVX-512";
    if (c[i] == 0xC5 || i + 3 >= n) return "AVX";
    uint8_t map = c[i + 1] & 0x1F, op = c[i + 3];
    if ((map == 2 && op >= 0xF2 && op <= 0xF7) || (map == 3 && op == 0xF0)) return "BMI1";
    return "AVX";
}

bool readUser(void *, uint64_t addr, void *out, size_t n) { return copyin(static_cast<user_addr_t>(addr), out, n) == 0; }

bool tryEmulate(SavedState64 &s) {
    uint8_t code[16];
    size_t got = 0;
    static const size_t wants[] {16, 10, 9, 8, 7, 6, 5};
    for (size_t want : wants) {
        if (copyin(static_cast<user_addr_t>(s.isf.rip), code, want) == 0) { got = want; break; }
    }
    if (got < 5 || code[0] != 0xC4) {
        OSIncrementAtomic64(&notBmi2);
        if (got && isVex(vexByte(code, got))) avxDetected(s.isf.rip, vexByte(code, got), isaOf(code, got));
        return false;
    }
    bmi2::Regs st;
    st.r[0] = s.rax; st.r[1] = s.rcx; st.r[2] = s.rdx; st.r[3] = s.rbx;
    st.r[4] = s.isf.rsp; st.r[5] = s.rbp; st.r[6] = s.rsi; st.r[7] = s.rdi;
    st.r[8] = s.r8; st.r[9] = s.r9; st.r[10] = s.r10; st.r[11] = s.r11;
    st.r[12] = s.r12; st.r[13] = s.r13; st.r[14] = s.r14; st.r[15] = s.r15;
    st.rip = s.isf.rip; st.rflags = s.isf.rflags;
    bmi2::Decoded d;
    int r = bmi2::emulate(code, got, st, readUser, nullptr, &d);
    if (r == bmi2::Fault) { OSIncrementAtomic64(&faults); return false; }
    if (r <= 0) { OSIncrementAtomic64(&notBmi2); avxDetected(s.isf.rip, code[0], isaOf(code, got)); return false; }
    s.rax = st.r[0]; s.rcx = st.r[1]; s.rdx = st.r[2]; s.rbx = st.r[3];
    s.isf.rsp = st.r[4]; s.rbp = st.r[5]; s.rsi = st.r[6]; s.rdi = st.r[7];
    s.r8 = st.r[8]; s.r9 = st.r[9]; s.r10 = st.r[10]; s.r11 = st.r[11];
    s.r12 = st.r[12]; s.r13 = st.r[13]; s.r14 = st.r[14]; s.r15 = st.r[15];
    s.isf.rflags = (s.isf.rflags & ~0x8C1ULL) | (st.rflags & 0x8C1ULL);  // seuls CF ZF SF OF peuvent changer
    account(s.isf.rip, d.name);
    s.isf.rip = st.rip;
    return true;
}

void wUserTrap(SavedState *state) {
    if (enabled && state && state->flavor == 15 && state->ss64.isf.trapno == 6) {
        // user_trap fait lui-même « sti » avant de traiter le trap ; copyin peut prendre une faute de page.
        ml_set_interrupts_enabled(TRUE);
        if (tryEmulate(state->ss64)) return;
    }
    reinterpret_cast<void (*)(SavedState *)>(orgUserTrap)(state);
}

} // namespace

// 2.2 : statistiques lisibles sans diagnostic : sysctl debug.glkfb_bmi2 (lecture seule, rapport texte de bmi2Report).
static int sysctlBmi2(struct sysctl_oid *, void *, int, struct sysctl_req *req) {
    const size_t cap = 8192;
    auto buf = static_cast<char *>(IOMalloc(cap));
    if (!buf) return ENOMEM;
    size_t n = bmi2Report(buf, cap);
    buf[n] = 0;
    int err = SYSCTL_OUT(req, buf, n + 1);
    IOFree(buf, cap);
    return err;
}
SYSCTL_PROC(_debug, OID_AUTO, glkfb_bmi2, CTLTYPE_STRING | CTLFLAG_RD | CTLFLAG_LOCKED, nullptr, 0, sysctlBmi2, "A",
            "GLKFBPatch : emulation BMI2 (totaux, sites les plus chauds)");

void bmi2HookInstall(KernelPatcher &patcher) {
    if (checkKernelArgument("-glkfbnobmi2")) { SYSLOG("bmi2", "desactive (-glkfbnobmi2)"); return; }
    KernelPatcher::RouteRequest req("_user_trap", wUserTrap, orgUserTrap);
    patcher.clearError();
    if (patcher.routeMultipleLong(KernelPatcher::KernelID, &req, 1)) {
        enabled = true;
        SYSLOG("bmi2", "user_trap route : emulation BMI2 active");
        sysctl_register_oid(&sysctl__debug_glkfb_bmi2);
        if (!checkKernelArgument("-glkfbnoavxalert")) avxCall = thread_call_allocate(avxNotify, nullptr);
    } else {
        SYSLOG("bmi2", "ECHEC route user_trap (err %d) : pas d'emulation", static_cast<int>(patcher.getError()));
    }
    patcher.clearError();
}

size_t bmi2Report(char *out, size_t cap) {
    size_t len = 0;
    auto add = [&](const char *fmt, auto... a) {
        if (len + 1 >= cap) return;
        int n = snprintf(out + len, cap - len, fmt, a...);
        if (n > 0) len = (len + static_cast<size_t>(n) < cap) ? len + static_cast<size_t>(n) : cap - 1;
    };
    // 1.7 : on affiche aussi la somme des compteurs par site (Codex a vu « total 0 » avec des sites non nuls en fb10).
    long long sum = 0, nused = 0;
    for (size_t i = 0; i < nSites; i++) if (sites[i].rip) { sum += sites[i].count; nused++; }
    add("emulation BMI2 : %s ; total %lld (compteur global), %lld (somme de %lld sites) ; fautes memoire %lld, #UD non BMI2 %lld\n",
        enabled ? "active" : "inactive", static_cast<long long>(OSAddAtomic64(0, &total)), sum, nused,
        static_cast<long long>(faults), static_cast<long long>(notBmi2));
    // Sites triés grossièrement : on imprime ceux > 0, les plus chauds d'abord (sélection simple, 64 max).
    bool used[nSites] {};
    for (int k = 0; k < 64; k++) {
        size_t best = nSites; SInt64 bc = 0;
        for (size_t i = 0; i < nSites; i++) if (!used[i] && sites[i].rip && sites[i].count > bc) { bc = sites[i].count; best = i; }
        if (best == nSites) break;
        used[best] = true;
        add("%12lld  %-5s @%016llx  %s\n", static_cast<long long>(bc), sites[best].op, static_cast<unsigned long long>(sites[best].rip), sites[best].proc);
    }
    return len;
}
