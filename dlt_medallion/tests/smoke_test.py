#!/usr/bin/env python3
"""Post-deploy data checks for the bronze -> silver -> gold pipeline.

Auth comes from DATABRICKS_HOST / DATABRICKS_TOKEN in the environment
(or your local CLI profile via DATABRICKS_CONFIG_PROFILE).
Exits non-zero if any check fails.
"""
import argparse
import sys
import time

from databricks.sdk import WorkspaceClient
from databricks.sdk.service.sql import StatementState


def run_sql(w, warehouse_id, sql):
    resp = w.statement_execution.execute_statement(
        statement=sql, warehouse_id=warehouse_id, wait_timeout="50s"
    )
    # A cold warehouse can take longer than the 50s wait window
    while resp.status.state in (StatementState.PENDING, StatementState.RUNNING):
        time.sleep(3)
        resp = w.statement_execution.get_statement(resp.statement_id)
    if resp.status.state != StatementState.SUCCEEDED:
        raise RuntimeError(f"{resp.status.state}: {resp.status.error}")
    return resp.result.data_array[0][0]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--catalog", required=True)
    p.add_argument("--schema", required=True)
    p.add_argument("--warehouse-id", required=True)
    args = p.parse_args()

    w = WorkspaceClient()
    t = f"`{args.catalog}`.`{args.schema}`"
    results = []  # (name, passed, detail)

    def check(name, fn):
        try:
            passed, detail = fn()
        except Exception as exc:  # noqa: BLE001 - table missing, warehouse error, ...
            passed, detail = False, f"error: {exc}"
        results.append((name, passed, detail))

    def scalar(sql):
        return run_sql(w, args.warehouse_id, sql)

    def count(table):
        return int(scalar(f"SELECT COUNT(*) FROM {t}.{table}"))

    def non_empty(table):
        def fn():
            n = count(table)
            return n > 0, f"{n} rows"
        return fn

    def silver_not_larger_than_bronze():
        b, s = count("bronze_orders"), count("silver_orders")
        return s <= b, f"bronze={b}, silver={s}"

    def silver_has_no_invalid_rows():
        n = int(scalar(
            f"SELECT COUNT(*) FROM {t}.silver_orders "
            "WHERE order_id IS NULL OR amount <= 0"
        ))
        return n == 0, f"{n} invalid rows"

    def silver_has_no_duplicates():
        n = int(scalar(
            f"SELECT COUNT(*) FROM (SELECT order_id FROM {t}.silver_orders "
            "GROUP BY order_id HAVING COUNT(*) > 1)"
        ))
        return n == 0, f"{n} duplicated order_id values"

    def gold_reconciles_with_silver():
        silver = float(scalar(f"SELECT COALESCE(SUM(amount), 0) FROM {t}.silver_orders"))
        gold = float(scalar(f"SELECT COALESCE(SUM(revenue), 0) FROM {t}.gold_daily_revenue"))
        return abs(silver - gold) < 0.01, f"silver={silver:.2f}, gold={gold:.2f}"

    check("bronze_orders is not empty", non_empty("bronze_orders"))
    check("silver_orders is not empty", non_empty("silver_orders"))
    check("gold_daily_revenue is not empty", non_empty("gold_daily_revenue"))
    check("silver rows <= bronze rows", silver_not_larger_than_bronze)
    check("silver has no null ids or non-positive amounts", silver_has_no_invalid_rows)
    check("silver has no duplicate order_id", silver_has_no_duplicates)
    check("gold revenue equals silver amount", gold_reconciles_with_silver)

    failed = 0
    for name, passed, detail in results:
        print(f"[{'PASS' if passed else 'FAIL'}] {name} ({detail})")
        failed += 0 if passed else 1

    if failed:
        print(f"\n{failed} check(s) failed")
        sys.exit(1)
    print("\nAll checks passed")


if __name__ == "__main__":
    main()