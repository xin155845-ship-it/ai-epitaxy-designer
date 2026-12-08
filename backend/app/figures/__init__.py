"""Data-backed, offline-reproducible scientific figures."""
import os
from backend.app.runtime import user_data_dir
# Frozen applications must not attempt to write into bundled/read-only resources.
os.environ.setdefault('MPLCONFIGDIR',str(user_data_dir()/'figure-cache'))
