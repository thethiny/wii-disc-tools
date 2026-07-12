#!/usr/bin/env python3
"""Wii Disc Image Converter - Entry point."""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from python.gui import WiiToolsGUI

if __name__ == '__main__':
    app = WiiToolsGUI()
    app.run()
