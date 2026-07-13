# Wii Disc Image Converter

A fast, C-backed Python GUI tool for converting between Wii disc image formats: **ISO**, **WBFS**, and **RVZ**.

## Features

- **ISO <-> WBFS** conversion with bit-perfect round-trips (verified by `wit VERIFY` and `wwt CHECK`)
- **Junk data regeneration** via deterministic Wii PRNG for perfect ISO reconstruction
- **WBFS spec compliance** — correct FBT (Free Blocks Table), INODE INFO preservation, dual-layer support
- **FBT repair-on-open** — rebuilds the Free Blocks Table from wlba tables, handling files from buggy tools
- **Batch conversion** with folder scanning, checkboxes, and progress tracking

## Requirements

- Python 3.9+
- PyQt6
- zstandard (Python package)
- PyCryptodome (for RVZ partition re-encryption)
- MSVC 2022 or compatible C compiler
- CMake 3.20+

## Building

```bash
# Build the C library (wiitools.dll)
python build.py

# Run the GUI
python main.py
```

## Project Structure

```
wii-tools/
├── src/c/                  # C library (performance-critical operations)
│   ├── wbfs.c              # WBFS read/write, ISO<->WBFS conversion
│   ├── junk.c              # Wii junk data PRNG
│   ├── sha1.c/h            # SHA-1 implementation
│   ├── util.c              # Zero-detection, helpers
│   ├── wiitools.h          # Public DLL API
│   └── CMakeLists.txt
├── python/                 # Python modules
│   ├── gui.py              # PyQt6 GUI
│   ├── native.py           # ctypes bindings to wiitools.dll
│   ├── converter.py        # Conversion orchestration (all format paths)
│   ├── wbfs.py             # WBFS format reader/writer
│   ├── iso.py              # ISO format reader/writer
│   ├── rvz.py              # RVZ format reader/writer
│   ├── partition.py        # Wii partition encryption/decryption
│   └── discinfo.py         # Disc metadata, region detection, filename templates
├── build.py                # CMake build script
├── main.py                 # Entry point
├── tools/                  # Reference tools (not distributed)
│   └── wit-3.05/           # Wiimms ISO Tools (validation)
└── images/                 # Test disc images
```

## Testing and Validation

### Test Disc

All testing was performed using **Mortal Kombat: Armageddon (USA)** — Title ID `RKME5D`, single-layer (4,699,979,776 bytes). Three source formats were available: ISO (from retail dump), WBFS (from Wii Backup Manager), and RVZ (from Dolphin, zstd level 5).

### Validation Tools

