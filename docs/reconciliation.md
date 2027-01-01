# Source-to-Target Reconciliation

DataGuard compares source and target datasets beyond naive row counts so silent ETL defects (missing rows masked by duplicates, null shifts, or sign flips) are caught immediately.

## Capabilities

- **Count & key-set diff**: Source count, target count, matched keys, missing target keys, extra target keys.
- **Key integrity**: Duplicate primary keys and null primary keys detected on both source and target.
- **Column-level diff**: Value mismatches, null-vs-non-null differences, configurable `numeric_tolerance`, and `decimal_precision` quantization.
- **Aggregate reconciliation**: `sum`, `min`, `max`, `mean`, and `non_null_count` comparisons across numeric columns.
- **Row-hash fast path**: Set `use_row_hash: true` for order-invariant 64-bit hash verification before row-by-row diffing.
- **Distributed PySpark execution**: Uses `left_anti` joins, `groupBy` duplicate detection, `inner` joins, and Spark aggregations without collecting full DataFrames into the driver.

## CLI Example

```bash
dataguard reconcile \
  --source datasets/source_transactions.csv \
  --target datasets/target_transactions.csv \
  --key transaction_id \
  --tolerance 0.0001
```
