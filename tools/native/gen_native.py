#!/usr/bin/env python3
"""
gen_native.py — GLKFBPatch 2.2 : remplace des instructions BMI2 des pilotes KBL (GL, Metal) par du code natif.
Le Celeron N4120 n'a pas BMI2 : chaque shlx/bzhi/... coûte un #UD émulé par le noyau (bmi2hook). Sur les sites chauds,
on réécrit une petite fenêtre d'instructions en code natif de même longueur (UserPatcher de Lilu, motif unique, dans une page).

Deux sources de fenêtres :
  1. automatiques : shlx/shrx/sarx dont le compteur est %rcx (ou dst==src), rorx -> forme native + NOP (bmi2scan.py) ;
  2. manuelles (MANUAL ci-dessous) : idiome « insertion de champ » movb $N + bzhi + or, réécrit en shl/shrd, et bts.
Chaque fenêtre est vérifiée :
  - statiquement : bornes d'instructions, aucune cible de saut à l'intérieur (sauf le début), pas de saut dedans, une seule page,
    motif unique dans __TEXT,__text (contexte étendu si besoin) ;
  - dynamiquement : original et remplacement exécutés sous Rosetta sur des états aléatoires, comparaison des registres vivants,
    de la mémoire et des drapeaux (si vivants).
Sortie : native_patches.hpp (tableaux BinaryModPatch) + native_report.txt.
"""
import os, re, sys, json, subprocess, random, struct, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
APPLE = os.environ.get('GLK_APPLE', os.path.join(HERE, '..', '..', 'apple'))
W = os.path.join(APPLE, 'work') + '/'
sys.path.insert(0, HERE)
os.environ.setdefault('NATIVE_WORK', W)
from bmi2scan import load, scan, R64, R32

