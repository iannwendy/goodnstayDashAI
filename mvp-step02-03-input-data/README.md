# goodNstay STEP 02–03 MVP Synthetic Input Data Package (20 Hotels, 15 Months)

> **Scope (`DEC-AIDA-004` C01–C10)**: Deliverables **D01–D04 ONLY** for **STEP 02 (GoodNStay BE Logical Export)** and **STEP 03 (GA4 Raw Event Stream + `observation_windows` Mock Metadata)**.  
> **Strictly Out of Scope**: STEP 04–10 (preprocessing, KPI computation, analytical outputs, `WIN`/`LOSS_TO_OTHER`/`NO_WINNER` baked into raw BE, `payment_*`/post-booking GA4 events, DB migrations, live GA4/STAG/PROD event transmission, Finance/RBAC/UI changes).  
> **Property Scope**: Accommodation — **Hotel only** (`accommodation-config` `id="acfg_1"`, `code="hotel"`). Zero real hotels, zero PII.  
> **Time Window (UTC)**: `[2025-09-01T00:00:00Z, 2026-12-01T00:00:00Z)` (15 full UTC calendar months, anchored by `hotel_bids.createdAt`; global cutoff `2026-12-01T00:00:00Z`).

---

## 1. Deliverable Structure

```text
mvp-step02-03-input-data/
├── README.md                                        # This package guide & reproduction runbook
├── config/
│   └── generation_contract.json                     # Single-source-of-truth contract & deterministic seeds (Gate 1 approved)
├── spec_baseline/
│   ├── BASELINE_CONTRACT.md                         # Consolidated baseline contract & logged source gaps
│   ├── be_schema_extracted.json                     # Extracted BE schema provenance
│   ├── ga4_schema_extracted.json                    # Extracted GA4 schema provenance
│   └── sources_inventory.json                       # Accessible vs inaccessible sources inventory
├── d01_data_dictionary/                             # D01 — Unified Data Dictionary (BE + GA4)
│   ├── D01_Data_Dictionary.md                       # Human-readable contract, join graph, comparability & missingness rules
│   ├── BE_data_dictionary.csv                       # 101 field rows across 6 BE entities with availability_status
│   ├── GA4_tracking_dictionary.csv                  # 200 param rows across 13 groups + 8 supporting events + observation_windows
│   └── join_map.json                                # Machine-readable PK/FK lineage & CSV/JSONL parity spec
├── d02_be_dataset/                                  # D02 — BE Synthetic Dataset (Clean Main Data, 6 entities)
│   ├── hotel_branches.jsonl                         # 20 synthetic hotels (10 VN: 4 DN/3 HCM/3 HN; 10 KR: 4 Seoul/3 Busan/3 Jeju)
│   ├── hotel_room_configs.jsonl                     # 90 logical room configs (3-6/hotel; Strapi oneToOne caveat documented)
│   ├── customer_requests.jsonl                      # 13,948 Hotel bid requests (non-uniform 0..4 bids/request)
│   ├── hotel_bids.jsonl                             # 34,800 bids (exact 17,100 VN + 17,700 KR; 0 delta across all 30 month×country cells)
│   ├── bid_room_options.jsonl                       # 32,254 room-option lines (incl. superseded v1 on 24 manual resubmits)
│   ├── accommodation_bookings.jsonl                 # 9,123 bookings (CONFIRMED / CANCELLED / REFUNDED; VND/KRW only)
│   ├── catalog_reference.json                       # Verified vs mock-only catalog mappings
│   └── be_generation_manifest.json                  # Deterministic BE build manifest, Class A/B registry & SHA-256 hashes
├── d03_ga4_dataset/                                 # D03 — GA4 Synthetic Raw Dataset (Clean Main Data)
│   ├── ga4_raw_events.jsonl                         # 181,922 raw events (typed event_params) — DO NOT double-count with CSV!
│   ├── ga4_raw_events.csv                           # Exact 1:1 lossless 15-column CSV mirror of the same 181,922 events
│   ├── observation_windows_requests.jsonl           # 13,948 request-level mock metadata rows (asOf <= 2026-12-01T00:00:00Z)
│   ├── observation_windows_bids.jsonl               # 34,800 bid-level mock metadata rows (FULL / PARTIAL / UNKNOWN / NOT_APPLICABLE)
│   └── ga4_generation_manifest.json                 # Deterministic GA4 build manifest, Class A/B registry & SHA-256 hashes
├── quality_test_cases/                              # Isolated Class B Fault-Injection Fixtures (50 reserved *_qt_* IDs)
│   ├── qt_customer_requests.jsonl                   # 3 rows (missing required fields, post-cutoff)
│   ├── qt_hotel_bids.jsonl                          # 16 rows (3×2 dup PKs, missing fields, orphan FKs, post-cutoff)
│   ├── qt_accommodation_bookings.jsonl              # 5 rows (missing status, request mismatch, post-cutoff)
│   ├── ga4_quality_test_events.jsonl                # 33 rows / 28 reserved IDs (5×2 dup, missing, orphan, mismatch, post-cutoff)
│   ├── ga4_quality_test_events.csv                  # Exact 1:1 lossless CSV mirror of ga4_quality_test_events.jsonl
│   └── observation_windows_quality_test.jsonl       # 1 row (obs_qt_postcut_01 with asOf > 2026-12-01T00:00:00Z)
├── d04_validation_report/                           # D04 — Coverage & Validation Report (42/42 Checks PASS)
│   ├── D04_Coverage_and_Validation_Report.md        # Vietnamese executive & technical QA report with traceability tables
│   ├── validation_results.json                      # Machine-readable audit output (42/42 PASS, 0 FAIL)
│   ├── summary_by_hotel_month.csv                   # 300 rows (20 hotels × 15 UTC months, 0 empty cells)
│   ├── summary_by_country_month.csv                 # 30 rows (15 months × VN/KR, target vs actual, delta=0 everywhere)
│   ├── scenario_examples_index.csv                  # 206 concrete (request_id, bid_id, event_uid) traces across 48 scenarios
│   ├── quality_cases_registry.csv                   # 519 registered quality cases (469 Class A + 50 Class B, 100% verified)
│   └── SHA256SUMS.txt                               # Full package SHA-256 integrity manifest (38 files)
└── scripts/                                         # Zero-dependency Python 3 deterministic generators & independent validator
    ├── generate_be_data.py                          # Builds D02 + BE Class B from config/generation_contract.json
    ├── generate_ga4_data.py                         # Builds D03 + GA4 Class B from D02 + config/generation_contract.json
    └── validate_all.py                              # Independent zero-trust auditor (42 checks) + D04 table & SHA-256 generator
```

