"""The offline tests: `python -m unittest` in the project's folder runs them all"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / 'server'), str(HERE)]  # the app's modules, and box_fakes
