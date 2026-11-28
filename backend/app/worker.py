"""Standalone worker entrypoint (`python -m app.worker`)."""

import argparse
import time

from app.core.logging import get_logger
from app.db.session import SessionLocal
from app.services.worker import process_pending_jobs

logger = get_logger("civicfix.worker.cli")


def main() -> None:
    parser = argparse.ArgumentParser(description="CivicFix background outbox worker")
    parser.add_argument("--once", action="store_true", help="Process pending jobs once and exit")
    parser.add_argument("--interval", type=float, default=2.0, help="Polling interval in seconds")
    args = parser.parse_args()

    logger.info("CivicFix worker started")
    while True:
        with SessionLocal() as db:
            count = process_pending_jobs(db)
            if count:
                logger.info("Processed background jobs", extra={"extra_fields": {"count": count}})
        if args.once:
            break
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
