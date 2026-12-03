"""Click-and-route (roadmap Phase 5.3): the routing engine.

``maze.Router`` routes one connection at a time between two pieces of a net
(an ``sdl`` flight line), legal by construction against the rule table. The
GUI turns clicks into calls to it.
"""

from .maze import NoRoute, Route, Router, fix_min_area, label_ports, net_terminals, route_opens  # noqa: F401
from . import labels  # noqa: E402,F401  (registers the block pin labeller with schematic.extensions)
