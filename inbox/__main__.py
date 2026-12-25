import argparse
import logging

import psycopg
from psycopg_pool import ConnectionPool

from . import store, worker
from .settings import Settings


def main() -> None:
    commands = argparse.ArgumentParser(prog="inbox")
    commands.add_argument("command", choices=["migrate", "worker", "retry-dead"])
    command = commands.parse_args().command
    logging.basicConfig(level=logging.INFO)
    settings = Settings.from_env()
    if command == "worker":
        with ConnectionPool(settings.database_url, min_size=1, max_size=1, open=True) as pool:
            worker.run(pool, settings.retention_days)
    with psycopg.connect(settings.database_url) as conn:
        if command == "migrate":
            store.migrate(conn)
        else:
            print(f"{store.requeue_dead(conn)} events queued again")


if __name__ == "__main__":
    main()
