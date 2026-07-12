"""Build wiitools.dll using CMake + MSVC."""
import subprocess
import sys
import os
import shutil

ROOT = os.path.dirname(os.path.abspath(__file__))
C_SRC = os.path.join(ROOT, "src", "c")
BUILD_DIR = os.path.join(ROOT, "build")

def build():
    os.makedirs(BUILD_DIR, exist_ok=True)

    subprocess.run([
        "cmake", "-S", C_SRC, "-B", BUILD_DIR,
        "-G", "Visual Studio 17 2022", "-A", "x64",
    ], check=True)

    subprocess.run([
        "cmake", "--build", BUILD_DIR, "--config", "Release",
    ], check=True)

    dll_src = os.path.join(BUILD_DIR, "Release", "wiitools.dll")
    dll_dst = os.path.join(BUILD_DIR, "wiitools.dll")
    if os.path.exists(dll_src) and dll_src != dll_dst:
        shutil.copy2(dll_src, dll_dst)
        print(f"Copied: {dll_dst}")

    if os.path.exists(dll_dst):
        print(f"Build OK: {dll_dst}")
    else:
        print("ERROR: DLL not found", file=sys.stderr)
        sys.exit(1)

if __name__ == "__main__":
    build()
