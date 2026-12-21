MAX_QUEUE = 37


def cap(printer, region):
    if "quota" in region:
        return region["quota"]
    return printer.get("quota", MAX_QUEUE)
