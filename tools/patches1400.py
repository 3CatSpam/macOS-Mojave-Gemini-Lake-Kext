# Patches WhateverGreen framebuffer-patchN pour AppleIntelKBLGraphicsFramebuffer
# de macOS 10.14.0 (18A391, CFBundleVersion 12.0.0). Equivalents des patches
# A-G de work/gen28.py (qui visent 10.14.6). Offsets de structure decales de
# -0x10 par rapport a 10.14.6 (MMIO 0x19f8, max 0x2b48, DPCD 0x2b28).
PATCHES = [
    ("A initDisplayEngine skip LCPLL/CDCLK/DPLL",        # 0x3ac95, jmp -> 0x3ace1
     "418b9108500400f7c7000000107477", "418b9108500400eb43909090909090"),
    ("B paramsClockCompare always equal",                 # 0x4571f, jne -> jmp 0x45754 (al=1)
     "b001837e2802752d", "b001837e2802eb2d"),
    ("C paramsFbCompare ignore CDCLK",                    # 0x456f9, jbe -> jmp 0x45652
     "81e1ff07000039d10f864bffffff", "81e1ff07000039d190e94bffffff"),
    ("D hwSetPowerWellState CTL2 only + AUX A",           # 0x3944e, jmp WriteRegister32 0x26880
     "554889e5415741564154534189d64189", "81ca00000200be04540400e922d4feff"),
    ("E hwSetBacklight GLK FREQ/DUTY",                    # 0x3d503
     "488bbb282b00004885ff740f48ff05b28807004489f6e82a2803008b93482b0000c1e2104409f2be54820c004889dfe84993feff",
     "488b8bf81900008b8954820c004489f0f7e18b8b482b000085c97402f7f189c2be58820c004889df90909090909090e84993feff"),
    ("F hwGetCRTC read DUTY",                             # 0x2ca58
     "b8ffff0000238154820c00", "b8ffff0000238158820c00"),
    ("G hwInitializeCState -> ret",                       # 0x2cb58
     "554889e541574156535048ff0557", "c34889e541574156535048ff0557"),
]
