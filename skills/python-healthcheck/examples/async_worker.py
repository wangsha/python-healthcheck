"""Run with python async_worker.py or python async_worker.py --offline."""

import asyncio
import json
import sys

from healthcheck import CheckRunner


async def main(online):
    async def database_check():
        await asyncio.sleep(0)
        return online, "available" if online else "unavailable"

    def disk_check():
        return True, "ok"

    async def cache_check():
        await asyncio.sleep(0)
        return online, "warm" if online else "cold"

    runner = CheckRunner(timeout=1.0, parallel=True, log_on_failure=False)
    runner.add_check(database_check)
    runner.add_check(disk_check)
    runner.add_check(cache_check, critical=False)

    report = await runner.run_async()
    print(json.dumps(report))
    return int(bool(report["failed_checks"]))


if __name__ == "__main__":
    sys.exit(asyncio.run(main("--offline" not in sys.argv)))
