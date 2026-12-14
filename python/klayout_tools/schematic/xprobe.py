"""Cross-probing to xschem (roadmap SCH-1): what is selected in the layout, shown in the schematic.

xschem runs a Tcl server when its rc file sets a port (the PDKs' xschemrc have the line, commented out):

    set xschem_listen_port 2021

``show_instance`` selects a device in the xschem window and zooms to it; ``show_net`` highlights a net. The
layout's names are the netlist's: ``XM1`` is ``M1`` in xschem (its spice prefix X), and a device inside a block
instance (``x1/XM1``) shows as the block instance (``x1``) on the top schematic. Only this direction so far;
xschem's selection doesn't come back to KLayout.

    from klayout_tools.schematic import xprobe
    xprobe.show_instance("XM1")         # True when xschem found it
    xprobe.show_net("VOUT")
"""

import os
import socket

PORT = 2021
TIMEOUT = 2.0


class XschemUnavailable(OSError):
    pass


def port():
    """The port to talk to: $KT_XSCHEM_PORT, else xschem's usual 2021."""
    try:
        return int(os.environ.get("KT_XSCHEM_PORT", PORT))
    except ValueError:
        return PORT


def send(command, port_=None, host="localhost", timeout=TIMEOUT):
    """Run one Tcl command in xschem; its result as text."""
    try:
        s = socket.create_connection((host, port_ or port()), timeout=timeout)
    except OSError as e:
        raise XschemUnavailable("xschem is not listening on port %d. Open the schematic in xschem with the "
                                "xschem-tools add-on hooked into its xschemrc (it listens on 127.0.0.1), or with "
                                "'set xschem_listen_port %d' in the xschemrc" % (port_ or port(), port_ or port())) from e
    try:
        s.sendall((command + "\n").encode())
        s.shutdown(socket.SHUT_WR)
        data = b""
        while True:
            chunk = s.recv(4096)
            if not chunk:
                break
            data += chunk
    finally:
        s.close()
    return data.decode(errors="replace").strip()


def _tcl(word):
    return "{" + word.replace("{", "").replace("}", "") + "}"


def candidates(name):
    """xschem's names for a layout instance name: the top-level part of a path, with and without the X the
    netlist adds in front, and without an ``#k`` copy suffix (m > 1)."""
    top = name.split("/", 1)[0].split("#", 1)[0]
    out = [top]
    if top[:1] in "xX" and top[1:2].isalpha() and "/" not in name:      # XM1 -> M1; a block instance x2 stays
        out.append(top[1:])
    return out


def show_instance(name, port_=None):
    """Select the device (or the block instance holding it) in xschem and zoom to it. True when found."""
    send("xschem unselect_all", port_)
    for cand in candidates(name):
        if send("xschem select instance %s" % _tcl(cand), port_) == "1":
            send("xschem zoom_selected", port_)
            return True
    return False


def show_net(net, port_=None):
    """Highlight a net of the top schematic in xschem. True when found."""
    send("xschem unhilight_all", port_)
    return send("xschem hilight_netname %s" % _tcl(net), port_) == "1"
