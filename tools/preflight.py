# Pré-vol avant chaque essai fb : vérifie sur le Mac tout ce qui a déjà fait planter un boot.
#   fb5   : dépendance IOPCIFamily non déclarée          -> check-syms (symboles par dépendance déclarée)
#   fb15  : route courte sur une fonction que WhateverGreen route aussi -> routes longues + ordre Lilu < GLKFBPatch < WEG
#   fb17  : dépendance Lilu 1.8.0 > Lilu installé 1.7.2  -> versions des dépendances
# Usage : python3 -I preflight.py <config.plist> <GLKFBPatch.kext> <dossier pf>
#   <dossier pf> contient : WhateverGreen (binaire de la clé), Lilu-Info.plist (de la clé), keykexts.txt (ls -R de EFI/OC/Kexts),
#   deps/ (binaires KPI + IOPCIFamily du Y13), kernel.bin (prelinkedkernel décompressé)
# Code de sortie 1 si une vérification bloquante échoue.
import os, plistlib, re, subprocess, sys, runpy
here = os.path.dirname(os.path.abspath(__file__))
RE = os.environ.get('GLK_APPLE', os.path.join(here, '..', 'apple'))
cfgp, kext, pf = sys.argv[1:4]
errors, warns = [], []
def err(m): errors.append(m); print('  ERREUR  ' + m)
def ok(m): print('  ok      ' + m)
def warn(m): warns.append(m); print('  ATTENTION ' + m)

binp = os.path.join(kext, 'Contents/MacOS/GLKFBPatch'); infop = os.path.join(kext, 'Contents/Info.plist')
info = plistlib.load(open(infop, 'rb'))
print('== 1. Info.plist du plugin')
ver = info.get('CFBundleVersion')
if info.get('CFBundleIdentifier') != 'org.y13.GLKFBPatch': err('CFBundleIdentifier %s' % info.get('CFBundleIdentifier'))
if info.get('CFBundleExecutable') != 'GLKFBPatch' or not os.path.isfile(binp): err('CFBundleExecutable / binaire absent')
for k in ('CFBundleShortVersionString', 'OSBundleCompatibleVersion'):
    if info.get(k) != ver: err('%s=%s != CFBundleVersion %s' % (k, info.get(k), ver))
b = open(binp, 'rb').read()
if ('"%s"' % ver).encode()[1:-1] not in b: err('version %s absente du binaire (kmod_info / MODULE_VERSION)' % ver)
else: ok('version %s cohérente (Info.plist, binaire)' % ver)
lilu_inst = plistlib.load(open(os.path.join(pf, 'Lilu-Info.plist'), 'rb'))
def vt(v): return tuple(int(x) for x in v.split('.'))
installed = {'as.vit9696.Lilu': lilu_inst['CFBundleVersion'], 'com.apple.iokit.IOPCIFamily': '2.9'}
for dep, want in info['OSBundleLibraries'].items():
    if dep in installed and vt(want) > vt(installed[dep]): err('dépendance %s %s > installée %s' % (dep, want, installed[dep]))
ok('dépendances : ' + ', '.join('%s %s' % kv for kv in info['OSBundleLibraries'].items() if kv[0] in installed)
   + ' (Lilu installé %s)' % installed['as.vit9696.Lilu'])

print('== 2. symboles importés (check-syms)')
lilu_bin = os.path.join(here, 'sdk/lilu/Lilu.kext/Contents/MacOS/Lilu')
r = subprocess.run([sys.executable, '-I', os.path.join(here, 'check-syms.py'), binp, infop, os.path.join(pf, 'deps'), lilu_bin],
                   capture_output=True, text=True)
print('  ' + r.stdout.strip().replace('\n', '\n  '))
if r.returncode: err('check-syms en échec')

print('== 3. symboles visés par les routes / solveSymbol')
src = ''.join(open(os.path.join(here, '..', 'src', f)).read() for f in ('GLKFBPatch.cpp', 'glkdiag.cpp', 'bmi2hook.cpp'))
targets = sorted(set(re.findall(r'"(__Z[A-Za-z0-9_]+|_user_trap)"', src)))
fb = os.path.join(RE, 'AppleIntelKBLGraphicsFramebuffer.kext/Contents/MacOS/AppleIntelKBLGraphicsFramebuffer')
acc = os.path.join(RE, 'AppleIntelKBLGraphics.kext/Contents/MacOS/AppleIntelKBLGraphics')
nmset = lambda p: {l.split()[-1] for l in subprocess.run(['nm', p], capture_output=True, text=True).stdout.split('\n') if l.strip()}
fbs, accs = nmset(fb), nmset(acc)
kern = open(os.path.join(pf, 'kernel.bin'), 'rb').read()
for t in targets:
    where = 'FB' if t in fbs else 'accel' if t in accs else 'noyau' if (b'\0' + t.encode() + b'\0') in kern else None
    if where: ok('%-75s %s' % (t, where))
    else: err('symbole introuvable : ' + t)

