# BMI2: emulation and native rewrites

Apple's Kaby Lake Metal and OpenGL drivers were compiled for CPUs with BMI2 (`shlx`, `shrx`, `sarx`, `rorx`, `bzhi`, `pdep`, `pext`, `mulx`). Gemini Lake CPUs (Goldmont Plus) do not have BMI2. Each time a driver runs one of these instructions, the CPU raises an invalid-opcode fault and the process would crash (WindowServer first).

GLKFBPatch handles this in two layers.

## 1. Trap emulation (always on)

GLKFBPatch hooks the kernel's user trap handler. On an invalid-opcode fault, it decodes the instruction. If it is BMI2, it computes the result in software, writes the registers and flags back, and resumes the process after the instruction. Anything else goes to the normal handler (the process gets `SIGILL`).

Each emulated instruction costs a trap: microseconds instead of one CPU cycle. That is fine for rare sites, but some sites run tens of thousands of times per second.

Statistics, without enabling diagnostics:

```bash
sysctl debug.glkfb_bmi2
```

`-glkfbnobmi2` disables the emulation (WindowServer will crash; testing only).

## 2. Native rewrites (hot sites)

For the hottest sites, GLKFBPatch replaces the BMI2 instruction in the driver, in memory as each page loads, with older instructions that do the same thing in **exactly the same number of bytes**. Those sites never trap again.

Patterns used:
- **`1 << n`** (`mov $1` + `shlx`): `xor` + `bts`.
- **Shift by `%cl`** (`shlx` with the count in `rcx`): the classic `shl %cl`.
- **Bit-field insert** (`bzhi` + `or` of a value shifted left): `shl` + `shrd`, keeping the value unshifted.
- **A whole loop** that ran six BMI2 instructions per iteration, rewritten with the loop counter in `ecx` so plain shifts can use it.

Every rewrite is checked by the generator (`tools/native/gen_native.py`) before it is accepted:
- **Static**: the window starts and ends on instruction boundaries, no jump lands inside it, the replaced bytes stay in one 4 KB page, and the search pattern is unique in the whole driver file (both architectures).
- **Liveness** (`tools/native/live.py`): every register or flag the rewrite clobbers is overwritten before it is read again, on every path.
- **Dynamic**: the original and the rewritten code run side by side (under Rosetta on Apple Silicon, or natively on Intel) on 20,000 random register and memory states, and must produce identical registers, memory and flags.

Current coverage (macOS 10.14.0 drivers): OpenGL driver 41 sites, Metal driver 45 sites. `-glkfbnonative` turns the rewrites off.

## Regenerating the patches

The patterns are built from your own copy of the drivers (this repository ships no Apple binaries):

```bash
tools/prepare-apple.sh            # on Mojave, or: tools/prepare-apple.sh /Volumes/<Mojave volume>
python3 tools/native/gen_native.py
```

It writes `src/native_patches.hpp` and `tools/native/native_report.txt` (one line per window: OK or the reason it was rejected). The dynamic check needs an x86_64 CPU or Rosetta.

## How the rewrites reach the drivers

On Mojave the Kaby Lake Metal and OpenGL drivers live in the dyld shared cache. Lilu patches shared-cache code only in the processes it is told about, when they start, and each of those processes gets its own patched copy of the affected pages (at most about 55 pages). GLKFBPatch lists WindowServer and every app under `/Applications/`. Apps elsewhere (for example in your home folder) run the original code and use trap emulation.

To check that the rewrites are live, build `tests/patchprobe.m`, copy it to `/Applications/` and run it with a patched offset: it prints the driver's bytes as that process sees them.
