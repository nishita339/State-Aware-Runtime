"""Only the isolated first-attempt worker can terminate at a controlled boundary."""
import json
import os
from pathlib import Path
import sys
from state_aware_runtime.durable_ticket import TicketRuntime, codes
from my_first_check import sensor_ok
from .service import LocalService

EXIT = {"before": 71, "after": 72, "committed": 73}


def begin(folder, job, hook=lambda point: None):
    service = LocalService(folder, initial=job["first_call"])
    service.initialize()
    runtime = TicketRuntime(folder, service, sensor_ok)
    runtime.initialize(job["op"], job["policy"])
    rows = job["rows"]
    if not runtime.publish(0, rows, codes(rows)):
        raise RuntimeError("Invalid initial report")
    runtime.start(hook)


if __name__ == "__main__":
    job = json.loads(sys.stdin.read())
    def interrupt(point):
        if point == job["crash"]:
            os._exit(EXIT[point])
    begin(Path(sys.argv[1]), job, interrupt)

