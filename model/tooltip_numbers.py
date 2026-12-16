"""Numbers as tooltip text writes them, shared by the tooltip readers (effect_text, paladin_mods)."""


def number(text):
    """A tooltip number such as "1,200" or "4.5" as a float; None stays None."""
    return float(text.replace(",", "")) if text is not None else None


def seconds(amount, unit):
    """A duration such as ("12", "min") in seconds: minutes and hours are converted, any other unit is seconds."""
    unit = unit.lower()
    return number(amount) * (60 if unit.startswith("min") else 3600 if unit.startswith(("hr", "hour")) else 1)
