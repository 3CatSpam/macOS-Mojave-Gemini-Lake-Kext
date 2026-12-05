#!/usr/bin/env python3
"""live.py — vivacité conservatrice d'un registre (ou des drapeaux) après une adresse, sur un désassemblage otool.
Suit les deux branches des sauts conditionnels ; call : lit rdi rsi rdx rcx r8 r9, écrase les autres volatils ;
ret : lit rax rdx ; saut indirect ou trop loin : « vivant » (prudence). Usage : live.py MTL|GL <adresse hex> <reg|flags> ..."""
import re, sys, functools
import os
W = os.environ.get('NATIVE_WORK', os.path.join(os.environ.get('GLK_APPLE', os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'apple')), 'work') + '/')
ALIAS = {}
for b in ['ax','bx','cx','dx','si','di','bp','sp']:
    ALIAS.update({f'r{b}': f'r{b}', f'e{b}': f'r{b}', b: f'r{b}'})
ALIAS.update({'al':'rax','bl':'rbx','cl':'rcx','dl':'rdx','ah':'rax','bh':'rbx','ch':'rcx','dh':'rdx','sil':'rsi','dil':'rdi','bpl':'rbp','spl':'rsp'})
for i in range(8, 16):
    for s in ('', 'd', 'w', 'b'): ALIAS[f'r{i}{s}'] = f'r{i}'
ARGS = {'rdi','rsi','rdx','rcx','r8','r9'}; VOL = {'rax','rcx','rdx','rsi','rdi','r8','r9','r10','r11'}
FREAD = re.compile(r'^(j(?!mp)|set|cmov|adc|sbb|rcl|rcr|pushf|lahf|cmc)')
FWRITE = re.compile(r'^(cmp|test|add|sub|and|or|xor|neg|sh[lr]|sa[lr]|ro[lr]|bt|imul|mul|div|idiv|bsf|bsr|popcnt|lzcnt|tzcnt|ucomis|comis|ptest)')
@functools.lru_cache(None)
def load(name):
    ins = {}; order = []
    for l in open(W + name + '.dis'):
        m = re.match(r'([0-9a-f]{16})\t[0-9a-f]+\s*\t(\S+)\t?([^#]*)', l)
        if m:
            a = int(m.group(1), 16); ins[a] = (m.group(2), m.group(3).strip()); order.append(a)
    nxt = {a: b for a, b in zip(order, order[1:])}
    return ins, nxt
def regs_in(s): return {ALIAS[r] for r in re.findall(r'%(\w+)', s) if r in ALIAS}
def effect(op, args, reg):
    """renvoie 'read', 'write' ou None pour reg dans cette instruction"""
    if reg == 'flags':
        if FREAD.match(op): return 'read'
        if op.startswith(('inc', 'dec')): return None   # CF préservé : prudence
        if FWRITE.match(op): return 'write'
        return None
    parts = [p.strip() for p in re.split(r',(?![^()]*\))', args)] if args else []
    if not parts: return None
    dst = parts[-1]; src = parts[:-1]
    if op.startswith(('xor','sub')) and len(parts) == 2 and parts[0] == parts[1] and parts[0].startswith('%'):
        r = ALIAS.get(parts[0][1:]); return 'write' if r == reg and re.fullmatch(r'%(e..|r\d+d|r..)', parts[0]) else None
    if any(reg in regs_in(p) for p in src): return 'read'
    if '(' in dst and reg in regs_in(dst): return 'read'
    if reg in regs_in(dst):
        pure = op.startswith(('mov', 'lea', 'set', 'pop', 'cvt')) or (op.startswith('xor') and len(parts) == 2 and parts[0] == parts[1])
        mm = re.match(r'%(\w+)', dst)
        if not mm: return 'read'
        sub = mm.group(1)
        partial = sub in ('ax','bx','cx','dx','si','di','al','bl','cl','dl','ah','bh','ch','dh','sil','dil') or re.fullmatch(r'r\d+[wb]', sub)
        if pure and not partial and not op.startswith(('movb','movw')): return 'write'
        return 'read'
    return None
def live(name, start, reg, limit=400):
    ins, nxt = load(name); seen = set(); stack = [(start, 0)]
    while stack:
        a, n = stack.pop()
        if a in seen: continue
        seen.add(a)
        if n > limit or a not in ins: return True, f'limite/inconnu @{a:#x}'
        op, args = ins[a]
        if op.startswith('call'):
            if reg in ARGS or (reg == 'flags' and False): return True, f'argument de call @{a:#x}'
            if reg in VOL or reg == 'flags': continue
            stack.append((nxt[a], n+1)); continue
        if op.startswith('ret'):
            if reg in ('rax','rdx'): return True, f'ret @{a:#x}'
            continue
        e = effect(op, args, reg)
        if e == 'read': return True, f'lu @{a:#x} {op} {args}'
        if e == 'write': continue
        if op.startswith('jmp'):
            m = re.match(r'0x([0-9a-f]+)$', args)
            if not m: return True, f'saut indirect @{a:#x}'
            stack.append((int(m.group(1),16), n+1)); continue
        if op.startswith('j'):
            m = re.match(r'0x([0-9a-f]+)$', args)
            if not m: return True, f'? @{a:#x}'
            stack.append((int(m.group(1),16), n+1))
        if op.startswith('ud2'): continue
        stack.append((nxt[a], n+1))
    return False, 'mort'
if __name__ == '__main__':
    name, a = sys.argv[1], int(sys.argv[2], 16)
    for r in sys.argv[3:]: print(f'{name} {a:#x} {r}: ', *live(name, a, ALIAS.get(r, r)))
