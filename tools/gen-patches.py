# Génère src/patches.hpp depuis tools/patches1400.py.
import os, sys, runpy
here = os.path.dirname(os.path.abspath(__file__))
P = runpy.run_path(os.path.join(here, 'patches1400.py'))['PATCHES']
o = ['// Généré par gen-patches.py, ne pas éditer.', '#pragma once', '#include <stdint.h>', '']
for i, (name, f, r) in enumerate(P):
    fb, rb = bytes.fromhex(f), bytes.fromhex(r)
    assert len(fb) == len(rb), name
    c = lambda b: ', '.join('0x%02x' % x for x in b)
    o += ['static const uint8_t glkFind%d[] = {%s};' % (i, c(fb)),
          'static const uint8_t glkRepl%d[] = {%s};' % (i, c(rb))]
o += ['', 'struct GlkPatch { const char *name; const uint8_t *find; const uint8_t *repl; size_t size; };',
      'static const GlkPatch glkPatches[] = {']
o += ['    {"%s", glkFind%d, glkRepl%d, sizeof(glkFind%d)},' % (n, i, i, i) for i, (n, _, _) in enumerate(P)]
o += ['};', '']
open(os.path.join(here, '..', 'src', 'patches.hpp'), 'w').write('\n'.join(o))
print(len(P), 'patches')
