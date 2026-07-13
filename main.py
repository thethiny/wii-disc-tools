#!/usr/bin/env python3
import sys
import os
import signal
import argparse
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

signal.signal(signal.SIGINT, signal.SIG_DFL)


def run_gui():
    from PyQt6.QtWidgets import QApplication
    from python.gui import WiiToolsGUI, TWITTER_DARK

    app = QApplication(sys.argv)
    app.setStyleSheet(TWITTER_DARK)
    window = WiiToolsGUI()
    window.show()
    sys.exit(app.exec())


def run_info(args):
    from python.converter import get_disc_info, detect_format, detect_format_by_header

    for path in args.files:
        if not os.path.isfile(path):
            print(f"Error: {path} not found", file=sys.stderr)
            continue

        info = get_disc_info(path)
        if info is None:
            print(f"Error: {path} — unrecognized format", file=sys.stderr)
            continue

        fmt = info.get('format', '?')
        disc_id = info.get('disc_id', '?')
        name = info.get('disc_name', '?')
        print(f"{path}")
        print(f"  Format:  {fmt}")
        print(f"  Disc ID: {disc_id}")
        print(f"  Title:   {name}")

        if fmt == 'WBFS':
            used = info.get('n_used', 0)
            total = info.get('n_total', 0)
            sec_sz = info.get('sec_sz', 0)
            disc_size = info.get('disc_size', 0)
            dl = info.get('dual_layer', False)
            print(f"  Sectors: {used}/{total} used ({sec_sz // 1024} KB each)")
            print(f"  Size:    {disc_size / (1024**3):.2f} GB" +
                  (" (dual-layer)" if dl else ""))
        elif fmt == 'ISO':
            sz = info.get('size', 0)
            print(f"  Size:    {sz / (1024**3):.2f} GB")
        elif fmt == 'RVZ':
            comp = info.get('compression', '?')
            chunk = info.get('chunk_size', 0)
            print(f"  Compression: {comp}")
            print(f"  Chunk size:  {chunk // 1024} KB")

        print()


def run_convert(args):
    from python.converter import (detect_format, detect_format_by_header,
                                  convert, convert_direct,
                                  ConversionOptions, COMP_ZSTD, COMP_NAMES)

    src = args.input
    dst = args.output
    if not os.path.isfile(src):
        print(f"Error: {src} not found", file=sys.stderr)
        sys.exit(1)

    src_fmt = detect_format_by_header(src)
    if not src_fmt:
        print(f"Error: cannot detect format of {src}", file=sys.stderr)
        sys.exit(1)

    if args.format:
        dst_fmt = args.format.upper()
    else:
        dst_fmt = detect_format(dst)
    if not dst_fmt:
        print("Error: cannot determine output format. Use -f or provide a "
              "filename with .iso/.wbfs/.rvz extension.", file=sys.stderr)
        sys.exit(1)

    if src_fmt == dst_fmt:
        print(f"Error: source and destination are both {src_fmt}", file=sys.stderr)
        sys.exit(1)

    opts = ConversionOptions()
    if args.compression_level is not None:
        opts.comp_level = args.compression_level
    if args.junk:
        opts.regen_junk = True

    print(f"{src_fmt} -> {dst_fmt}: {os.path.basename(src)}")
    start = time.time()

    last_pct = [-1]

    def progress_cb(done, total):
        if total <= 0:
            return
        pct = int(done * 100 / total)
        if pct != last_pct[0]:
            last_pct[0] = pct
            bar = '#' * (pct // 2) + '-' * (50 - pct // 2)
            print(f"\r  [{bar}] {pct:3d}%", end='', flush=True)

    try:
        use_direct = (src_fmt, dst_fmt) in (('ISO', 'WBFS'), ('WBFS', 'ISO'))
        if use_direct:
            convert_direct(src, dst, dst_fmt, opts, progress_cb)
        else:
            for done, total, msg in convert(src, dst, dst_fmt, opts):
                progress_cb(done, total)

        elapsed = time.time() - start
        size = os.path.getsize(dst) if os.path.exists(dst) else 0
        print(f"\r  [{'#' * 50}] 100%")
        print(f"  Done in {elapsed:.1f}s — {size / (1024**3):.2f} GB")
    except Exception as e:
        print(f"\nError: {e}", file=sys.stderr)
        sys.exit(1)


def main():
    parser = argparse.ArgumentParser(
        prog='wii-tools',
        description='Wii disc image converter (ISO / WBFS / RVZ)')
    sub = parser.add_subparsers(dest='command')

    # info
    p_info = sub.add_parser('info', help='Show disc image info')
    p_info.add_argument('files', nargs='+', help='Disc image file(s)')

    # convert
    p_conv = sub.add_parser('convert', help='Convert between formats')
    p_conv.add_argument('input', help='Source disc image')
    p_conv.add_argument('output', help='Destination file path')
    p_conv.add_argument('-f', '--format', choices=['iso', 'wbfs', 'rvz', 'ISO', 'WBFS', 'RVZ'],
                        help='Output format (auto-detected from extension if omitted)')
    p_conv.add_argument('-c', '--compression-level', type=int, metavar='N',
                        help='Compression level for RVZ output (default: 5)')
    p_conv.add_argument('-j', '--junk', action='store_true',
                        help='Regenerate junk data when producing ISO')

    # gui (explicit)
    sub.add_parser('gui', help='Launch the GUI (default when no command given)')

    args = parser.parse_args()

    if args.command is None:
        run_gui()
    elif args.command == 'gui':
        run_gui()
    elif args.command == 'info':
        run_info(args)
    elif args.command == 'convert':
        run_convert(args)


if __name__ == '__main__':
    main()
