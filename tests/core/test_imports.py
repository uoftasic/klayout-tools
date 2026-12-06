"""The package graph runs one way (roadmap PLT-3): no cycle between klayout_tools' packages, nothing imports the
workbench or the libraries module except the entry points, and no package imports another package's UI module.

Built from the import statements of every module (function-level ones included), so a late import still counts.
``schematic.extensions`` and the packages' ``register()`` reach upward by module name at call time, on purpose.
"""

import ast
import os
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PKG = os.path.join(REPO, "python", "klayout_tools")
PACKAGES = ("core", "pdk", "schematic", "route", "verify", "power", "matching", "gen", "rtl", "sim", "workbench",
            "libraries")
ENTRY_POINTS = ("__main__.py",)          # command-line entry points may sit above their package


def _modules():
    for root, _, files in os.walk(PKG):
        if "__pycache__" in root:
            continue
        for name in files:
            if name.endswith(".py"):
                path = os.path.join(root, name)
                rel = os.path.relpath(path, PKG).split(os.sep)
                yield path, rel


def _imports(path, rel):
    """[(package, module name or None)] that the module at ``rel`` imports from klayout_tools."""
    out = []
    here = rel[:-1]
    with open(path) as f:
        tree = ast.parse(f.read())
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                parts = a.name.split(".")
                if parts[0] == "klayout_tools" and len(parts) > 1:
                    out.append((parts[1], parts[2] if len(parts) > 2 else None))
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0:
                parts = (node.module or "").split(".")
                if parts[0] != "klayout_tools":
                    continue
                if len(parts) == 1:
                    out += [(a.name, None) for a in node.names]
                else:
                    sub = parts[2] if len(parts) > 2 else None
                    out += [(parts[1], sub or a.name) for a in node.names]
            else:
                base = here[:len(here) - (node.level - 1)] if node.level > 1 else here
                parts = base + ((node.module or "").split(".") if node.module else [])
                if not parts:
                    out += [(a.name, None) for a in node.names]
                else:
                    sub = parts[1] if len(parts) > 1 else None
                    out += [(parts[0], sub or a.name) for a in node.names]
    return out


def _package(rel):
    return rel[0][:-3] if rel[0].endswith(".py") else rel[0]


class TestImports(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.edges = {}          # (from package, to package) -> [module paths]
        cls.ui = []             # (module path, other package) for imports of another package's ui module
        for path, rel in _modules():
            src = _package(rel)
            if src not in PACKAGES or rel[-1] in ENTRY_POINTS:
                continue
            for pkg, mod in _imports(path, rel):
                if pkg in PACKAGES and pkg != src:
                    cls.edges.setdefault((src, pkg), []).append("/".join(rel))
                    if mod == "ui" and src != "workbench":
                        cls.ui.append(("/".join(rel), pkg))

    def test_no_cycle(self):
        graph = {}
        for a, b in self.edges:
            graph.setdefault(a, set()).add(b)
        state, cycles = {}, []

        def visit(n, stack):
            state[n] = 1
            for m in sorted(graph.get(n, ())):
                if state.get(m) == 1:
                    cycles.append(stack[stack.index(m):] + [m] if m in stack else stack + [m])
                elif not state.get(m):
                    visit(m, stack + [m])
            state[n] = 2

        for n in sorted(graph):
            if not state.get(n):
                visit(n, [n])
        self.assertEqual(cycles, [], {(a, b): self.edges[(a, b)] for a, b in self.edges if b in sum(cycles, [])})

    def test_top_is_imported_by_nobody(self):
        for top in ("workbench", "libraries"):
            users = {a: w for (a, b), w in self.edges.items() if b == top and a not in ("workbench", "libraries")}
            self.assertEqual(users, {}, top)

    def test_no_foreign_ui(self):
        self.assertEqual(self.ui, [])

    def _above(self, src, allowed):
        """{module: package} for imports from package ``src`` into a package outside ``allowed``."""
        return {m: b for (a, b), mods in self.edges.items() if a == src and b not in allowed for m in mods}

    def test_layers(self):
        """core imports nothing; pdk only core; schematic nothing above it."""
        hint = ("move shared data down (pdk, core) or reach the other package at call time through "
                "schematic.extensions (register in the provider, add it to PROVIDERS)")
        self.assertEqual(self._above("core", set()), {}, "core imports klayout_tools packages; " + hint)
        self.assertEqual(self._above("pdk", {"core"}), {}, "pdk imports above core; " + hint)
        self.assertEqual(self._above("schematic", {"core", "pdk", "verify"}), {},
                         "schematic imports a package that builds on it; " + hint)

    def test_extensions_register_their_names(self):
        """Every name in schematic.extensions.PROVIDERS is registered by importing its provider."""
        import importlib
        import sys
        py = os.path.join(REPO, "python")
        if py not in sys.path:
            sys.path.insert(0, py)
        try:
            from klayout_tools.schematic import extensions
            missing = []
            for name, module in extensions.PROVIDERS.items():
                importlib.import_module(module)
                if name not in extensions._registry:
                    missing.append((name, module))
        except ImportError as e:            # klayout.db or a provider's optional dependency missing
            self.skipTest("cannot import the providers: %s" % e)
        self.assertEqual(missing, [], "these providers do not register the name PROVIDERS gives them")


if __name__ == "__main__":
    unittest.main()
