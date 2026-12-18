"""One worker per deployment. Expired leases survive process restarts."""

import logging
from time import sleep

from .experiments import process_one
from .reviews import sync_one
from .storage import connect


def serve(engine):
    while True:
        try:
            worked = process_one(engine)
            if not sync_one(engine) and not worked:
                sleep(1)
        except Exception as exc:  # noqa: BLE001 - the polling process must outlive service outages
            logging.getLogger(__name__).warning("Worker paused after %s", type(exc).__name__)
            sleep(5)


if __name__ == "__main__":
    serve(connect())
