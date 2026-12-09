"""Compatibility entry point for the compact annual dataset viewer."""
from pathlib import Path
import runpy

runpy.run_path(str(Path(__file__).with_name('build_year_viewer.py')), run_name='__main__')