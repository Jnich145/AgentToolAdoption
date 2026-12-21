from rules import dock_for
from fares import total


def issue(ticket):
    dock = dock_for(ticket["zone"])
    cost = total(ticket["party"])
    return {"dock": dock, "fare": cost}


def cancel(ticket):
    return refund_for(ticket["code"])