REGS = R64
# Fenêtres manuelles. start/end : adresses (vmaddr == offset dans la tranche). asm : remplacement (AT&T).
# dead : registres non vivants après la fenêtre (vérifié à la main dans le désassemblage, voir commentaire).
# flags : 'dead' si les drapeaux sont réécrits avant toute lecture. base : registres de base mémoire (pointés vers un tampon).
# fix : contraintes d'entrée (valeur fixe, ou 'lt32', ou 'low8=0x3c').
MANUAL = {
 'GL': [
  # 0x15d25..0x15d3e : rcx = (ecx>>5)<<37 (ou 0 via 0x15d2f) ; mem(rsi) = (mem & bas37) | rcx ; rax = résultat. rcx réécrit à 0x15d45.
  dict(start=0x15d25, end=0x15d3e, asm='''
        nop; nop; nop; nop
        movq -0x30(%rbp), %rsi
        jmp 1f
        xorl %ecx, %ecx
     1: shlq $27, (%rsi)
        shrdq $27, %rcx, (%rsi)
        movq (%rsi), %rax''', dead=['rcx'], flags='dead', base=['rsi','rbp'], note='bitfield 37 (rcx X non décalé)',
       entries=[0x15d2f, 0x15d31], test_from=0x15d31, test_orig_prefix='shlq $37, %rcx', pre={'rcx': 'x27'}),
  # 0x150c4..0x150dd : epilogue ensuite (addq/pop/ret) : rcx, drapeaux morts.
  dict(start=0x150c4, end=0x150dd, asm='''
        shlq $26, 0x69cc(%r15)
        shrdq $26, %rcx, 0x69cc(%r15)
        movq 0x69cc(%r15), %rax''', dead=['rcx'], flags='dead', base=['r15'], pre={'rcx': 'x26'}, note='bitfield 38'),
  # 0x24c0e..0x24c28 : rcx = setne<<63 ; mem(rdi+0x67a0) bit 63 = cl. rcx : relu ? -> vérifié : xorl/cmpl/setne %bl ensuite, rcx mort.
  dict(start=0x24c0e, end=0x24c28, asm='''
        shlq $1, 0x67a0(%rdi)
        shrdq $1, %rcx, 0x67a0(%rdi)
        movq 0x67a0(%rdi), %rsi''', dead=['rcx'], flags='dead', base=['rdi'], pre={'rcx': 'x1'}, note='bitfield 63'),
  # 0xe295..0xe2ae : rcx = (mem(rbp-0x838) & bas48) | rax<<48 -> mem(rbp-0x898). rax réécrit à 0xe2ae.
  dict(start=0xe295, end=0xe2ae, asm='''
        movq -0x838(%rbp), %rcx
        shlq $16, %rcx
        shrdq $16, %rax, %rcx
        movq %rcx, -0x898(%rbp)''', dead=['rax'], flags='dead', base=['rbp'], note='bitfield 48'),
  # 0x15a87..0x15a95 : r8 = (rbx & bas62) | rax<<62. rax réécrit à 0x15aa0 ; cl (index) mort ?
  dict(start=0x15a87, end=0x15a95, asm='''
        movq %rbx, %r8
        shlq $2, %r8
        shrdq $2, %rax, %r8''', dead=['rax','rcx'], flags='dead', base=[], note='bitfield 62'),
  # 0x24f16..0x24f25 : rdx = (rdx & bas60) | rbx<<60 ; r13b doit rester 0x3c (relu à 0x251a1). rbx réécrit à 0x24f39.
  dict(start=0x24f16, end=0x24f25, asm='''
        movb $0x3c, %r13b
        shlq $4, %rdx
        shrdq $4, %rbx, %rdx''', dead=['rbx'], flags='dead', base=[], note='bitfield 60 (a)'),
  # 0x251a1..0x251b3 : rsi = (rbx & bas60) | ebx'<<60, r13b == 0x3c (seule écriture de r13 dans la fonction : 0x24f1a).
  dict(start=0x251a1, end=0x251b3, asm='''
        movq %rbx, %rsi
        movl 0x108(%rax), %ebx
        shlq $4, %rsi
        shrdq $4, %rbx, %rsi''', dead=['rbx'], flags='dead', base=['rax'], fix={'r13': 'low8=0x3c'}, note='bitfield 60 (b)'),
  # 0x161ae..0x161b8 : edx = 1 << (popcnt & 31) ; ebx réécrit à 0x161be (movzbl %dl,%ebx).
  dict(start=0x161ae, end=0x161b8, asm='''
        xorl %ebx, %ebx
        btsl %edx, %ebx
        movl %ebx, %edx
        nop; nop; nop''', dead=['rbx'], flags='dead', base=[], note='1<<n via bts'),
  # 0x16bbf..0x16bc7 : -0x68(rbp) |= 1 << r15d ; r8d == 1 (0x16a07), r15d < 32 (compte des bits d'un masque 32 bits).
  # ecx réécrit à 0x16bca. CF : incl ne le lit pas, andl à 0x16bd7 le réécrit.
  dict(start=0x16bbf, end=0x16bc7, asm='''
        btsl %r15d, -0x68(%rbp)
        nop; nop; nop''', dead=['rcx'], flags='dead', base=['rbp'], fix={'r8': 1, 'r15': 'lt32'}, note='or 1<<i via bts mem'),
  # 0x212f64..0x212f6c : rax |= rbx << cl ; rcx réécrit à 0x212f73 ; rbx relu ? -> on n'y touche pas : shl sur une copie.
  # 0x21303c..0x213047 : r11 = (r11 & rbx) | r10 << cl ; rcx réécrit à 0x213058 ; r10 mort ensuite (vérifié par le test 'dead').
  dict(start=0x21303c, end=0x213047, asm='''
        shlq %cl, %r10
        andq %rbx, %r11
        orq %r10, %r11
        nop; nop''', dead=['rcx','r10'], flags='dead', base=[], note='shlx dst=rcx'),
  # 2.3 — 0x212f64..0x212f6c : rax |= rbx << cl ; rbx et rcx morts ensuite (live.py : rbx réécrit, rcx réécrit à 0x212f73).
  dict(start=0x212f64, end=0x212f6c, asm='''
        shlq %cl, %rbx
        orq %rbx, %rax
        nop; nop''', dead=['rbx','rcx'], flags='dead', base=[], note='shlx rcx=rbx<<cl'),
  # 2.3 — 0x24754..0x24780 : champ 38 bits (bzhi 38 + or X<<38) ; rax gardé non décalé + shrd. rax, rdx morts (live.py).
  dict(start=0x24754, end=0x24780, asm='''
        movabsq $-0x100000000, %r8
        movabsq $0x7fffffff00000000, %rsi
        andq %rcx, %rsi
        andq %r8, %rcx
        movq 0x6598(%rbx), %r11
        shlq $26, %r11
        shrdq $26, %rax, %r11''', dead=['rax','rdx'], flags='dead', base=['rbx'], note='bitfield 38 (r11)'),
 ],
 'MTL': [
  # 2.3 — WindowServer (pilote Metal). Vivacité vérifiée avec live.py (drapeaux morts partout).
  # 0x1d846..0x1d852 : eax = (ecx != edx) << esi ; entrée directe en 0x1d84d (même décalage dans le nouveau code) ; rcx mort (ret).
  dict(start=0x1d846, end=0x1d852, asm='''
        xorl %eax, %eax
        cmpl %ecx, %edx
        setne %al
        movl %esi, %ecx
        shll %cl, %eax
        nop''', dead=['rcx'], flags='dead', base=[], entries=[0x1d84d], test_from=0x1d84d, note='1<<n esi (cl)'),
  dict(start=0x234ee, end=0x234fa, asm='''
        xorl %eax, %eax
        btsl %r15d, %eax
        cltq
        nop
        nop
        nop
        nop''', dead=[], flags='dead', base=[], note='1<<r15d cltq'),
  dict(start=0x27ee1, end=0x27eed, asm='''
        xorl %eax, %eax
        btsl %r14d, %eax
        cltq
        nop
        nop
        nop
        nop''', dead=[], flags='dead', base=[], note='1<<r14d cltq'),
  dict(start=0x2a61e, end=0x2a62a, asm='''
        xorl %eax, %eax
        btsl %r15d, %eax
        cltq
        nop
        nop
        nop
        nop''', dead=[], flags='dead', base=[], note='1<<r15d cltq'),
  dict(start=0x2aaf9, end=0x2ab05, asm='''
        xorl %eax, %eax
        btsl %r14d, %eax
        cltq
        nop
        nop
        nop
        nop''', dead=[], flags='dead', base=[], note='1<<r14d cltq'),
  dict(start=0x2aa6f, end=0x2aa79, asm='''
        xorl %eax, %eax
        btsl %r14d, %eax
        nop
        nop
        nop
        nop''', dead=[], flags='dead', base=[], note='1<<r14d'),
  dict(start=0x1b652, end=0x1b65c, asm='''
        xorl %eax, %eax
        btsl %r14d, %eax
        nop
        nop
        nop
        nop''', dead=[], flags='dead', base=[], note='1<<r14d'),
  # 0x6d87f..0x6d889 : ebx = 1 << r12d ; ecx (=1) mort sur les deux chemins.
  dict(start=0x6d87f, end=0x6d889, asm='''
        xorl %ebx, %ebx
        btsl %r12d, %ebx
        nop; nop; nop; nop''', dead=['rcx'], flags='dead', base=[], note='1<<r12d'),
  # 0x2a6b3..0x2a6c0 : rcx = (long)(1 << ecx), edx = 1 gardé.
  dict(start=0x2a6b3, end=0x2a6c0, asm='''
        xorl %edx, %edx
        btsl %ecx, %edx
        movslq %edx, %rcx
        movl $1, %edx''', dead=[], flags='dead', base=[], note='1<<ecx movslq'),
  # 0x24505..0x24516 : (rcx) = ((rcx) & bas38) | rax<<38 ; rax mort (réécrit en 0x24516).
  dict(start=0x24505, end=0x24516, asm='''
        movq (%rcx), %rdx
        shlq $26, %rdx
        shrdq $26, %rax, %rdx
        movq %rdx, (%rcx)
        nop; nop''', dead=['rax'], flags='dead', base=['rcx'], note='bitfield 38 (a)'),
  # 0x267b4..0x267c2 : rdx = ((rcx) & bas38) | rax<<38 ; rax réécrit en 0x267c2.
  dict(start=0x267b4, end=0x267c2, asm='''
        movq (%rcx), %rdx
        shlq $26, %rdx
        shrdq $26, %rax, %rdx
        nop; nop''', dead=['rax'], flags='dead', base=['rcx'], note='bitfield 38 (b)'),
  # 0x262f8..0x2630f : rbx &= haut32 (shr/shl au lieu de movabs+and), rdx = (r11 & bas38) | rcx (rcx déjà décalé, gardé).
  dict(start=0x262f8, end=0x2630f, asm='''
        shrq $32, %rbx
        shlq $32, %rbx
        movq %r11, %rdx
        shlq $26, %rdx
        shrq $26, %rdx
        orq %rcx, %rdx''', dead=[], flags='dead', base=[], note='bitfield 38 (c)'),
  # 0x26c20..0x26c28 : r12d |= r8d << ebx avec r8d = 1 (0x26bfa, jamais réécrit dans la boucle) ; ebx mort.
  dict(start=0x26c20, end=0x26c28, asm='''
        btsl %ebx, %r12d
        nop; nop; nop; nop''', dead=['rbx'], flags='dead', base=[], fix={'r8': 1}, note='r12 |= 1<<ebx'),
  # 0x11833..0x11889 : boucle entière (6 sarx/shlx par tour, ~24 % des traps de WindowServer). Compteur i dans ecx (pour cl),
  # masque 1<<i dans edi (rôles échangés) ; les décalages par eax/esi passent par xchg avec ecx. Sortie : ret (rcx, rdi morts).
  # r8d < 32 dans le test : au-delà de 2^30 la boucle d'origine ne termine pas.
  dict(start=0x11833, end=0x11889, asm='''
        xorl %ecx, %ecx
        movl $1, %edi
     1: movl %edi, %ebx
        andl %r11d, %ebx
        movl %edx, %esi
        andl %ebx, %esi
        addl %eax, %esi
        sarl %cl, %ebx
        movl %ebx, %eax
        xorl $1, %eax
        xchgl %eax, %ecx
        shll %cl, %edx
        xchgl %eax, %ecx
        movl %edi, %ebx
        andl %r14d, %ebx
        movl %ebx, %eax
        sarl %cl, %eax
        andl %r9d, %ebx
        addl %esi, %ebx
        xorl $1, %eax
        xchgl %eax, %ecx
        shll %cl, %r9d
        xchgl %eax, %ecx
        movl %edi, %eax
        andl %r15d, %eax
        movl %eax, %esi
        sarl %cl, %esi
        andl %r10d, %eax
        addl %ebx, %eax
        xorl $1, %esi
        xchgl %esi, %ecx
        shll %cl, %r10d
        xchgl %esi, %ecx
        incl %ecx
        addl %edi, %edi
        cmpl %r8d, %edi
        jl 1b''', dead=['rcx','rdi'], flags='dead', base=[], fix={'r8': 'lt32'}, self_loop=True, note='boucle 6 bmi2'),
 ],
}

