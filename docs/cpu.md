# CPU: spoof, AVX and the AVX detector

## Why a CPUID spoof

Gemini Lake CPUs (Goldmont Plus) are unknown to macOS. Mojave's `libsystem_platform` picks its `memmove` / `memset` variant from the CPU family, and for an unknown family it picks the **Haswell** variant, which uses AVX. Gemini Lake has no AVX, so `launchd` crashes at boot.

Spoofing **Sandy Bridge** (`Cpuid1Data` `A7060200`, mask `FFFFFFFF`) makes `libsystem_platform` pick its SSE4.2 variant, which Gemini Lake supports.

## Is the Sandy Bridge label a risk?

The spoof only changes the family and model macOS sees. The feature flags stay real:
- `sysctl hw.optional.avx1_0` and `avx2_0` report `0`;
- an app that runs `cpuid` itself sees the real CPU, without AVX.

All real Sandy Bridge Macs had AVX, so code choosing a path from the **family** alone could pick AVX code. A scan of every Mojave system binary found only four that compare against the Sandy Bridge family, and none of them selects AVX code:

| Binary | What it uses the family for |
|---|---|
| `libsystem_platform` | Picks the SSE4.2 `memmove` (the reason for the spoof) |
| `libLAPACK` | Thread count |
| `AVConference` (FaceTime) | Video encoder bitrates |
| `PowerlogCore` | Power figures |

Apple's Accelerate framework (BLAS, LAPACK, vDSP, vForce, vImage) was also run end to end on a Gemini Lake machine with this spoof: no crash.

## Apps that require AVX

Some apps are built to require AVX outright: TensorFlow builds since 1.6, MongoDB 5.0 and later, Adobe Creative Cloud 2021 and later, some games and emulators. No spoof can help: the instruction does not exist on the CPU. Emulating AVX in software would make those apps hundreds of times slower. Use a release that does not require AVX.

## AVX detector

When an app hits an AVX, AVX-512 or BMI1 instruction (none exist on Gemini Lake), GLKFBPatch logs it and shows one alert per app per boot:

> **App needs AVX**
>
> "App" tried to use AVX instructions. This processor (Intel Celeron N4120, Gemini Lake) does not have them, so the app is about to quit.
>
> Look for a version of the app that does not require AVX (usually an older release).

It costs nothing in normal use: the code only runs on the invalid-instruction path, at the moment the app would crash anyway. `-glkfbnoavxalert` keeps the log line and drops the alert.
