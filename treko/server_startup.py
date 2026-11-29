"""Startup readers moved out of server.py (D58), to keep server.py under its 780-line cap.

The default port, its environment variable, and the two readers that turn the environment into a port and a timeout.
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from store_location import StartupAbort  # noqa: E402  (moved out per D5, both modules import it)

DEFAULT_PORT = 8422  # PORTS.md owns this number; it is read here, not re-decided
PORT_ENV = "TREKO_PORT"


def read_timeout(spec, environ=None):
    """Resolve one (default, floor, env) triple. Rejects anything meaning "never"."""
    default, floor, var = spec
    raw = (environ if environ is not None else os.environ).get(var)
    if raw is None or raw == "":
        return default
    try:
        value = int(raw)
    except ValueError:
        raise StartupAbort("%s=%r is not an integer" % (var, raw))
    if value <= 0:
        raise StartupAbort("%s=%d would disable the timeout; it may not be disabled" % (var, value))
    if value < floor:
        sys.stderr.write("server: %s=%d raised to the %ds minimum\n" % (var, value, floor))
        return floor
    return value


def read_port(environ=None):
    raw = (environ if environ is not None else os.environ).get(PORT_ENV)
    if raw is None or raw == "":
        return DEFAULT_PORT
    try:
        port = int(raw)
    except ValueError:
        raise StartupAbort("%s=%r is not an integer" % (PORT_ENV, raw))
    if not 1 <= port <= 65535:
        raise StartupAbort("%s=%d is not a valid port" % (PORT_ENV, port))
    return port
