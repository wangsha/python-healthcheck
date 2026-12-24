"""Run with python worker.py or python worker.py --offline."""

import json
import sys

from healthcheck import CheckRunner


def main(online):
    def database_check():
        return online, "available" if online else "unavailable"

    report = CheckRunner(checkers=[database_check], log_on_failure=False).run()
    print(json.dumps(report))
    return int(bool(report["failed_checks"]))


if __name__ == "__main__":
    sys.exit(main("--offline" not in sys.argv))