def sh(cmd, **kw):
    return subprocess.run(cmd, shell=True, check=True, capture_output=True, text=True, **kw).stdout

def assemble(asm):
    with tempfile.TemporaryDirectory() as d:
        open(d+'/a.s','w').write('.text\n_x:\n'+asm+'\n')
        sh(f'clang -arch x86_64 -c {d}/a.s -o {d}/a.o')
        out = sh(f'otool -t {d}/a.o')
    bs = bytearray()
    for l in out.splitlines()[2:]:
        p = l.split()
        if len(p) >= 2 and re.fullmatch(r'[0-9a-f]{8,16}', p[0]): bs += bytes(int(x,16) for x in p[1:])
    return bytes(bs)

def text_info(name):
    out = sh(f'otool -l {W}{name}.bin')
    m = re.search(r'sectname __text\s+segname __TEXT\s+addr (0x[0-9a-f]+)\s+size (0x[0-9a-f]+)\s+offset (\d+)', out)
    return int(m.group(1),16), int(m.group(2),16), int(m.group(3))

def branch_targets(ins):
    t = set()
    for a,b,m,o in ins:
        if m.startswith('j') and re.match(r'^0x[0-9a-f]+$', o.strip()):
            t.add(int(o,16))
    return t

class Bin:
    def __init__(self, name):
        self.name = name
        self.ins, self.res = scan(name)
        self.idx = {a:i for i,(a,b,m,o) in enumerate(self.ins)}
        self.data = open(W+name+'.bin','rb').read()
        self.taddr, self.tsize, self.toff = text_info(name)
        self.targets = branch_targets(self.ins)
        self.text = self.data[self.toff:self.toff+self.tsize]
    def off(self, a): return a - self.taddr + self.toff
    def bytes_at(self, a, n): return self.data[self.off(a):self.off(a)+n]

