"""Test scaffolding: put control/ on sys.path so tests can import harness_control."""

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_CONTROL = os.path.abspath(os.path.join(_HERE, ".."))
if _CONTROL not in sys.path:
    sys.path.insert(0, _CONTROL)
