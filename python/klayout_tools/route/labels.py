"""The block-cell pin labeller schematic-driven layout asks for (``schematic.extensions``, "label_ports")."""

from klayout_tools.schematic import extensions

from .maze import Router, label_ports, net_terminals


def label_block_ports(layout, cell, sidecar, table):
    """Port labels and pins on ``cell`` for every port of its sidecar (``maze.label_ports``)."""
    return label_ports(Router(layout, cell, table), net_terminals(layout, cell, sidecar, table), sidecar["ports"])


def label_named_ports(layout, cell, sidecar, table, names):
    """Port labels and pins on ``cell`` for the ports ``names`` only (after their old labels were taken away)."""
    return label_ports(Router(layout, cell, table), net_terminals(layout, cell, sidecar, table), list(names))


extensions.register("label_ports", label_block_ports)
extensions.register("label_named_ports", label_named_ports)