def check_window(B, w, new):
    s, e = w['start'], w['end']
    if s not in B.idx or e not in B.idx: return 'bornes hors instruction'
    if len(new) > e - s: return f'trop long ({len(new)} > {e-s})'
    allowed = set(w.get('entries', []))
    if w.get('self_loop'):
        for a_, b_, m_, o_ in B.ins:
            mt = re.match(r'0x([0-9a-f]+)$', o_.strip()) if (m_.startswith('j') or m_.startswith('call')) else None
            if mt and s < int(mt.group(1), 16) < e and not (s <= a_ < e): return f'saut externe vers {int(mt.group(1),16):#x}'
        allowed |= {t for t in B.targets if s < t < e}
    for t in B.targets:
        if s < t < e and t not in allowed: return f'cible de saut {t:#x} dans la fenêtre'
    for a,b,m,o in B.ins[B.idx[s]:B.idx[e]]:
        if (m.startswith('j') or m.startswith('call') or m.startswith('ret')) and not w.get('entries') and not w.get('self_loop'):
            return f'branchement dans la fenêtre ({a:#x} {m})'
    return None

ACC = os.path.join(APPLE, 'accel')
FULL = {'GL': open(os.path.join(ACC, 'AppleIntelKBLGraphicsGLDriver'), 'rb').read(),
        'MTL': open(os.path.join(ACC, 'AppleIntelKBLGraphicsMTLDriver'), 'rb').read()}