print('== 4. patches A-G (une occurrence chacun dans le FB 10.14.0)')
P = runpy.run_path(os.path.join(here, 'patches1400.py'))['PATCHES']
fbb = open(fb, 'rb').read()
for name, f, rep in P:
    n = fbb.count(bytes.fromhex(f))
    (ok if n == 1 else err)('%-45s %d occurrence(s)' % (name, n))
    if bytes.fromhex(f) not in b: err('motif %s absent du binaire du plugin' % name[:2])

print('== 4b. patches utilisateur (-glkfbigc) : pilote Metal + plugin du compilateur 10.14.0')
def sect_bounds(path, seg, sec):
    out = subprocess.run(['otool', '-l', path], capture_output=True, text=True).stdout.split('\n')
    for i, l in enumerate(out):
        if l.strip() == 'sectname ' + sec and out[i + 1].split()[-1] == seg:
            kv = {x.split()[0]: x.split()[1] for x in out[i + 2:i + 6] if len(x.split()) >= 2}
            return int(kv['offset']), int(kv['offset']) + int(kv['size'], 16)
def find_all(buf, pat):
    r, i = [], buf.find(pat)
    while i >= 0: r.append(i); i = buf.find(pat, i + 1)
    return r
igc_find = bytes.fromhex('13000000050000000c0000000c000000010000000f000000')
plug_find = bytes.fromhex('71ffffff71ffffff96ffffff71ffffff96ffffffe4feffffc2feffffc2feffff96ffffff96ffffff96ffffff96ffffff'
                          '96ffffffddfeffff96ffffffcbfeffffcbfeffff96ffffff96ffffffd4feffffd4feffff')
plug_repl = plug_find[:40] + bytes.fromhex('c2feffff') + plug_find[44:]
USERP = [('pilote Metal (famille 19 -> 23)', 'accel/AppleIntelKBLGraphicsMTLDriver', '__TEXT', '__const', igc_find, bytes([0x17]) + igc_find[1:]),
         ('plugin compilateur (table famille 23 -> cas KBL)', 'accel/libMTLIGCCompilerPlugin.dylib', '__TEXT', '__text', plug_find, plug_repl)]
for name, rel, seg, sec, f, r in USERP:
    path = os.path.join(RE, rel); mb = open(path, 'rb').read(); hits = find_all(mb, f); tb = sect_bounds(path, seg, sec)
    if len(f) != len(r): err('%s : tailles motif/remplacement différentes' % name)
    elif len(hits) != 1: err('%s : %d occurrence(s) (il en faut 1)' % (name, len(hits)))
    elif not tb or not (tb[0] <= hits[0] and hits[0] + len(f) <= tb[1]): err('%s : hors de %s,%s' % (name, seg, sec))
    elif hits[0] // 4096 != (hits[0] + len(f) - 1) // 4096: err('%s : motif à cheval sur deux pages' % name)
    else: ok('%s : 1 occurrence en 0x%x, %s,%s, une page' % (name, hits[0], seg, sec))
    if f not in b or r not in b: err('%s : motif/remplacement absent du binaire du plugin' % name)
import struct
t = 0xdd4; tgt = t + struct.unpack('<i', plug_repl[40:44])[0]; kbl = t + struct.unpack('<i', plug_find[24:28])[0]
if tgt != kbl or kbl != 0xc96: err('table du plugin : famille 23 -> 0x%x, KBL (19) -> 0x%x (attendu 0xc96)' % (tgt, kbl))
else: ok('table du plugin : famille 23 -> 0x%x = même cible que KBL (19)' % tgt)

print('== 4c. patches du kext accel (2.0.4, -glkfbrpcs) : R_PWR_CLK_STATE')
accb = open(acc, 'rb').read()
for name, f, r in [('EU min 2->8', '48ba0800000002000000488993a80d0000', '48ba0800000008000000488993a80d0000'),
                   ('base RPCS 0x80000A00', '8d840800000080', '8d8408000a0080')]:
    f, r = bytes.fromhex(f), bytes.fromhex(r)
    n = accb.count(f)
    (ok if n == 1 and len(f) == len(r) else err)('%-25s %d occurrence(s) dans AppleIntelKBLGraphics' % (name, n))
    if f not in b or r not in b: err('%s : motif/remplacement absent du binaire du plugin' % name)

