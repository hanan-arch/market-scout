"""A very small pipeline runner: named steps, in order, timed and logged.

Small on purpose. The steps are plain functions, so moving them into Airflow or
Dagster means wrapping each one, not rewriting it.
"""
import json
import logging
import os
import subprocess
import sys
import time

from scout.core.warehouse import ROOT, db_path

log = logging.getLogger("scout")


def run_steps(name, steps, context):
    for label, step in steps:
        start = time.perf_counter()
        try:
            note = step(context)
        except Exception:
            log.error("%s | %s failed", name, label)
            raise
        log.info("%s | %-9s %5.1fs  %s", name, label, time.perf_counter() - start, note or "")
    return context


def dbt_build(selector, variables=None):
    """Run the dbt models, seeds and tests for one domain. Fails loudly.

    variables override the defaults in dbt_project.yml, e.g. {"target_cap_rate": 0.065}.
    """
    command = [sys.executable, "-m", "dbt.cli.main", "build", "--select", *selector.split(),
               "--project-dir", str(ROOT / "dbt"), "--profiles-dir", str(ROOT / "dbt"),
               "--vars", json.dumps(variables or {})]
    env = {**os.environ, "SCOUT_DB": db_path(), "DBT_SEND_ANONYMOUS_USAGE_STATS": "false"}
    done = subprocess.run(command, capture_output=True, text=True, env=env, cwd=ROOT, check=False)
    if done.returncode:
        hint = "" if done.stdout.strip() else ("dbt said nothing. Check that it can write to dbt/target and dbt/logs, "
                                               "or to DBT_TARGET_PATH and DBT_LOG_PATH.\n")
        raise RuntimeError("dbt build failed\n" + hint + done.stdout[-4000:] + done.stderr[-1000:])
    return done.stdout.strip().splitlines()[-1].split("Done. ")[-1]
