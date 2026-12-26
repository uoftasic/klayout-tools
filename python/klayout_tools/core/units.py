"""Lengths as text, the same in every message and label."""

from math import floor


def um(value, below=None):
    """``value`` (um) with two decimals, or three where the nanometres matter: 0.10, 0.099, 1.60. With ``below``, a
    value under it never reads as that much: 0.1697 below 0.17 is 0.169."""
    nm = round(value * 1000)
    if below is not None and value < below and nm >= round(below * 1000):
        nm = floor(value * 1000)
    return "%.3f" % (nm / 1000) if nm % 10 else "%.2f" % (nm / 1000)
