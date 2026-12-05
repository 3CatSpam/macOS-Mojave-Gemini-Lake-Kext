# Vérifie que chaque symbole importé par GLKFBPatch est fourni par une dépendance DÉCLARÉE dans Info.plist.
# Usage : python3 -I check-syms.py <binaire du plugin> <Info.plist> <dossier deps> <binaire Lilu>
# <dossier deps> : binaires du Y13 nommés <Nom>.bin (System.kext/PlugIns : Mach, Libkern, IOKit, BSDKernel, Unsupported,
# Private ; IOPCIFamily). Les KPI (symbol sets) listent leurs symboles en « U ».
import plistlib, subprocess, sys, os
binary, info, deps, lilu = sys.argv[1:5]
KPI = {'com.apple.kpi.mach': 'Mach', 'com.apple.kpi.libkern': 'Libkern', 'com.apple.kpi.iokit': 'IOKit',
       'com.apple.kpi.bsd': 'BSDKernel', 'com.apple.kpi.unsupported': 'Unsupported', 'com.apple.kpi.private': 'Private',
       'com.apple.iokit.IOPCIFamily': 'IOPCIFamily', 'as.vit9696.Lilu': None}
def syms(path, kpi):
    out = subprocess.run(['nm', '-g', path], capture_output=True, text=True).stdout.split('\n')
    return {l.split()[-1] for l in out if l.strip() and (kpi or ' U ' not in l)}
libs = plistlib.load(open(info, 'rb'))['OSBundleLibraries']
have, src = set(), {}
for b in libs:
    if b == 'com.apple.kpi.dsep':
        continue
    if b not in KPI:
        print('dependance inconnue du script :', b); continue
    path = lilu if KPI[b] is None else os.path.join(deps, KPI[b] + '.bin')
    s = syms(path, KPI[b] not in (None, 'IOPCIFamily'))
    for x in s: src.setdefault(x, b)
    have |= s
# 1.8.1 : versions des dépendances. Une dépendance plus récente que ce qui est installé = kext non lié au boot
# (1.8.0 exigeait Lilu 1.8.0 alors que la clé a Lilu 1.7.2).
installed = {'as.vit9696.Lilu': '1.7.2', 'com.apple.iokit.IOPCIFamily': '2.9'}
def vt(v): return tuple(int(x) for x in v.split('.'))
badv = [(b, libs[b], installed[b]) for b in libs if b in installed and vt(libs[b]) > vt(installed[b])]
for b, want, inst in badv: print('  VERSION %s demandée %s > installée %s' % (b, want, inst))
need = subprocess.run(['nm', '-u', binary], capture_output=True, text=True).stdout.split()
miss = [s for s in need if s not in have]
print('%d symboles importes, %d manquants' % (len(need), len(miss)))
for s in miss: print('  MANQUANT', s)
sys.exit(1 if (miss or badv) else 0)
