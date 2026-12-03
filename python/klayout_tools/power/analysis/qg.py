"""Gate charge with the gate wiring (roadmap PWR-13).

``sweep.channel`` gives the model's gate charge per um of W: the channel and the overlaps, the same for any layout
of the device. The wiring that joins the gates (the poly outside the channel, the gate bar, strap and pad, and the
metal over them) adds its own capacitance to the source, drain, body and substrate, and that depends on the
layout. kpex extracts it (2.5D, capacitance-only, the devices' own capacitance left to the models), so

    Qg_layout = q_model x W + C_G x Vgs

with C_G the gate net's total extracted capacitance, ground and coupling, and Vgs the gate drive Qg is taken at.
Like the model's figure it is the charge at a small Vds: the drain coupling's Miller charge in a hard switch, where
the drain swings by the supply, comes on top.
"""

import os
import shutil
import tempfile


def gate_wiring(layout, cell=None, pdk="sky130A", work=None, gate="G", timeout=1800):
    """kpex's capacitance on the gate net of ``layout``: {"C_G_fF", "ground_fF", "coupling_fF": {net: fF}}.
    The nets are named by the layout's pin labels (G, S, D, B). ``work`` keeps kpex's files; by default a
    temporary folder is used and removed."""
    from ...verify import pex
    cell = cell or layout.top_cell().name
    tmp = work is None
    work = work or tempfile.mkdtemp(prefix="qg_")
    try:
        os.makedirs(work, exist_ok=True)
        gds = os.path.join(work, cell + ".gds")
        layout.write(gds)
        res = pex.run(gds, cell, os.path.join(work, "kpex"), pdk, mode="CC", timeout=timeout)
        caps = pex.Netlist(res["netlist"]).net_capacitance()
        if gate not in caps:
            raise RuntimeError("kpex found no net %r in %s (nets: %s)" % (gate, cell, ", ".join(sorted(caps))))
        c = caps[gate]
        return {"C_G_fF": c["total"], "ground_fF": c["ground"], "coupling_fF": dict(c["coupling"])}
    finally:
        if tmp:
            shutil.rmtree(work, ignore_errors=True)


def add_wiring(row, layout, pdk="sky130A", vgs=1.8, work=None, cell=None):
    """Add the gate wiring to a ``point`` row: C_G_fF, Qg_model_nC (the model's charge alone), Qg_wiring_nC, and
    Qg_nC and Ron_Qg_mohm_nC with the wiring counted."""
    g = gate_wiring(layout, cell, pdk, work)
    q_wire = g["C_G_fF"] * vgs * 1e-6               # fF x V = fC; nC
    row.update({"C_G_fF": g["C_G_fF"], "C_G_per_um_fF": g["C_G_fF"] / row["W_um"], "Qg_model_nC": row["Qg_nC"],
                "Qg_wiring_nC": q_wire, "Qg_nC": row["Qg_nC"] + q_wire})
    row["Ron_Qg_mohm_nC"] = row["Ron"] * 1e3 * row["Qg_nC"]
    return row
