#!/usr/bin/env bash
# Test runner that strips ROS-injected PYTHONPATH.
#
# On the Jetson the ROS 2 humble env sources /opt/ros/humble/setup.bash from
# the shell rc, which prepends a long PYTHONPATH that targets Python 3.10
# system site-packages. uv's workspace runs Python 3.12; the bleed makes
# pytest discover entry points from the wrong interpreter and explode.
#
# Strip PYTHONPATH for the test process only, and disable ambient pytest
# plugins so ROS packages from the system interpreter are not imported
# into uv's Python.
set -euo pipefail
cd "$(dirname "$0")/.."
exec env -u PYTHONPATH PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 uv run pytest -p pytest_asyncio.plugin "$@"
