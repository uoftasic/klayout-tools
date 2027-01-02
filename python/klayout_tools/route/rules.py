"""Routing rules by net (RTE-7): the width, the spacing to other nets and the cuts per via of each net of a class in the
constraint file (``schematic.constraints``), as the router takes them (``maze.Router(rules=...)``).
"""

from dataclasses import dataclass

from klayout_tools.schematic import extensions


@dataclass(frozen=True)
class Rule:
    width: float = None     # um (None: each layer's minimum)
    spacing: float = None   # um to other nets (None: each layer's rule)
    vias: int = 1           # cuts in a via, at least


def of_constraints(constraints):
    """{net: Rule} of the net classes that say something about routing."""
    out = {}
    for rules in (constraints.net_classes if constraints is not None else {}).values():
        rule = Rule(rules.get("width"), rules.get("spacing"), int(rules.get("vias") or 1))
        if rule != Rule():
            out.update(dict.fromkeys(rules["nets"], rule))
    return out


def of_layout(sidecar, layout_path):
    """{net: Rule} from the constraint file of a linked layout, {} without one. ``constraints.ConstraintError`` when
    the file has mistakes."""
    from klayout_tools.schematic import constraints
    path = constraints.for_layout(sidecar, layout_path)
    return of_constraints(constraints.load(path)) if path else {}


extensions.register("net_rules", of_layout)
