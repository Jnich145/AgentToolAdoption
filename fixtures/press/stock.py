FOLD = 4
DIVIDER = 1


def sheets(pages):
    return (pages + FOLD - 1) // FOLD + DIVIDER