def make_find(B, s, e):
    """Motif unique contenant [s,e), étendu symétriquement, dans une seule page (offsets de fichier)."""
    lo, hi = s, e
    for _ in range(64):
        pat = B.bytes_at(lo, hi-lo)
        if B.text.count(pat) == 1 and FULL[B.name].count(pat) == 1:   # unique aussi dans tout le fichier universel (i386, données)
            if B.off(lo)//4096 != (B.off(hi)-1)//4096: return None, None, 'motif à cheval sur deux pages'
            return lo, hi, None
        if lo - 1 >= B.taddr and (B.off(lo)-1)//4096 == B.off(e-1)//4096: lo -= 1
        if (B.off(hi))//4096 == B.off(s)//4096: hi += 1
    return None, None, 'motif non unique'

# --- banc de test sous Rosetta ---
FLAGMASK = 0x8d5   # CF PF AF ZF SF OF
def harness_src(cases):
    asm = ['.text', '.globl _gstate', '.zerofill __DATA,__bss,_gstate,8,3']
    def fn(name, body):
        L = [f'.globl _{name}', f'_{name}:', 'pushq %rbp','pushq %rbx','pushq %r12','pushq %r13','pushq %r14','pushq %r15',
             'movq %rdi, _gstate(%rip)', 'pushq 128(%rdi)', 'popfq']
        for i,r in enumerate(REGS):
            if r in ('rsp','rax','rdi'): continue
            L.append(f'movq {8*i}(%rdi), %{r}')
        L += ['movq 0(%rdi), %rax', 'movq 56(%rdi), %rdi']
        L.append('.byte ' + ','.join(str(x) for x in body) if body else 'nop')
        L += ['pushfq', 'pushq %rdi', 'movq _gstate(%rip), %rdi']
        for i,r in enumerate(REGS):
            if r in ('rsp','rdi'): continue
            L.append(f'movq %{r}, {8*i}(%rdi)')
        L += ['popq %rax', 'movq %rax, 56(%rdi)', 'popq %rax', 'movq %rax, 128(%rdi)',
              'popq %r15','popq %r14','popq %r13','popq %r12','popq %rbx','popq %rbp','ret']
        return L
    for k,(orig,new) in enumerate(cases):
        asm += fn(f'orig{k}', orig) + fn(f'new{k}', new)
    return '\n'.join(asm)+'\n'

