#!/usr/bin/env python3
"""Adds GLKFBPatch to an existing OpenCore config.plist, in one step.

    python3 tools/add-to-config.py /Volumes/EFI/EFI/OC/config.plist

It makes a backup next to it (config.plist.before-glkfbpatch), then:
  - Kernel > Add: GLKFBPatch.kext right after Lilu (an existing entry is updated, not duplicated);
  - DeviceProperties > Add > PciRoot(0x0)/Pci(0x2,0x0): the GPU presented as Kaby Lake;
  - Kernel > Emulate: CPUID spoofed to Sandy Bridge;
  - boot-args: -glkfbaccel -glkfbigc -glkfbwa64 -glkfbnohash (kept once, other args untouched).
It does not copy the kext: put GLKFBPatch.kext in EFI/OC/Kexts yourself.
"""
import os, plistlib, shutil, sys

if len(sys.argv) != 2:
    sys.exit(__doc__)
path = sys.argv[1]
cfg = plistlib.load(open(path, 'rb'))

kexts = cfg['Kernel']['Add']
names = [k.get('BundlePath', '') for k in kexts]
if 'Lilu.kext' not in names:
    sys.exit('Lilu.kext is not in Kernel > Add: add Lilu (and WhateverGreen) first.')
entry = {'Arch': 'x86_64', 'BundlePath': 'GLKFBPatch.kext', 'Comment': 'Gemini Lake graphics (Lilu plugin)',
         'Enabled': True, 'ExecutablePath': 'Contents/MacOS/GLKFBPatch', 'MaxKernel': '18.99.99',
         'MinKernel': '18.0.0', 'PlistPath': 'Contents/Info.plist'}
kexts[:] = [k for k in kexts if k.get('BundlePath') != 'GLKFBPatch.kext']
kexts.insert([k.get('BundlePath') for k in kexts].index('Lilu.kext') + 1, entry)

gpu = cfg.setdefault('DeviceProperties', {}).setdefault('Add', {}).setdefault('PciRoot(0x0)/Pci(0x2,0x0)', {})
gpu.update({'AAPL,ig-platform-id': bytes.fromhex('0000C087'), 'device-id': bytes.fromhex('C0870000'),
            'framebuffer-patch-enable': bytes.fromhex('01000000'), 'framebuffer-stolenmem': bytes.fromhex('00003001'),
            'framebuffer-fbmem': bytes.fromhex('00009000')})

emu = cfg['Kernel'].setdefault('Emulate', {})
emu['Cpuid1Data'] = bytes.fromhex('A7060200' + '00' * 12)
emu['Cpuid1Mask'] = bytes.fromhex('FFFFFFFF' + '00' * 12)

nv = cfg.setdefault('NVRAM', {}).setdefault('Add', {}).setdefault('7C436110-AB2A-4BBB-A880-FE41995C9F82', {})
args = nv.get('boot-args', '').split()
for a in ('-glkfbaccel', '-glkfbigc', '-glkfbwa64', '-glkfbnohash'):
    if a not in args:
        args.append(a)
nv['boot-args'] = ' '.join(args)
# OpenCore only rewrites boot-args at boot if they are listed in NVRAM > Delete.
dl = cfg['NVRAM'].setdefault('Delete', {}).setdefault('7C436110-AB2A-4BBB-A880-FE41995C9F82', [])
if 'boot-args' not in dl:
    dl.append('boot-args')

backup = path + '.before-glkfbpatch'
if not os.path.exists(backup):
    shutil.copy2(path, backup)
plistlib.dump(cfg, open(path, 'wb'), sort_keys=False)
kd = os.path.join(os.path.dirname(path), 'Kexts', 'GLKFBPatch.kext')
print('config updated, backup:', backup)
print('boot-args:', nv['boot-args'])
if not os.path.isdir(kd):
    print('Now copy GLKFBPatch.kext to', os.path.dirname(kd))
