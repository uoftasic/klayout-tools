"""What other packages add to schematic-driven layout, without schematic importing them (roadmap PLT-3).

Dependencies run one way: ``rtl`` and ``route`` build on ``schematic``, so ``schematic`` reaches them through
this registry. A package registers its handler when it is imported; ``get`` imports the provider named in
``PROVIDERS`` the first time a handler is asked for, so headless scripts need no extra import.

    "rtl"           klayout_tools.rtl.blocks: an RTL block instance (instance_spec, create_instance,
                    reconcile_pins, update_instance_spec, terminals)
    "label_ports"   klayout_tools.route: label_ports(layout, cell, sidecar, table), the pins of a block cell
    "label_named_ports"  klayout_tools.route: the same for some ports only (..., names)
    "constraints"   klayout_tools.matching.checker: check(layout, top, sidecar, table, constraints), the constraint
                    checker's findings (MAT-2)
    "arrays"        klayout_tools.matching.arrays: the module (owners, carry, make), matched arrays (MAT-9)
    "route_nets"    klayout_tools.route.nets: the module (nets_at_point and the rest), what net a wire is on
    "reconnect_room"  klayout_tools.route.rooms: reconnect(layout, top, sidecar, table, path, width, nets), the
                    nets crossing a moved room's edge routed again (SCH-5)
    "route_width"   klayout_tools.route.settings: route_width(), the wire width the Route tool draws at (RTE-11)
    "net_rules"     klayout_tools.route.rules: of_layout(sidecar, layout path), the nets' routing rules (RTE-7)
    "guard_ring"    klayout_tools.gen.guard_ring: body tap geometry and layers for shared well groups
    "device_kinds"  klayout_tools.power.choice: the module (device_rows, preview, suggested_kind, suggest_shape,
                    shape_for, overrides_for, many_copies), the cells a FET or a decoupling capacitor can be drawn as
                    (SCH-2, GEN-3, the Device setup dialog)
    "decap_fill"    klayout_tools.power.fill: the module (Fill), empty area filled with decaps (GEN-3)
"""

import importlib

PROVIDERS = {"rtl": "klayout_tools.rtl.blocks", "label_ports": "klayout_tools.route.labels",
             "label_named_ports": "klayout_tools.route.labels",
             "constraints": "klayout_tools.matching.checker", "arrays": "klayout_tools.matching.arrays",
             "route_nets": "klayout_tools.route.nets",
             "reconnect_room": "klayout_tools.route.rooms", "route_width": "klayout_tools.route.settings",
             "net_rules": "klayout_tools.route.rules",
             "guard_ring": "klayout_tools.gen.guard_ring",
             "device_kinds": "klayout_tools.power.choice", "decap_fill": "klayout_tools.power.fill"}

_registry = {}


def register(name, handler):
    _registry[name] = handler


def get(name):
    """The handler registered as ``name``, importing its provider if needed. LookupError if there is none."""
    if name not in _registry and name in PROVIDERS:
        importlib.import_module(PROVIDERS[name])
    try:
        return _registry[name]
    except KeyError:
        raise LookupError("nothing provides %r for schematic-driven layout" % name) from None