C_MAIN = r'''
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <stdlib.h>
typedef struct { uint64_t r[16]; uint64_t fl; } St;
%DECLS%
typedef void (*F)(St*);
static F O[] = {%ORIG%}, N[] = {%NEW%};
#define BUF (1<<13)
static uint8_t *b0, *b1, *b2;
int main(int argc, char **argv) {
  int k = atoi(argv[1]); int trials = atoi(argv[2]); uint64_t dead = strtoull(argv[3],0,16); int fl = atoi(argv[4]);
  uint64_t basem = strtoull(argv[5],0,16); unsigned seed = atoi(argv[6]);
  /* contraintes : argv[7] = "reg:kind:val,..." kind 0 = fixe, 1 = < val, 2 = octet bas, 3 = val bits */
  b0 = malloc(BUF); b1 = malloc(BUF); b2 = malloc(BUF); srand(seed);
  for (int t = 0; t < trials; t++) {
    St s; for (int i = 0; i < 16; i++) { uint64_t v = ((uint64_t)rand()<<33) ^ ((uint64_t)rand()<<11) ^ rand();
      int sh = rand()%5; if (sh==1) v &= 0xff; if (sh==2) v &= 0x7f; if (sh==3) v = (uint64_t)(rand()%70); s.r[i] = v; }
    s.fl = (rand() & FLM) | 2;
    for (int i = 0; i < BUF; i++) b0[i] = rand();
    for (int i = 0; i < 16; i++) if (basem >> i & 1) s.r[i] = (uint64_t)(b0 + BUF/2) + (rand()%64)*8;
    char *c = argc > 7 ? strdup(argv[7]) : 0;
    for (char *p = c ? strtok(c, ",") : 0; p; p = strtok(0, ",")) { int r, kd; uint64_t v; sscanf(p, "%d:%d:%llx", &r, &kd, &v);
      if (kd == 0) s.r[r] = v; else if (kd == 1) s.r[r] %= v; else if (kd == 2) s.r[r] = (s.r[r] & ~0xffULL) | v;
      else if (kd == 3) s.r[r] &= ((v >= 64) ? ~0ULL : ((1ULL << v) - 1)); }
    St a = s, b = s; memcpy(b1, b0, BUF); memcpy(b2, b0, BUF);
    for (int i = 0; i < 16; i++) if (basem >> i & 1) { a.r[i] = s.r[i] - (uint64_t)b0 + (uint64_t)b1; b.r[i] = s.r[i] - (uint64_t)b0 + (uint64_t)b2; }
    O[k](&a); N[k](&b);
    for (int i = 0; i < 16; i++) {
      if (i == 4 || (dead >> i & 1)) continue;
      uint64_t x = a.r[i], y = b.r[i];
      if (basem >> i & 1) { x -= (uint64_t)b1; y -= (uint64_t)b2; }
      if (x != y) { printf("FAIL t%d reg %d: %llx vs %llx\n", t, i, x, y); return 1; } }
    if (memcmp(b1, b2, BUF)) { printf("FAIL t%d memoire\n", t); return 1; }
    if (fl && ((a.fl ^ b.fl) & FLM)) { printf("FAIL t%d flags %llx vs %llx\n", t, a.fl, b.fl); return 1; }
  }
  printf("OK\n"); return 0;
}
'''

def run_tests(items, trials=20000):
    cases = [(it['test_orig'], it['test_new']) for it in items]
    d = os.path.join(W, 'harness'); os.makedirs(d, exist_ok=True)
    open(d+'/h.s','w').write(harness_src(cases))
    decls = '\n'.join(f'void orig{k}(St*); void new{k}(St*);' for k in range(len(cases)))
    src = C_MAIN.replace('%DECLS%', decls).replace('%ORIG%', ','.join(f'orig{k}' for k in range(len(cases)))) \
                .replace('%NEW%', ','.join(f'new{k}' for k in range(len(cases)))).replace('FLM', str(FLAGMASK))
    open(d+'/m.c','w').write(src)
    sh(f'clang -arch x86_64 -O1 -o {d}/h {d}/m.c {d}/h.s')
    for k,it in enumerate(items):
        dead = sum(1 << REGS.index(r) for r in it['dead'])
        basem = sum(1 << REGS.index(r) for r in it['base'])
        cons = []
        for r,v in it.get('fix', {}).items():
            i = REGS.index(r)
            if v == 'lt32': cons.append(f'{i}:1:20')
            elif isinstance(v, str) and v.startswith('low8='): cons.append(f'{i}:2:{int(v[5:],16):x}')
            else: cons.append(f'{i}:0:{v:x}')
        for r,v in it.get('pre', {}).items():   # valeur du champ : v = 'xN' -> N bits utiles
            cons.append(f'{REGS.index(r)}:3:{int(v[1:]):x}')
        fl = 0 if it['flags'] == 'dead' else 1
        r = subprocess.run(['arch','-x86_64', d+'/h', str(k), str(trials), f'{dead:x}', str(fl), f'{basem:x}', '7', ','.join(cons)],
                           capture_output=True, text=True)
        it['test'] = r.stdout.strip() or r.stderr.strip()[:200]