print('== 5. coexistence avec WhateverGreen')
undef = subprocess.run(['nm', '-u', binp], capture_output=True, text=True).stdout
if re.search(r'routeMultipleEm', undef): err('route COURTE (routeMultiple) présente : interdit si WEG route la même fonction')
else: ok('toutes les routes sont longues (routeMultipleLong)')
weg = open(os.path.join(pf, 'WhateverGreen'), 'rb').read()
common = [t for t in targets if t.encode() + b'\0' in weg]
print('  info    fonctions routées aussi par WhateverGreen : ' + (', '.join(common) or 'aucune'))

print('== 6. config ' + os.path.basename(cfgp))
cfg = plistlib.load(open(cfgp, 'rb'))
add = cfg['Kernel']['Add']
names = [e['BundlePath'] for e in add]
gi = names.index('GLKFBPatch.kext') if 'GLKFBPatch.kext' in names else -1
if gi < 0: err('GLKFBPatch.kext absent de Kernel>Add')
else:
    e = add[gi]
    if not e['Enabled']: err('GLKFBPatch désactivé')
    if e.get('ExecutablePath') != 'Contents/MacOS/GLKFBPatch' or e.get('PlistPath') != 'Contents/Info.plist': err('chemins GLKFBPatch')
    li, wi = names.index('Lilu.kext'), names.index('WhateverGreen.kext')
    if not (li < gi < wi): err('ordre : Lilu %d, GLKFBPatch %d, WhateverGreen %d (il faut Lilu < GLKFBPatch < WEG)' % (li, gi, wi))
    else: ok('ordre Lilu (%d) < GLKFBPatch (%d) < WhateverGreen (%d)' % (li, gi, wi))
    mk, Mk = e.get('MinKernel', ''), e.get('MaxKernel', '')
    if (mk and vt(mk) > (18, 0, 0)) or (Mk and vt(Mk) < (18, 0, 0)): err('Min/MaxKernel %s-%s excluent 18.0.0' % (mk, Mk))
    else: ok('Min/MaxKernel %s-%s' % (mk or '-', Mk or '-'))
keylist = open(os.path.join(pf, 'keykexts.txt')).read()
for e in add:
    if e['Enabled'] and ('/' + e['BundlePath'].split('/')[-1]) not in keylist and e['BundlePath'] not in keylist:
        err('kext activé absent de la clé : ' + e['BundlePath'])
ok('%d kexts activés, tous présents sur la clé' % sum(1 for e in add if e['Enabled']))
bad = [p.get('Comment') for p in cfg['Kernel']['Patch'] if p.get('Enabled') and 'GLKFB' in (p.get('Comment') or '')]
if bad: err('Kernel>Patch GLKFB encore actifs : %s' % bad)
ba = cfg['NVRAM']['Add']['7C436110-AB2A-4BBB-A880-FE41995C9F82']['boot-args']
print('  info    boot-args : ' + ba)
known = {'-glkfbaccel', '-glkfbdbuf', '-glkfbcycle', '-glkfbwa64', '-glkfbwaa64', '-glkfbpreempt', '-glkfbpreemptcmd', '-glkfbnotopo', '-glkfbeu10', '-glkfbcaps3d', '-glkfbigc', '-glkfbnorc', '-glkfbsnoop', '-glkfbrpcs', '-glkfbrpcseu', '-glkfbnohash',
         '-glkfbnodbuffix', '-glkfbnodiag', '-glkfbnoshot', '-glkfblinear', '-glkfbnobmi2', '-glkfboff', '-glkfbdbg'}
for a in ba.split():
    if a.startswith('-glkfb') and a not in known: err('boot-arg inconnu du plugin : ' + a)
    if a.startswith('-glkfb') and a.encode() not in b: err('boot-arg %s jamais lu par le binaire' % a)
ig = cfg['DeviceProperties']['Add'].get('PciRoot(0x0)/Pci(0x2,0x0)', {})
if ig.get('device-id') != bytes.fromhex('c0870000'): err('IGPU device-id != 0x87C0')
else: ok('IGPU : device-id 0x87C0, ig-platform-id %s' % ig.get('AAPL,ig-platform-id', b'').hex())

print('\nRÉSULTAT : %s (%d erreur(s), %d avertissement(s))' % ('ÉCHEC' if errors else 'OK', len(errors), len(warns)))
sys.exit(1 if errors else 0)
