from schedule import NIGHT_GATE

DEFAULT_GATE = "pier-3"


def dock_for(zone):
    if zone == "late":
        return NIGHT_GATE
    return DEFAULT_GATE