def main():
    out_patches, report = {}, []
    for name in ('GL', 'MTL'):
        B = Bin(name); items = []
        covered = set()
        for w in MANUAL[name]:
            new = assemble(w['asm'])
            new = new + b'\x90' * ((w['end']-w['start']) - len(new)) if len(new) <= w['end']-w['start'] else new
            err = check_window(B, w, new)
            orig = B.bytes_at(w['start'], w['end']-w['start'])
            it = dict(w, orig=orig, new=new, err=err, kind='manuel')
            # test : fenêtre sans saut interne. Pour 0x15d25 (avec jmp/entrées), on teste le chemin à partir de test_from.
            tf = w.get('test_from', w['start'])
            ofs = tf - w['start']
            if tf != w['start']:
                # nouveau code : retrouver le même point d'entrée (le label 1: tombe à l'offset de test_from)
                pre = assemble(w['test_orig_prefix']) if w.get('test_orig_prefix') else b''
                it['test_orig'] = pre + orig[ofs:]; it['test_new'] = new[ofs:]
            else:
                it['test_orig'] = orig; it['test_new'] = new
            items.append(it)
            for r in B.res:
                if w['start'] <= r['off'] < w['end']: covered.add(r['off'])
        for r in B.res:
            if r['new'] and r['off'] not in covered:
                it = dict(start=r['off'], end=r['off']+r['len'], orig=bytes.fromhex(r['orig']), new=bytes.fromhex(r['new']),
                          dead=[], flags='dead', base=[], kind='auto', note=f"{r['m']} {r['ops']}")
                it['err'] = check_window(B, it, it['new'])
                it['test_orig'], it['test_new'] = it['orig'], it['new']
                items.append(it)
        run_tests([it for it in items if not it['err']])
        good = []
        for it in items:
            if not it['err'] and it.get('test') != 'OK': it['err'] = 'test : ' + str(it.get('test'))
            if not it['err']:
                lo, hi, e2 = make_find(B, it['start'], it['end'])
                if e2: it['err'] = e2
                else:
                    find = B.bytes_at(lo, hi-lo)
                    repl = find[:it['start']-lo] + it['new'] + find[it['end']-lo:]
                    assert len(repl) == len(find)
                    it['find'], it['repl'] = find, repl
                    good.append(it)
            report.append(f"{name} {it['start']:#08x}..{it['end']:#08x} {it['kind']:6} {('OK' if not it['err'] else 'REJET: '+it['err']):40} {it.get('note','')}")
        out_patches[name] = good
    # en-tête C++
    H = ['// Généré par native/gen_native.py — ne pas éditer. GLKFBPatch 2.2 : sites BMI2 réécrits en code natif.', '#pragma once', '']
    for name, good in out_patches.items():
        for k,it in enumerate(good):
            H.append(f"static const uint8_t n{name}F{k}[] {{{','.join(f'0x{x:02x}' for x in it['find'])}}};")
            H.append(f"static const uint8_t n{name}R{k}[] {{{','.join(f'0x{x:02x}' for x in it['repl'])}}};  // {it['start']:#x} {it['kind']} {it.get('note','')}")
        H.append(f'static UserPatcher::BinaryModPatch native{name}Patches[] {{')
        for k,it in enumerate(good):
            H.append(f'    {{CPU_TYPE_X86_64, 0, n{name}F{k}, n{name}R{k}, sizeof(n{name}F{k}), 0, 1, UserPatcher::FileSegment::SegmentTextText, 1}},')
        H.append('};'); H.append('')
    open(os.path.join(HERE, '..', '..', 'src', 'native_patches.hpp'), 'w').write('\n'.join(H)+'\n')
    open(os.path.join(HERE, 'native_report.txt'), 'w').write('\n'.join(report)+'\n')
    print('\n'.join(r for r in report if 'manuel' in r or 'REJET' in r))
    print({k: len(v) for k,v in out_patches.items()})

if __name__ == '__main__':
    main()
