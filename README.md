# GLKFBPatch

A [Lilu](https://github.com/acidanthera/Lilu) plugin that makes Intel **Gemini Lake** graphics (UHD Graphics 600 / 605) work on **macOS Mojave 10.14** with full acceleration (Metal, OpenGL, Quartz).

Gemini Lake never shipped in a Mac, so macOS has no driver for it. GLKFBPatch runs Apple's **Kaby Lake** drivers on it and fixes, at load time, everything that differs: display clocks and power wells, backlight, GPU topology, cache coherency, shader compiler target, and the BMI2 instructions the drivers use but Gemini Lake CPUs lack.

Developed and tested on an Unowhy Y13 (Celeron N4120, UHD 600). For the complete laptop setup (OpenCore EFI, installer, Wi-Fi, battery), see the companion Y13 repository.

## What works

| Feature | Status |
|---|---|
| Internal display, native resolution | Works |
| Metal (WindowServer, Dock, effects, apps) | Works |
| OpenGL (Grapher, Chess) | Works |
| Backlight control | Patched (E, F), to confirm per machine |
| Sleep / wake | Not yet (needs the GLK display init sequence on wake) |
| External display (HDMI) | Not tested |
| Hardware video decode | Not tested |

## Requirements

- macOS **10.14.x** (Mojave). Other versions are refused at load time.
- [Lilu](https://github.com/acidanthera/Lilu) 1.2.0 or newer, and [WhateverGreen](https://github.com/acidanthera/WhateverGreen).
- A CPUID spoof to **Sandy Bridge** (`Cpuid1Data` `A7060200`), see [docs/cpu.md](docs/cpu.md).
- The IGPU injected as Kaby Lake (`device-id` `C0870000`, `AAPL,ig-platform-id` `0000C087`).

## Installation

1. Download `GLKFBPatch.kext` from Releases.
2. Put it in `EFI/OC/Kexts` and add it to `Kernel > Add` **after Lilu and before WhateverGreen**.
3. Add the boot-args: `-glkfbaccel -glkfbigc -glkfbwa64 -glkfbnohash`.
4. Reboot.

All boot-args are listed in [docs/boot-args.md](docs/boot-args.md).

## Building

You need Xcode command line tools, the DEBUG build of [Lilu](https://github.com/acidanthera/Lilu/releases) (for its headers) and [MacKernelSDK](https://github.com/acidanthera/MacKernelSDK).

```bash
./build.sh <path to Lilu.kext> <path to MacKernelSDK>
```

The kext lands in `build/`. The version comes from `src/Info.plist`.

## Repository layout

| Path | Contents |
|---|---|
| `src/` | The plugin. `patches.hpp` and `native_patches.hpp` are generated, but committed so the build needs no Apple files. |
| `tools/` | Generators and checks: `gen-patches.py` (display patches A to G), `native/` (BMI2 rewrites), `preflight.py` and `check-syms.py` (checks before booting a new build). |
| `tools/prepare-apple.sh` | Copies the Apple binaries those tools read from a Mojave system into `apple/` (git-ignored). |
| `tests/` | `avxtest.c` (triggers the AVX alert), `patchprobe.m` (prints the live bytes of the Metal driver, to check that patches are applied). |

Source comments are in French.

## Documentation

- [docs/framebuffer.md](docs/framebuffer.md): display patches A to G and why each is needed.
- [docs/acceleration.md](docs/acceleration.md): running the Kaby Lake GPU driver on Gemini Lake.
- [docs/bmi2.md](docs/bmi2.md): the missing BMI2 instructions, trap emulation and native rewrites.
- [docs/cpu.md](docs/cpu.md): CPU spoof, AVX, and the AVX detector.
- [docs/boot-args.md](docs/boot-args.md): every `-glkfb*` flag.
- [docs/troubleshooting.md](docs/troubleshooting.md): diagnostics and common problems.

## Plans and requests

GLKFBPatch targets Gemini Lake on macOS 10.14.0 (Mojave) today. Planned :

- **Newer macOS versions**, beyond Mojave.
- **Other Intel GPUs that macOS never supported**, for example (among many others):
  - Apollo Lake: HD Graphics 500 / 505 (Celeron N3350, Pentium N4200)
  - Jasper Lake: UHD Graphics (Celeron N4500 / N5100, Pentium N6000)
  - Alder Lake-N: UHD Graphics (N100, N200, i3-N305)
  - Tiger Lake: Iris Xe / UHD Graphics (11th gen Core)
  - Alder Lake and Raptor Lake: Iris Xe, UHD 710 / 730 / 770 (12th to 14th gen Core)

I likely won't be able to physically help, as i do not (yet) own these devices

If you have a request (a GPU, a laptop, a macOS version), open an issue or contact me: **@3CatSpam**.

## Using this work

If you use this code or these findings as the base for another driver, please credit **@3CatSpam** and link to this repository.

## Credits

- [acidanthera](https://github.com/acidanthera) for Lilu, WhateverGreen and OpenCore.
- The Linux **i915** driver (MIT licensed), the reference for every Gemini Lake register sequence used here.

## License

BSD 3-Clause, same as Lilu (Copyright (c) 2026, 3CatSpam). This repository contains no Apple binaries, only short byte patterns used to locate and patch code at runtime.
