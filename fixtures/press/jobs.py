from ink import choose
from stock import sheets


def send(job):
    tone = choose(job["finish"])
    count = sheets(job["pages"])
    return {"ink": tone, "units": count}


def recall(job):
    return void_run(job["id"])
