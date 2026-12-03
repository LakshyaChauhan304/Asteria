"""Compatibility entry point for the hosted Streamlit app.

The console lives in ``asteria_app.py``.  This file only forwards to it so the
existing Streamlit Community Cloud deployment (configured with
``demo_app.py`` as its main file) keeps working.  It holds no UI of its own:
remove it once the app's main file setting points at ``asteria_app.py``.
"""

from __future__ import annotations

import runpy
from pathlib import Path

runpy.run_path(str(Path(__file__).with_name("asteria_app.py")), run_name="__main__")
