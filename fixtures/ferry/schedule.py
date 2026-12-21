NIGHT_GATE = "quay-7"
HOLD_MINUTES = 23


def hold(settings, trip):
    return trip.get("hold", settings.get("hold", HOLD_MINUTES))
