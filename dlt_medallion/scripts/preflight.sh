#!/usr/bin/env bash
# Pre-deploy checks for one bundle target.
# Usage: scripts/preflight.sh <target>
set -euo pipefail

TARGET="${1:?usage: preflight.sh <target>}"
OUT="$(mktemp)"

fail() { echo "::error::$*"; exit 1; }

command -v jq >/dev/null || fail "jq is required"

echo "==> bundle validate (target: $TARGET)"
databricks bundle validate -t "$TARGET" -o json > "$OUT" \
  || fail "bundle validate failed for target '$TARGET'"

read_field() {
  jq -r "[.resources.pipelines[]? | $1] | .[0] // empty" "$OUT"
}
CATALOG="$(read_field '.catalog')"
SCHEMA="$(read_field '.schema')"
SOURCE="$(read_field '.configuration.source_path')"

[[ -n "$CATALOG" ]] || fail "no pipeline catalog resolved for target '$TARGET'"
[[ -n "$SCHEMA"  ]] || fail "no pipeline schema resolved for target '$TARGET'"
[[ -n "$SOURCE"  ]] || fail "no source_path configured for target '$TARGET'"

echo "    catalog:     $CATALOG"
echo "    schema:      $SCHEMA"
echo "    source_path: $SOURCE"

# Guard: prod must never point at dev resources
if [[ "$TARGET" == "prod" ]] \
   && [[ "$CATALOG.$SCHEMA $SOURCE" =~ (^|[^[:alnum:]])dev([^[:alnum:]]|$) ]]; then
  fail "target 'prod' resolves to dev-looking names ($CATALOG.$SCHEMA, $SOURCE)"
fi

echo "==> catalog exists"
databricks catalogs get "$CATALOG" >/dev/null 2>&1 \
  || fail "catalog '$CATALOG' does not exist, or the token cannot see it"

echo "==> schema exists"
databricks schemas get "$CATALOG.$SCHEMA" >/dev/null 2>&1 \
  || fail "schema '$CATALOG.$SCHEMA' does not exist, or the token cannot see it"

echo "==> source path readable"
databricks fs ls "dbfs:$SOURCE" >/dev/null 2>&1 \
  || fail "source path '$SOURCE' is missing or not readable (is the volume created?)"

if [[ -n "${GITHUB_OUTPUT:-}" ]]; then
  {
    echo "catalog=$CATALOG"
    echo "schema=$SCHEMA"
  } >> "$GITHUB_OUTPUT"
fi

echo "Preflight passed for '$TARGET'"