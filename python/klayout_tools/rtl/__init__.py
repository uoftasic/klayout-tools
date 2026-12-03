"""RTL blocks inside an analog layout (roadmap RTL-*): a Verilog block of an xschem schematic placed as a room,
sized, pinned and hardened with LibreLane (``blocks``), the digital box's netlist and pins (``digital``), and the
KLayout commands (``ui``). Importing it registers the "rtl" instance kind with ``schematic.extensions``.
"""

from . import blocks  # noqa: F401  (registers the "rtl" kind)
