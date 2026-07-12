#!/usr/bin/env python3
"""Wii Disc Image Converter - Entry point."""
import sys
import os
import signal

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

signal.signal(signal.SIGINT, signal.SIG_DFL)

from PyQt6.QtWidgets import QApplication
from python.gui import WiiToolsGUI, TWITTER_DARK

if __name__ == '__main__':
    app = QApplication(sys.argv)
    app.setStyleSheet(TWITTER_DARK)
    window = WiiToolsGUI()
    window.show()
    sys.exit(app.exec())
