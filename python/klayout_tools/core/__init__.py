"""What every klayout-tools package shares, with no KLayout GUI dependency.

    core.pdk       the PDK of a layout or view, and the supported PDKs
    core.overlays  the overlay layers our tools write (layer 255), never fabricated
    core.props     every integer user-property key, each with one owner
    core.actions   menu and toolbar actions by ID, for menus, the sidebar and tests
    core.sidecar   where a layout's sidecar and work folder are, and reading and writing the sidecar
    core.dirty     content fingerprints and changed areas of a cell (live DRC, cached abstracts)
    core.threads   the cap on threads per tool run while tests run side by side (KT_DECK_THREADS)

``core`` imports nothing else from klayout-tools, so any package may import it.
"""
