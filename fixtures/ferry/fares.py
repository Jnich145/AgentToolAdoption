ONE_WAY = 7
ROUND_TRIP = 12


def total(party):
    discount = 2 if party >= 4 else 0
    return party * ONE_WAY - discount
