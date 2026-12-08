"""Separate read-only bundled resources from writable per-user application data."""
import os
import sys
from pathlib import Path

def resource_root():
    return Path(__file__).resolve().parents[2]

def user_data_dir():
    override=os.environ.get('EPITAXY_DATA_DIR')
    if override: return Path(override).expanduser()
    if getattr(sys,'frozen',False):
        return Path(os.environ.get('LOCALAPPDATA',str(Path.home()/'AppData/Local')))/'AI Epitaxy Designer'
    return resource_root()/'data/runtime'
