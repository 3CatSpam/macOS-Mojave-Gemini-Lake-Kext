# Acceleration: the Kaby Lake GPU driver on Gemini Lake

With `-glkfbaccel`, GLKFBPatch lets Apple's Kaby Lake accelerator (`AppleIntelKBLGraphics`, plus its Metal and OpenGL user-space drivers) attach to the Gemini Lake GPU. Both are Gen9 GPUs, but Gemini Lake is the low-power variant ("Gen9 LP"): smaller, without a cache shared with the CPU, and without some instructions. Without `-glkfbaccel`, the accelerator is blocked and macOS runs unaccelerated.

Each fix below is on by default once acceleration is enabled, unless a boot-arg is named.

## Kernel side

### Cache coherency (PPAT snoop)

Gemini Lake has no last-level cache shared by the CPU and GPU. `IGMemoryManager::initCache` writes the private PAT entries in the Kaby Lake format, and bits 7:6 come from uninitialized stack bytes. On Gemini Lake only bit 6 (snoop the CPU cache) matters, so whether a boot worked depended on stack garbage: about one boot in two ended on a black screen. GLKFBPatch forces snooping on every write-back entry. `-glkfbnosnoop` removes it (testing only).

### GPU topology

The driver picks the GT2 row of its SKU table: 3 subslices of 8 EUs. Gemini Lake's UHD 600 is 1 slice, 2 subslices of 6 EUs. GLKFBPatch selects the GT1 row (2 x 6) before `initHardwareCaps` copies it. `-glkfbnotopo` disables this.

### Frequencies

The driver reads the frequency limits from a register that reads 0 on Gemini Lake, so min = max = 0. GLKFBPatch reads `BXT_RP_STATE_CAP` (0x138170) instead, in units of 50/3 MHz, as i915 does for Gen9 LP.

### Workaround table

`InitKblWaTable` fills the workaround bits the kernel passes to the Metal and OpenGL drivers.
- `-glkfbwa64`: Gemini Lake has no native 64-bit integer instructions. Clears `WaIs64BInstrEnabled` and sets `WaDisallow64BitImmMov`.
- `-glkfbnohash`: clears the two "new hash mode" workarounds for compressed resources. With them, every pixel shader lost half of its 8x4 blocks (XOR pattern). i915 only programs these on chips with a shared LLC, which Gemini Lake is not.
- `-glkfbwaa64`: also sets `WaOCLDisableA64Messages` (experimental).

### Preemption

Six GPU hangs out of seven in early tests followed a mid-command preemption. Before the real cause (cache coherency, above) was found, preemption was turned off in `IntelAccelerator::start`.
- default: preemption off (`EnablePreemption = 0`);
- `-glkfbpreempt`: keep Apple's default (on);
- `-glkfbpreemptcmd`: keep it, but only between commands, as i915 does on Gemini Lake.

### Performance statistics

The driver's performance statistics divide by a value that is never set on Gemini Lake; WindowServer reading them caused a divide-by-zero panic. They are disabled (they play no part in rendering).

### Optional experiments

- `-glkfbnorc`: disable render compression.
- `-glkfbeu10`, `-glkfbcaps3d`: report fewer EUs / threads to user space.
- `-glkfbrpcs`, `-glkfbrpcseu`: patch the per-context power/clock state (subslice count, EU min).

## User-space side

### Shader compiler target (`-glkfbigc`)

The Metal driver describes the GPU to its shader compiler (IGC) as Kaby Lake (family 19). IGC only emulates 64-bit integer operations and generates Gen9 LP code for Gemini Lake's family (23). GLKFBPatch changes the family to 23 in the Metal driver, and points family 23 to the Kaby Lake bitcode library in `libMTLIGCCompilerPlugin` (otherwise the compiler service aborts with "Unsupported platform").

`-glkfbgl` applies the same family change to the OpenGL driver's own compiler.

These are user-space patches: Lilu rewrites the pages of the driver files as processes load them. Nothing on disk changes.

### BMI2

The Kaby Lake user-space drivers use BMI2 instructions, which Gemini Lake CPUs do not have. See [bmi2.md](bmi2.md).
