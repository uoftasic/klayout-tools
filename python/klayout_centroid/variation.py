"""Independent local mismatch estimates from pair-based Pelgrom coefficients."""

from itertools import combinations
import math


QUANTITIES = {
    "avt": "ΔVth (mV)",
    "abeta": "Δβ/β (%)",
    "ar": "R ratio error (%)",
    "ac": "C ratio error (%)",
}


def parse_variation(text):
    """Read effective unit area in µm² and the supplied pair coefficients."""
    if text is None or not text.strip():
        return None
    values = {}
    for token in text.replace(",", " ").split():
        key, _, raw = token.partition("=")
        key = key.lower()
        if key != "area" and key not in QUANTITIES:
            raise ValueError(f"Unknown mismatch input {key!r}. Use area, avt, abeta, ar or ac.")
        if key in values:
            raise ValueError(f"Enter {key} only once.")
        try:
            value = float(raw)
        except ValueError:
            raise ValueError(f"{key} needs a number.") from None
        if not math.isfinite(value) or value < 0 or (key == "area" and value == 0):
            bound = "positive" if key == "area" else "nonnegative"
            raise ValueError(f"{key} needs a finite, {bound} value.")
        values[key] = value
    if "area" not in values or len(values) == 1:
        raise ValueError("Enter the unit area and at least one mismatch coefficient.")
    area = values.pop("area")
    return area, values


def mismatch(devices, variation):
    """One-sigma difference of each pair of equally weighted device means."""
    if variation is None or len(devices) < 2:
        return {}
    area, coefficients = variation
    return {
        (a, b): {key: coefficient / math.sqrt(area) * math.sqrt(0.5 * (1 / na + 1 / nb))
                 for key, coefficient in coefficients.items()}
        for (a, na), (b, nb) in combinations(devices, 2)
    }


def mismatch_lines(devices, variation):
    if variation is None:
        return []
    estimates = mismatch(devices, variation)
    if not estimates:
        return ["At least two device groups are needed for pair mismatch."]
    return [
        f"{a}–{b}: " + ", ".join(f"{QUANTITIES[key]} = {values[key]:.4g}" for key in QUANTITIES if key in values)
        for (a, b), values in estimates.items()
    ]
