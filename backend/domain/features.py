def vector(fraction, tension, lift, fiber):
    return [(fraction - 0.5) * 2, (tension - 25) / 15, lift / 6, float(fiber == "rattan")]


def at_knot(rim, sample):
    position=(sample["knot"]-1)/(rim["knot_count"]-1)
    return vector(position,sample["tension_cn"],sample["lift_mm"],rim["fiber"])
