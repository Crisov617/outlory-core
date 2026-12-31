# JSON acceptance rules

A fresh file can still contain partial results or a mismatched record count.
Customize a JSON contract to match the output producer's schema:

```json
{
  "job": "example-report",
  "checks": [{
    "path": "report.json",
    "required_keys": ["source_updated_at", "items"],
    "expected_values": {"complete": true, "warning": null},
    "array_count_matches": {"items": "total"},
    "timestamp_max_age_seconds": {"source_updated_at": 86400}
  }]
}
```

- `expected_values`: each named top-level key must exist and equal the
  configured scalar, with matching JSON/Python parsed type. Boolean and integer
  values are distinct; integer and floating-point values are also distinct.
  Null requires a present null field. Strings are limited to 1024 characters,
  integers to ±(2^53−1), and floating-point values must be finite.
- `array_count_matches`: each named top-level array must exist and its length
  must equal the named top-level integer count. Boolean counts fail; zero is valid.
- `timestamp_max_age_seconds`: use the timestamp of the actual data source
  if present, rather than the report generation timestamp alone.

Run `python3 -m outlory audit contract.json --root /absolute/output-directory`
for a static snapshot. A static pass is OBSERVED_PASS, not proof the task ran.
Use the same rules for a trusted command or a registered occurrence.

Missing or mismatched claims fail; actual field values are never emitted in
check evidence. Contract values themselves may be stored locally for scheduled
verification. Do not put secrets in a contract. The producer's completion
claim and source timestamp may be false or inaccurate. These checks cannot
tell whether the data source was actually queried or whether the report is true.
