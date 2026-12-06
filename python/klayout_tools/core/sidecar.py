"""A layout's sidecar file and work folder.

The sidecar sits next to the layout file and holds what must not go into the GDS: today the schematic link
(written by ``schematic.importer``). Its content format belongs to its writer; this module only knows where it
is and how it is read and written. PLT-5 adds rooms and pin plans (docs/archive/overlays.md).

    from klayout_tools.core import sidecar
    sidecar.path("ota.gds")        # "ota.gds.kt.json"
    sidecar.work_dir("ota.gds")    # "ota.gds.kt": xschem netlists and run folders
"""

import json

SUFFIX = ".kt.json"
WORK_SUFFIX = ".kt"


def path(layout_path):
    """The sidecar of the layout file ``layout_path``."""
    return layout_path + SUFFIX


def work_dir(layout_path):
    """The layout's work folder, or None for a layout without a file (callers then use a temporary folder)."""
    return layout_path + WORK_SUFFIX if layout_path else None


def read(sidecar_path):
    with open(sidecar_path) as f:
        return json.load(f)


def write(sidecar_path, data):
    """Write ``data`` as indented JSON with sorted keys, so the file diffs well in git."""
    with open(sidecar_path, "w") as f:
        json.dump(data, f, indent=1, sort_keys=True)
        f.write("\n")
