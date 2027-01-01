# Validation Rules Reference

DataGuard ships with 12 built-in rule types. All rules support `id`, `name`, `description`, `column`, `parameters`, `severity` (`CRITICAL`, `HIGH`, `MEDIUM`, `LOW`), `dimension`, and `enabled`.

| Rule Type | Required Parameters | Optional Parameters | Default Dimension |
| --- | --- | --- | --- |
| `NOT_NULL` | — | — | `completeness` |
| `NOT_EMPTY` | — | `strip_whitespace` (`true`) | `completeness` |
| `UNIQUE` | — | `ignore_nulls` (`true`), `mark_all_duplicates` (`true`) | `uniqueness` |
| `MIN_VALUE` | `min` | `strict` (`false`), `allow_null` (`true`) | `validity` |
| `MAX_VALUE` | `max` | `strict` (`false`), `allow_null` (`true`) | `validity` |
| `VALUE_RANGE` | `min`, `max` | `inclusive` (`true`), `allow_null` (`true`) | `validity` |
| `REGEX` | `pattern` | `full_match` (`true`), `allow_null` (`true`) | `validity` |
| `ACCEPTED_VALUES` | `values` (non-empty list) | `case_sensitive` (`true`), `allow_null` (`true`) | `validity` |
| `DATA_TYPE` | `expected_type` | `strict_dtype` (`false`) | `validity` |
| `REFERENTIAL_INTEGRITY` | `reference_column` + (`reference_source` or `reference_values`) | `allow_null` (`true`) | `consistency` |
| `ROW_COUNT` | at least one of `exact`, `min`, `max` | — | `completeness` |
| `CUSTOM_PYTHON_RULE` | `function_name` | any trusted kwargs | `accuracy` |

## Custom Python Rules (Trusted Registration Only)

To prevent remote code execution, DataGuard refuses inline code strings inside YAML or API requests. Register custom Python callables explicitly:

```python
from dataguard import RuleRegistry
registry = RuleRegistry()
registry.register_custom_rule("my_rule", my_callable)
```

See [`examples/custom_rule.py`](../examples/custom_rule.py) for a full working example.
