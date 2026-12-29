"""Offline supplier decisions with explicit, independent evidence."""

from .csvio import load_packet
from .model import Clearance, Decision, InvalidPacket, Line, Packet, Promise, Receipt, Review, analyze
from .workflow import capture, snapshot_report

# Keep a three-file review independent of optional planning and forecasting code.
_EXTENSIONS = {
    "Policy": "estimation",
    "Projection": "estimation",
    "Strategy": "estimation",
    "predict": "estimation",
    "evaluate": "evaluation",
    "forecast": "planning",
    "replay": "ledger",
    "compare_options": "options",
    "planner_handoff": "handoff",
    "validate_handoff": "handoff",
}


def __getattr__(name):
    from importlib import import_module

    if name not in _EXTENSIONS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module("." + _EXTENSIONS[name], __name__), name)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | _EXTENSIONS.keys())


__all__ = [
    "Clearance",
    "Decision",
    "InvalidPacket",
    "Line",
    "Packet",
    "Promise",
    "Receipt",
    "Review",
    "analyze",
    "load_packet",
    "capture",
    "snapshot_report",
    *_EXTENSIONS,
]