---

## 2. Verified Key Metrics

| Metric | Value | Status |
| :--- | :--- | :-: |
| Independent QA Validator (`scripts/validate_all.py --strict`) | **42 / 42 PASS (0 FAIL)** *(incl. `BE-CAUSAL-01`, `GA4-CAUSAL-01`, `GA4-POS-01`)* | PASS |
| Synthetic Hotels / Logical Room Configs | **20 hotels** (10 VN, 10 KR; 300/300 hotel×month cells > 0) / **90 room configs** (3–6/hotel) | PASS |
| Customer Requests / Hotel Bids | **13,948 requests** (natural 0..4 bids/req) / **34,800 bids** (exact `17,100 VN + 17,700 KR`, 0 delta) | PASS |
| Submitted Offers / Unsubmitted Opportunities | **27,315 (78.49%)** submitted (`13,972` Auto + `13,343` Manual) / **7,485 (21.51%)** unsubmitted | PASS |
| Bid Room Options / Accommodation Bookings | **32,254 options** / **9,123 bookings** (`CONFIRMED 85.89%`, `CANCELLED 9.12%`, `REFUNDED 4.99%`) | PASS |
| Clean GA4 Raw Events (Single Stream; JSONL == CSV 1:1) | **181,922 events** across all **13 tracking groups (`G01–G13`)** + **8 supporting events** (0 `payment_*`) | PASS |
| Submitted Offer Tracking Missingness (`UNKNOWN + PARTIAL`) | **12.04%** (`1,763 UNKNOWN` + `1,527 PARTIAL` out of `27,315`), plus `2,634` `FULL` 0-event offers | PASS |
| Causal Lifecycle Integrity | **0** late peer `respondAt > booking.createdAt`, **0** post-award GA4 events, **0** `total_offers_count`/`card_position` causal violations | PASS |
| Class A Registered Main Cases / Class B Isolated Faults | **469 Class A** (24 valid historical v1 resubmits, 320 valid cumulative checkpoint sessions, 60 non-comparable 3-axis, 35 missing/conflicting award, 30 submission traps) + **50 Class B** (`50/50` verified triggers) | PASS |
| Anti-Leakage & PII Audit | **0** derived STEP 01/04 columns/enums, **0** real hotel names, **0** PII/emails/phones/PANs, **0** post-cutoff leaks | PASS |

---

## 3. Deterministic Reproduction & Verification

Requirements: **Python 3.9+** (standard library only — zero third-party packages required, zero network calls).

Run all commands from the `mvp-step02-03-input-data/` directory:

```bash
# 0. GitHub Quick-Restore (if cloned from GitHub, decompress lossless gzip mirrors of the >90 MB GA4 files first)
gunzip -k d03_ga4_dataset/ga4_raw_events.jsonl.gz d03_ga4_dataset/ga4_raw_events.csv.gz
# (Or regenerate both byte-identically offline via: python3 scripts/generate_ga4_data.py)

# 1. Verify existing deliverable checksums (before or after regeneration)
shasum -a 256 -c d04_validation_report/SHA256SUMS.txt

# 2. Regenerate D02 BE Synthetic Dataset + Class B BE (~2.4s, byte-identical with be_seed=20250902)
python3 scripts/generate_be_data.py

# 3. Regenerate D03 GA4 Synthetic Raw Dataset + observation_windows + Class B GA4 (~12.2s, byte-identical with ga4_seed=20250903)
python3 scripts/generate_ga4_data.py

# 4. Run full independent zero-trust QA audit (42 checks, ~7.8s)
python3 scripts/validate_all.py --strict

# Optional: refresh D04 JSON/CSV summary tables and SHA256SUMS.txt
python3 scripts/validate_all.py --write-d04 --write-sha256 --strict
```

### Seeds Locked in `config/generation_contract.json`
- `master_seed`: `20250901`
- `be_seed`: `20250902`
- `ga4_seed`: `20250903`
- `quality_test_seed`: `20250904`

### Important Usage Notes
1. **Do NOT double-count GA4 files**: `d03_ga4_dataset/ga4_raw_events.jsonl` and `d03_ga4_dataset/ga4_raw_events.csv` are exact 1:1 representations of the identical 181,922 events (same applies to `quality_test_cases/ga4_quality_test_events.jsonl` and `.csv`).
2. **Do NOT discard valid Class A historical/cumulative data**: Superseded v1 `bid_room_options` referenced before `supersededAt` (`24` resubmitted manual bids) and multi-checkpoint `explore_stay_active_time_summary` rows (`320` view sessions) are **valid historical/cumulative data**, NOT errors.
3. **Never transmit mock events to live systems**: All files are strictly offline MVP exercise inputs.
