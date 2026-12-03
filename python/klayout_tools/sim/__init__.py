"""Simulation: testbench configs that switch cells between schematic and extracted views (roadmap SIM-1).

    from klayout_tools.sim import config
    deck, notes = config.assemble("tb_ota5t.spice", config.Config(default="rc"), work, extract=True)
    config.simulate(deck)                       # {"a0": ..., "ugbw": ...}

    python3 -m klayout_tools.sim tb_ota5t.spice --compare schematic,rc,c --extract
"""
