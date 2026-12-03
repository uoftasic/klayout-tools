"""Generate the headless sky130A digital-box experiment."""

import argparse
from pathlib import Path
import sys

import klayout.db as db

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "python"))

from klayout_tools.rtl import blocks
from klayout_tools.rtl.digital import Pin, write_inputs


def snap(position, track):
    offset, pitch = track
    return offset + round((position - offset) / pitch) * pitch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--library", help="standard-cell library supplying the pin track grid (default: SKY130 HD)")
    parser.add_argument("--off-track", action="store_true")
    parser.add_argument("--uncapped", action="store_true", help="use the PDK's default routing layers")
    parser.add_argument("--power", choices=("straps", "edge", "ring"), default="straps")
    args = parser.parse_args()

    # Lay out the room away from the top-cell origin. Track centers are
    # measured from the room's corner using the selected library's tracks.info.
    box = db.DBox(123.5, -40, 200.5, 35)
    tracks = blocks.io_tracks(args.library) if args.library else {("met3", "Y"): (0.34, 0.68),
                                                                 ("met2", "X"): (0.23, 0.46)}
    shift = 0.10 if args.off_track else 0
    pins = []
    for i in range(16):
        y = box.bottom + snap(0.34 + (24 + 3 * i) * 0.68, tracks["met3", "Y"]) + shift
        name = f"thermometer_in[{i}]" if i < 15 else "clk"
        pins.append(Pin(name, "met3", db.DBox(box.left, y - 0.15, box.left + 0.68, y + 0.15),
                        "INPUT", "SIGNAL" if i < 15 else "CLOCK"))
    for i in range(4):
        x = box.left + snap(0.23 + (62 + 4 * i) * 0.46, tracks["met2", "X"]) + shift
        pins.append(Pin(f"code[{i}]", "met2", db.DBox(x - 0.10, box.top - 0.68, x + 0.10, box.top),
                        "OUTPUT"))

    extra = {} if args.uncapped else {"RT_MAX_LAYER": "met4", "CLOCK_WIRE_RC_LAYERS": ["met4"]}
    if args.library:
        extra["STD_CELL_LIBRARY"] = args.library
    if args.power == "edge":
        if args.library and args.library != blocks.SCL:
            parser.error("the demo's fixed edge supply pins require sky130_fd_sc_hd")
        # Extend the met4 straps to the boundary and place pads across the
        # first strap pair. Check the resulting connectivity in the run.
        extra.update(PDN_VOFFSET=8, PDN_EXTEND_TO="boundary", PDN_VPITCH=30)
        for name, use, dx in [("VPWR", "POWER", 13.52), ("VGND", "GROUND", 16.82)]:
            x = box.left + dx
            pins.append(Pin(name, "met4", db.DBox(x - 0.8, box.bottom, x + 0.8, box.bottom + 3),
                            "INOUT", use))
    elif args.power == "ring":
        extra.update(PDN_MULTILAYER=True, PDN_CORE_RING=True, PDN_EXTEND_TO="core_ring",
                     CORE_AREA=[13.8, 13.6, 63.2, 61.4])

    print(write_inputs(args.directory, "thermometer", box, pins,
                       [REPO / "designs/rtl_box/sky130A/thermometer.v"], grid=0.005, clock="clk", period=20,
                       input_delay=2, output_delay=2, vdd="VPWR", gnd="VGND", extra=extra))


if __name__ == "__main__":
    main()
