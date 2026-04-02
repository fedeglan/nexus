"""
Pytest configuration — adds src/ to sys.path so tests can import
bot modules without per-file sys.path hacks.
"""
import sys
from pathlib import Path

# Add src/ to Python path for all tests
_SRC_DIR = str(Path(__file__).resolve().parent.parent / "src")
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)
