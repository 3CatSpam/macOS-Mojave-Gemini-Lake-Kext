// bmi2emu : émulation des instructions BMI2 (absentes du Celeron N4120 / Goldmont Plus) pour le code utilisateur.
// Les pilotes Metal/GL KBL d'Apple (AppleIntelKBLGraphicsMTLDriver, ...GLDriver) en contiennent ~1150 :
// shlx, shrx, sarx, bzhi, rorx, mulx, pdep, pext. Le noyau reçoit un #UD (trap 6) ; on décode l'instruction VEX,
// on calcule le résultat dans les registres sauvegardés et on avance RIP.
// Fichier sans dépendance : partagé par le kext (bmi2hook.cpp) et par le banc de test sous Rosetta (tests/).
#pragma once
#include <stdint.h>
#include <stddef.h>

namespace bmi2 {

// Registres dans l'ordre d'encodage x86 : rax rcx rdx rbx rsp rbp rsi rdi r8..r15.
struct Regs {
    uint64_t r[16];
    uint64_t rip;
    uint64_t rflags;
};

// Lecture mémoire utilisateur : renvoie false en cas de faute.
typedef bool (*ReadMem)(void *ctx, uint64_t addr, void *out, size_t n);

enum Result : int { NotBmi2 = 0, Fault = -1, Bad = -2 };

// Décode seulement : renvoie la longueur (>0), ou NotBmi2 / Bad. *op reçoit un nom court.
// Émule : renvoie la longueur et met à jour st (registres, rip, rflags pour bzhi), ou NotBmi2 / Fault / Bad.
struct Decoded {
    int len;
    const char *name;
    uint8_t map, opc, pp, w, reg, vvvv, mod, rm;
    bool memOperand;
    int64_t disp;
    int base, index; // -1 si absent ; base -2 = RIP-relatif
    uint8_t scale, imm;
};

inline int decode(const uint8_t *c, size_t avail, Decoded &d) {
    if (avail < 5 || c[0] != 0xC4) return NotBmi2;
    uint8_t b1 = c[1], b2 = c[2];
    uint8_t R = !((b1 >> 7) & 1), X = !((b1 >> 6) & 1), B = !((b1 >> 5) & 1);
    d.map = b1 & 0x1F;
    d.w = (b2 >> 7) & 1;
    d.vvvv = (~b2 >> 3) & 0xF;
    uint8_t L = (b2 >> 2) & 1;
    d.pp = b2 & 3;
    d.opc = c[3];
    if (L) return NotBmi2;
    // Identification
    d.name = nullptr;
    if (d.map == 2 && d.opc == 0xF7) d.name = d.pp == 1 ? "shlx" : d.pp == 2 ? "sarx" : d.pp == 3 ? "shrx" : nullptr;
    else if (d.map == 2 && d.opc == 0xF5) d.name = d.pp == 0 ? "bzhi" : d.pp == 3 ? "pdep" : d.pp == 2 ? "pext" : nullptr;
    else if (d.map == 2 && d.opc == 0xF6 && d.pp == 3) d.name = "mulx";
    else if (d.map == 3 && d.opc == 0xF0 && d.pp == 3) d.name = "rorx";
    if (!d.name) return NotBmi2;
    size_t i = 4;
    uint8_t modrm = c[i++];
    d.mod = modrm >> 6;
    d.reg = static_cast<uint8_t>(((modrm >> 3) & 7) | (R << 3));
    uint8_t rm = modrm & 7;
    d.base = d.index = -1; d.scale = 0; d.disp = 0; d.memOperand = d.mod != 3;
    if (d.mod == 3) {
        d.rm = static_cast<uint8_t>(rm | (B << 3));
    } else {
        d.rm = rm;
        if (rm == 4) {
            if (i >= avail) return Bad;
            uint8_t sib = c[i++];
            d.scale = static_cast<uint8_t>(1u << (sib >> 6));
            uint8_t idx = static_cast<uint8_t>(((sib >> 3) & 7) | (X << 3));
            d.index = idx == 4 ? -1 : idx;
            uint8_t base = sib & 7;
            if (base == 5 && d.mod == 0) { d.base = -1; if (i + 4 > avail) return Bad; d.disp = static_cast<int32_t>(c[i] | c[i + 1] << 8 | c[i + 2] << 16 | (uint32_t)c[i + 3] << 24); i += 4; }
            else d.base = base | (B << 3);
        } else if (rm == 5 && d.mod == 0) {
            d.base = -2;
            if (i + 4 > avail) return Bad;
            d.disp = static_cast<int32_t>(c[i] | c[i + 1] << 8 | c[i + 2] << 16 | (uint32_t)c[i + 3] << 24); i += 4;
        } else {
            d.base = rm | (B << 3);
        }
        if (d.mod == 1) { if (i >= avail) return Bad; d.disp = static_cast<int8_t>(c[i++]); }
        else if (d.mod == 2) { if (i + 4 > avail) return Bad; d.disp = static_cast<int32_t>(c[i] | c[i + 1] << 8 | c[i + 2] << 16 | (uint32_t)c[i + 3] << 24); i += 4; }
    }
    d.imm = 0;
    if (d.map == 3) { if (i >= avail) return Bad; d.imm = c[i++]; }
    d.len = static_cast<int>(i);
    return d.len;
}

inline uint64_t pdep64(uint64_t src, uint64_t mask) {
    uint64_t r = 0;
    for (uint64_t bb = 1; mask; bb <<= 1) { if (src & bb) r |= mask & (0 - mask); mask &= mask - 1; }
    return r;
}
inline uint64_t pext64(uint64_t src, uint64_t mask) {
    uint64_t r = 0;
    for (uint64_t bb = 1; mask; bb <<= 1) { if (src & mask & (0 - mask)) r |= bb; mask &= mask - 1; }
    return r;
}

inline int emulate(const uint8_t *code, size_t avail, Regs &st, ReadMem rd, void *ctx, Decoded *out = nullptr) {
    Decoded d;
    int len = decode(code, avail, d);
    if (len <= 0) return len;
    if (out) *out = d;
    const unsigned n = d.w ? 64 : 32;
    const uint64_t m = d.w ? ~0ULL : 0xFFFFFFFFULL;
    // Opérande r/m
    uint64_t rmv;
    if (!d.memOperand) {
        rmv = st.r[d.rm] & m;
    } else {
        uint64_t a = 0;
        if (d.base == -2) a = st.rip + static_cast<uint64_t>(len);
        else if (d.base >= 0) a = st.r[d.base];
        if (d.index >= 0) a += st.r[d.index] * d.scale;
        a += static_cast<uint64_t>(d.disp);
        rmv = 0;
        if (!rd(ctx, a, &rmv, n / 8)) return Fault;
        rmv &= m;
    }
    uint64_t v = st.r[d.vvvv] & m;
    auto put = [&](uint8_t r, uint64_t val) { st.r[r] = val & m; };  // 32 bits : zéro-extension
    if (d.map == 2 && d.opc == 0xF7) {
        unsigned cnt = static_cast<unsigned>(v & (n - 1));
        uint64_t res;
        if (d.pp == 1) res = rmv << cnt;
        else if (d.pp == 3) res = rmv >> cnt;
        else res = d.w ? static_cast<uint64_t>(static_cast<int64_t>(rmv) >> cnt)
                       : static_cast<uint64_t>(static_cast<uint32_t>(static_cast<int32_t>(static_cast<uint32_t>(rmv)) >> cnt));
        put(d.reg, res);
    } else if (d.map == 2 && d.opc == 0xF5 && d.pp == 0) {  // bzhi
        unsigned idx = static_cast<unsigned>(v & 0xFF);
        uint64_t res = rmv;
        bool cf = idx >= n;
        if (!cf) res = idx == 0 ? 0 : (rmv & ((idx == 64) ? ~0ULL : ((1ULL << idx) - 1)));
        res &= m;
        put(d.reg, res);
        uint64_t f = st.rflags & ~((1ULL << 0) | (1ULL << 6) | (1ULL << 7) | (1ULL << 11));
        if (cf) f |= 1ULL << 0;
        if (res == 0) f |= 1ULL << 6;
        if ((res >> (n - 1)) & 1) f |= 1ULL << 7;
        st.rflags = f;  // OF = 0 ; AF/PF indéfinis (conservés)
    } else if (d.map == 2 && d.opc == 0xF5) {  // pdep / pext : src = vvvv, masque = r/m
        put(d.reg, d.pp == 3 ? pdep64(v, rmv) : pext64(v, rmv));
    } else if (d.map == 2 && d.opc == 0xF6) {  // mulx : rdx * r/m -> reg:vvvv (haut:bas)
        uint64_t a = st.r[2] & m, hi, lo;
        if (d.w) { unsigned __int128 p = static_cast<unsigned __int128>(a) * rmv; hi = static_cast<uint64_t>(p >> 64); lo = static_cast<uint64_t>(p); }
        else { uint64_t p = a * rmv; hi = p >> 32; lo = p & 0xFFFFFFFFULL; }
        put(d.vvvv, lo);
        put(d.reg, hi);  // si reg == vvvv, le haut gagne (comportement Intel)
    } else {  // rorx
        unsigned cnt = d.imm & (n - 1);
        uint64_t res = cnt ? ((rmv >> cnt) | (rmv << (n - cnt))) : rmv;
        put(d.reg, res);
    }
    st.rip += static_cast<uint64_t>(len);
    return len;
}

} // namespace bmi2
