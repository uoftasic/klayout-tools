"""Colours that depend on the view."""


def contrast(view):
    """White where the view's background is dark, else black."""
    background = view.get_config("background-color")
    dark = background.startswith("#") and sum(int(background[k:k + 2], 16) for k in (1, 3, 5)) < 3 * 128
    return 0xffffff if dark else 0x000000
