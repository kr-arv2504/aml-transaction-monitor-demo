# PR Configuration Changes

Compared `config.json` on `test_run` with `main`. This lists changed configuration values only; it does not compare generated run metrics.

## Customer profile

| Setting | main | test_run |
|---|---:|---:|
| `data_profile.country_weights.DE` | 0.12 | 0.15 |
| `data_profile.country_weights.PL` | 0.30 | 0.22 |
| `data_profile.country_weights.US` | 0.23 | 0.28 |
| `data_profile.segment_weights.corporate` | 0.20 | 0.25 |
| `data_profile.segment_weights.retail` | 0.50 | 0.35 |
| `data_profile.segment_weights.sme` | 0.30 | 0.40 |
| `data_profile.risk_category_weights.high` | 0.15 | 0.20 |
| `data_profile.risk_category_weights.low` | 0.55 | 0.45 |
| `data_profile.risk_category_weights.medium` | 0.30 | 0.35 |

## Reference-data configuration

Added the following keys under `reference_data`:

| Setting | test_run |
|---|---|
| `reference_data.country_list_version` | `synthetic-countries-v2` |
| `reference_data.blacklist_version` | `synthetic-watchlist-v2` |
| `reference_data.customer_risk_rating_version` | `synthetic-risk-ratings-v2` |

These are version labels in config; no blacklist contents or screening behavior were added.

## AML rule changes

| Setting | main | test_run |
|---|---:|---:|
| `rules.pass_through.min_amount` | 7000 | 6500 |
| `rules.structuring.threshold` | 12000 | 10000 |
| `rules.velocity.min_amount` | 5000 | 4500 |

No other `rules.*` values changed in the PR config diff.
