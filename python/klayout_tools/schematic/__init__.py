"""Schematic-driven layout for the Magic-backed device libraries.

``netlist`` reads xschem netlists, ``devmap`` maps devices to PCells (with
expressions and unit handling), ``importer`` places and updates them and writes
the sidecar link, ``terminals`` finds device terminals from geometry, and
``check`` reports opens (with flight lines), shorts and floating terminals.
See docs/guide/schematic.md.
"""
