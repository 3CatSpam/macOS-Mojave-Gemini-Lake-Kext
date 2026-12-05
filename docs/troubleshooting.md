# Troubleshooting

## Check that the plugin loaded

```bash
kextstat | grep GLKFBPatch
log show --last boot --predicate 'senderImagePath CONTAINS "GLKFBPatch"' --style compact
```

Expected lines:
- `7/7 patches appliques`: all display patches matched.
- `patchs utilisateur : ... onProcLoad -> 0`: the user-space patches (compiler family, BMI2 rewrites) are registered.
- `user_trap route : emulation BMI2 active`.

## BMI2 statistics

```bash
sysctl debug.glkfb_bmi2
```

Shows the total number of emulated instructions and the hottest sites with their process. A site that stays hot after an update of the drivers means the native rewrites no longer match: regenerate them (see [bmi2.md](bmi2.md)).

## Black screen at boot

- Make sure `-glkfbnosnoop` is **not** set.
- Boot once without `-glkfbaccel`: if the desktop appears, the display patches work and the problem is on the acceleration side.
- Boot with `-v` and look for a panic, or read `/Library/Logs/DiagnosticReports/*.panic` from the next good boot.

## Missing or broken pixels in apps

- Check `-glkfbigc` and `-glkfbnohash` are set.
- Clear the shader caches (Metal and OpenGL) after changing these boot-args, then reboot.

## Collecting a full diagnostic

Add `-glkfbdiag` for one boot. The plugin writes a trace, register dumps and the IORegistry to `/var/log/glkfb-<boot id>-*`. Remove it afterwards: it costs time at boot and disk space.

## An app quits with a "needs AVX" alert

The app requires AVX (or AVX-512 / BMI1), which Gemini Lake does not have. See [cpu.md](cpu.md).