Output files were validated using [Wiimms ISO Tools](https://wit.wiimm.de/) v3.05a running via WSL2:

- `wit VERIFY` — computes SHA-1 checksums of partition data and compares against stored hashes to detect bad dumps
- `wit DUMP` — displays full disc structure, partition layout, encryption status
- `wwt CHECK` — validates WBFS structure: disc block allocation, FBT integrity, slot table

### Test Matrix

| Conversion | `wit VERIFY` | `wwt CHECK` | Dolphin | SHA-1 vs Original |
|---|---|---|---|---|
| ISO -> ISO | +OK | n/a | Boots | Identical |
| ISO -> WBFS | +OK | No errors | Boots | Disc data identical (267 metadata bytes differ) |
| WBFS -> ISO | +OK | n/a | Boots | Identical to original ISO |
| WBFS -> WBFS | +OK | No errors | Boots | Disc data identical |
| RVZ -> ISO | H2 hash error | n/a | No boot | Partition re-encryption issue (see below) |
| RVZ -> WBFS | Disc not found | 3 errors | No boot | Partition data missing |

### Round-Trip SHA-1 Verification

WBFS -> ISO produces a file with identical SHA-1 hash to the original ISO:
```
Original ISO:  5048ca95f210f8ed7b79b1aa1d9a17b2624f6b05  (4,699,979,776 bytes)
WBFS -> ISO:   5048ca95f210f8ed7b79b1aa1d9a17b2624f6b05  (4,699,979,776 bytes)
```

ISO -> WBFS produces a file where all 1,967 disc data sectors are byte-identical to the original WBFS. The file-level SHA-1 differs due to 267 bytes of metadata in WBFS block 0 (see below).

### The 267-Byte WBFS Metadata Difference

Our WBFS output passes all validation but has a different file hash than the original. Investigation revealed **267 bytes** of dead padding in block 0, between offset `0x1FFCF4` and `0x1FFDFF`, just before the FBT at `0x1FFE00`.

The original WBFS (produced by an older tool using kwiirk's libwbfs) has `0xFF` bytes in this region — a shadow copy of the FBT left by the known u32-scanning allocation bug documented in [WBFS.txt](https://wit.wiimm.de/info/wbfs.html). Our tool writes `0x00` here because we don't reproduce this bug.

**To verify:** copy our WBFS output, patch in the 267 bytes from the original at those offsets, and the file hashes match exactly:

```
Original WBFS:  875e3a2679d934e6a9b4aba9f495d48e52ac753f
Our WBFS:       57a32ebe4d16f32bb156084f083626b6cf23263f
Patched WBFS:   875e3a2679d934e6a9b4aba9f495d48e52ac753f  (identical to original)
```

This confirms the only difference is the old libwbfs allocation bug artifact — no disc data divergence exists.

### RVZ Status

RVZ -> ISO/WBFS conversion currently fails partition data re-encryption. The raw (non-partition) regions of the disc convert correctly. The partition data issue requires implementing Dolphin's full hash exception pipeline and Lagged Fibonacci Generator-based RVZ unpacking. See `FILE_FORMATS.md` for format details.

## Credits and Acknowledgements

This project builds upon the work of several open-source projects and communities:

### Wiimms ISO Tools (WIT)
- **Author:** Dirk Clemens (Wiimm)
- **Website:** https://wit.wiimm.de/
- **Repository (mirror):** https://github.com/Wiimm/wiimms-iso-tools/tree/master
- **License:** GPL-2.0
- Used as the reference for WBFS format specification, validation (`wit VERIFY`, `wwt CHECK`), and the INODE INFO extension. The [WBFS.txt](https://wit.wiimm.de/info/wbfs.html) documentation was invaluable for understanding the Free Blocks Table, allocation bugs, and disc info structure. The source code (`libwbfs/`, `lib-wbfs.c`) served as the primary reference for WBFS implementation comparison and correctness verification.

### Dolphin Emulator
- **Website:** https://dolphin-emu.org/
- **Repository:** https://github.com/dolphin-emu/dolphin
- **License:** GPL-2.0
- Reference implementation for the RVZ/WIA disc image format (`Source/Core/DiscIO/WIABlob.cpp`). The RVZ format was designed by the Dolphin team. Their partition data encoding (hash exceptions, RVZ packing, Lagged Fibonacci junk generator) is the authoritative specification.

### WBFS Helper
- **Repository:** https://github.com/illya-lockhart/wbfs_helper
- **Author:** illya-lockhart
- Referenced for WBFS format handling and conversion approaches.

### kwiirk/wbfs
- Original libwbfs implementation that defined the WBFS format. Referenced for understanding the on-disk format, sector allocation, and known bugs (formatting, allocation, free-block bugs documented in WIT's WBFS.txt).

### WBFS Manager / qwbfsmanager
- Referenced for GUI design patterns and WBFS file management approaches.

## AI Disclaimer

This project was developed with the assistance of **Claude Opus 4.6** (Anthropic). Claude was used for:

- Automation testing and validation scripting
- Source code auditing (PII scan, comment cleanup)
- Code formatting and structural organization
- Format specification research and comparison analysis

All implementation decisions, architecture choices, and validation results were verified by the developer. The AI did not make unsupervised commits or design decisions.

## License

This project is licensed under the **GNU General Public License v2.0 (GPL-2.0)**, consistent with the open-source tools and libraries it references. See [LICENSE](LICENSE) for the full text.
