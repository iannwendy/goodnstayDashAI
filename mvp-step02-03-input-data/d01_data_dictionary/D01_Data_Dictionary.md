# D01 — Unified Data Dictionary (STEP 02 GoodNStay BE + STEP 03 GA4)

> **Project**: goodNstay STEP 02–03 MVP Synthetic Input Data (20 Synthetic Hotels, 15 Months)  
> **Decision Baseline**: `DEC-AIDA-004` (calibrated `C01–C10`), `Workbook v4`, live Staging API verification, and `spec_baseline/BASELINE_CONTRACT.md`  
> **Scope Boundary**: **STEP 02 (BE Logical Export — 6 Entities) & STEP 03 (GA4 Raw Event Stream — 13 Tracking Groups + Supporting Events + `observation_windows` Mock Metadata) ONLY.** **STEP 04–10** (preprocessing, KPI calculation, analytical outputs, WIN/LOSS classification, DB migrations, live GA4/STAG/PROD event transmission, Finance/RBAC/UI changes) are **strictly OUT OF SCOPE**.  
> **Property Scope**: **Accommodation — Hotel only.** `Current Hotel` is the logged-in branch anchored by `hotel_branches.id`; peer hotels in the same request are internal comparison objects only and are never exposed individually.

---

## 1. Companion Files in Deliverable D01

| File | Format | Purpose |
| :--- | :--- | :--- |
| [`D01_Data_Dictionary.md`](./D01_Data_Dictionary.md) | Markdown | Unified human-readable contract: timeline/cutoff, provenance boundaries, BE & GA4 schemas, join lineage, comparability rules, missingness semantics, and quality-case classification. |
| [`BE_data_dictionary.csv`](./BE_data_dictionary.csv) | CSV (11 columns) | Field-level dictionary for all **6 BE entities** (`hotel_branches`, `hotel_room_configs`, `customer_requests`, `hotel_bids`, `bid_room_options`, `accommodation_bookings`) with explicit `availability_status` (`source-verified` vs `unverified / mock-only`). |
| [`GA4_tracking_dictionary.csv`](./GA4_tracking_dictionary.csv) | CSV (11 columns) | Event & parameter-level dictionary for GA4 envelope fields, **all 13 tracking groups**, **8 in-scope supporting events**, and **`observation_windows` mock metadata** (request-level & bid-level). |
| [`join_map.json`](./join_map.json) | JSON | Machine-readable PK/FK join graph, opaque string ID namespace contract, Strapi cardinality caveats, catalog mappings, and CSV/JSONL parity specification. |

---

## 2. Provenance & Source-Honesty Classification (`availability_status`)

Per `DEC-AIDA-004` (`C01–C10`), no production field, production enum, or unverified catalog code may be invented. Every item in `BE_data_dictionary.csv` and `GA4_tracking_dictionary.csv` uses one of four explicit `availability_status` tags:

| Tag | Meaning | Examples |
| :--- | :--- | :--- |
| `source-verified` | Confirmed directly in accessible authoritative sources (`DEC-AIDA-004` PDF, `Workbook v4`, live Staging APIs `services.stag.goodnstay.com` / `partners.stag.goodnstay.com`, Partner Ops Staging QA audit, or `[GNS] Database Schema.xlsx`). | All 6 `bidStatus` values; `bookingStatus` (`CONFIRMED`/`CANCELLED`/`REFUNDED`); `VN-DN`/`VN-HCM`/`VN-HN`/`KR-11`/`KR-26`/`KR-49`; `roomTypes`/`bedTypes`/`serviceTypes`; GA4 canonical keys (`event_uid`, `customer_request_id`, `hotel_bid_id`, `room_option_id`, `user_pseudo_id`, `ga_session_id`, `view_session_id`). |
| `partially-verified` | Field or subset of values is verified in Staging/PDF/Workbook v4, while exact Strapi schema detail or Confluence STEP 01/03 verbatim text could not be inspected (`MISSING-CONF-198967340` / `MISSING-GH-STRAPI`). | `customer_requests.requestStatus` (4 values Staging-verified; `expired` state-machine-referenced); `hotel_bids.responseTime` (field verified, unit `seconds` unverified); `explore_stay_active_time_summary` core metrics (captured in Workbook v4 r43, exact snake_case names unverified). |
| `mock-only` | Explicitly scoped synthetic metadata or unverified catalog codes introduced strictly for the MVP exercise (never claimed as production BE/GA4 schema or production catalog). | `observation_windows` (`requestId`, `bidId`, `asOf`, `sourceComplete`, `coverage`, `measuredEvents`); `viewTypes` concrete keys (`cityView`, `oceanView`, etc.); `bid_room_options` historical version helpers (`optionVersion`, `isSuperseded`, `supersededAt`); `hotel_branches.destinationLabel`, `eloScore`, `mediaCount`; `hotel_room_configs.mediaCount`; `pricingDetails.priceBasis`; `explore_stay_active_time_summary` checkpoint flags (`checkpoint_seq`, `is_cumulative`, `flush_reason`); `offer_card_impression` unqualified-view flags (`visible_pct`, `visible_duration_ms`, `is_qualified_impression`). |
| `unverified-nullable` | Field name appears in PDF references but is absent from accessible Staging DTOs and Strapi schema is inaccessible; kept strictly `null` in clean data and explicitly flagged. | `customer_requests.segmentType` (strictly `null` on clean data — NEVER used for `solo/couple/family/group`). |

### Explicit Source Gaps Logged (Zero Silent Fabrication)
1. **`MISSING-CONF-198967340`** — Confluence `Tài liệu Hotel Partner Analytics — Tiếng Việt` (STEP 01–03, STEP 03.1–3.3): intern account lacks Confluence permission (verified via API, MCP, and read-only Chrome).
2. **`MISSING-DECAIDA003-PACK`** — Mentor-only `GoodNStay_Hotel_Analytics_DEC-AIDA-003_Input_Pack.zip`: not attached to Confluence per PDF p.11; absent on Drive/Jira/local disk.
3. **`MISSING-GH-STRAPI`** — `Tali-Optibide/ota-admin-strapi@42738a0e8f503cd870c2a1e9376fe9b59b7de044`: private repo (`HTTP 404`), mitigated via live Staging APIs and PDF pp. 4–5.

---

## 3. Global Timeline, Cutoff & Timezone Contract

| Rule | Specification |
| :--- | :--- |
| **Exercise Window (Strict UTC)** | `[2025-09-01T00:00:00Z, 2026-12-01T00:00:00Z)` — 15 full UTC calendar months (`2025-09` through `2026-11`). Enables YoY comparison for months `09–11` (`2025` vs `2026`); do NOT extend window. |
| **Monthly Volume Anchor** | Counted strictly by **`hotel_bids.createdAt` (UTC month)**. This is the unified exercise convention and does not alter any production dashboard date anchor. |
| **Global Cutoff (Clean Events/Outcomes)** | **`2026-12-01T00:00:00Z`** (strict exclusive upper bound `<`). In clean main D02/D03 data, ZERO BE/GA4 event or outcome timestamps (`customer_requests.createdAt`, `hotel_bids.createdAt`, `hotel_bids.respondAt`, `hotel_bids.cancelledAt`, `accommodation_bookings.createdAt`, `ga4.event_timestamp`) may be `>= 2026-12-01T00:00:00Z` (`>= 1796083200000000` us). Post-cutoff events (`>= 2026-12-01T00:00:00Z`) exist ONLY in isolated Class B `quality_test_cases/`. |
| **`observation_windows.asOf` Cutoff** | **`<= 2026-12-01T00:00:00Z`** (inclusive upper bound per PDF p.8 — exact cutoff `2026-12-01T00:00:00Z` is valid for open requests/bids near cutoff). Class B post-cutoff `observation_windows` fault (`obs_qt_postcut_01`) is strictly `> 2026-12-01T00:00:00Z`. |
| **Stay Dates (`checkInDate` / `checkOutDate`)** | Stay period only; MAY fall in a later month than `hotel_bids.createdAt` and MAY extend past `2026-12-01` (e.g., late-Nov 2026 requests with 4–30+ day lead times). |
| **Open Requests (`~1%`)** | Realistic open TTL near cutoff (e.g., `createdAt` in late `2026-11-30` with `expiredAt > 2026-12-01T00:00:00Z`), zero bookings, bids in `pending` / `waiting`. |
| **Timestamps & Local Timezone** | Store all timestamps in **UTC** (`ISO-8601 Z` in BE JSONL and `int64` UTC microseconds + `event_date` YYYYMMDD UTC in GA4) AND preserve each hotel's IANA local timezone (`Asia/Ho_Chi_Minh` for VN, `Asia/Seoul` for KR) for downstream reporting prep. |
| **`updatedAt` Guardrail** | **NEVER** treat `updatedAt` as status transition history. Omitted from logical export; explicit lifecycle timestamps (`createdAt`, `respondAt`, `expiredAt`, `cancelledAt`, `accommodation_bookings.createdAt`, `supersededAt`) carry transition ordering. |

---

## 4. Forbidden Raw Fields & Anti-Leakage Guardrails (`DEC-AIDA-004`)

The following MUST **NEVER** appear inside raw BE (`d02_be_dataset/`) or raw GA4 (`d03_ga4_dataset/`):
1. **No derived STEP 01 outcome enums or columns** in raw BE: NO `WIN`, `LOSS_TO_OTHER`, `NO_WINNER`, `PENDING`, `UNKNOWN`, `outcome`, `price_bucket`, `loss_reason`, `win_reason`, or pre-computed KPIs.
2. **No invented traveler `segment` enum** (`solo` / `couple` / `family` / `group`) in raw BE: traveler party profiles are expressed strictly via `guestCount` + `guestComposition` (`{adults, children, infants, pets}`) + `roomCount`.
3. **No `budget` / `standard` / `premium` catalog enum** on `hotel_branches`: price positioning exists strictly as generator distribution metadata in `config/generation_contract.json`, NEVER as a BE catalog column.
4. **No standalone `accommodationType` enum** on `customer_requests`: represented as a relation projection `{"id": "acfg_1", "code": "hotel"}` referencing Strapi `accommodation-config` (`id = 1`, `accommodationType = "hotel"`).
5. **No `payment_*` or post-booking GA4 events** in STEP 03.
6. **No real hotels, real addresses, real contacts, free-text PII, or payment card tokens** anywhere in D01–D04.
7. **No DB migrations, physical join tables, production versioning systems, or live event transmission** to GA4 / Staging / Production.

---

## 5. STEP 02 — BE Logical Export Schema (6 Entities)

Export format: UTF-8 **JSONL** (`.jsonl`, 1 JSON object per line) per entity in `d02_be_dataset/`, plus read-only `catalog_reference.json`. All PK/FK IDs use one consistent **opaque string namespace** across BE, GA4, and `observation_windows`.

### 5.1 Entity Overview & Scale Targets

| # | Entity Export File | Strapi Content-Type | Grain | Target Scale | Primary Key |
| :-: | :--- | :--- | :--- | :--- | :--- |
| 1 | `hotel_branches.jsonl` | `hotel-branch` | 1 row per synthetic hotel | **20** (mandatory: 10 VN, 10 KR) | `id` (`hb_<cc>_<city>_<nn>`) |
| 2 | `hotel_room_configs.jsonl` | `hotel-room-config` | 1 row per logical room config *(see caveat below)* | **90** (target 60–120; 3–6/hotel) | `id` (`hrc_<cc>_<city>_<nn>_r<mm>`) |
| 3 | `customer_requests.jsonl` | `customer-request` | 1 row per Hotel bid request | **~12,000–14,500** (driven naturally by partial-pool matching) | `id` (`req_<YYYYMM>_<cc>_<seq>`) |
| 4 | `hotel_bids.jsonl` | `hotel-bid` | 1 row per eligible hotel opportunity/bid *(resubmit updates same row)* | **34,800** (`17,100` VN + `17,700` KR) | `id` (`bid_<YYYYMM>_<cc>_<seq>`) |
| 5 | `bid_room_options.jsonl` | `bid-room-option` | 1 row per room-option line in a submitted bid *(incl. superseded v1 on resubmit)* | **~33,000–38,000** (1–2 lines/submitted bid + historical v1) | `id` (`bro_<YYYYMM>_<cc>_<seq>_<k>`) |
| 6 | `accommodation_bookings.jsonl` | `booking` (`productType="accommodation"`) | 1 row per valid accommodation award | **~7,500–8,200** (~65% of eligible requests minus registered missing-award cases) | `id` (`bkg_<YYYYMM>_<cc>_<seq>`) |

> **CRITICAL SOURCE CARDINALITY CAVEAT (`hotel-room-config.hotelBranch`)**: At audited `ota-admin-strapi` revision `42738a0e8f503cd870c2a1e9376fe9b59b7de044` (PDF p.5), `hotel-room-config.hotelBranch` is declared **`oneToOne`**. Exporting **3–6 logical room configs per hotel (90 total)** is strictly a **logical export organization for the MVP exercise** and MUST NOT be claimed as physical Strapi cardinality or used to justify a DB migration. Verify actual export/mapping with the BE owner before real data extraction.

### 5.2 Raw Status Enums & Evidence Guardrails

| Entity.Field | Allowed Raw Values | Provenance | Guardrails |
| :--- | :--- | :--- | :--- |
| `hotel_bids.bidStatus` | `pending`, `waiting`, `accepted`, `rejected`, `expired`, `cancelledByHotel` | `source-verified` (all 6) | Never infer traveler rejection from raw `rejected` alone (unsubmitted opportunities also become `rejected` when another hotel wins or request closes). |
| `customer_requests.requestStatus` | `open`, `completed`, `cancelled`, `cancelledNoMatchedHotel`, `expired` | `partially-verified` (first 4 Staging-verified; `expired` state-machine-referenced, unverified in Strapi schema) | `cancelledNoMatchedHotel` has `isNoMatchedHotel = true`, **0 `hotel_bids`**, **0 `accommodation_bookings`**, and NEVER counts as a hotel loss. |
| `accommodation_bookings.bookingStatus` | `CONFIRMED`, `CANCELLED`, `REFUNDED` | `source-verified` (PDF p.5) | `productType` is always `"accommodation"`. Include all 3 statuses plus registered missing-award-evidence cases; DO NOT invent custom post-cancel/refund outcome remapping. |

### 5.3 Multi-Field Submission Evidence & Pricing Comparability Contract
- **Valid Submitted Offer** (`~75–85%` of `hotel_bids`):
  1. `respondAt != null` (`customer_requests.createdAt <= hotel_bids.createdAt <= respondAt < 2026-12-01T00:00:00Z`) and consistent `responseTime` (seconds; ~1–2% of valid Auto-Bids may have sub-second `responseTime = 0` with `respondAt == createdAt` AND active `bidRoomOptions`, contrasting with unsubmitted `responseTime = 0` traps).
  2. `bidRoomOptions` is non-empty (`>= 1` active `bid_room_options.id` where `isSuperseded == false`), and all `roomOptions[]` belong to `hotel_bids.hotelBranch`.
  3. **Reconciliation Formula (Locked Global Clean Basis — Production `15%` Fee + `10%` VAT)**:
     - Each active `bid_room_options.unitPrice` is hotel base rate per room per night (`HOTEL_BASE_RATE`), with `bid_room_options.totalPrice = quantity * nights * unitPrice` (equals sum of `nightlyBreakdown[].lineTotal` when present).
     - `sum(active bid_room_options.quantity) == hotel_bids.totalRooms == customer_requests.roomCount`.
     - `hotel_bids.pricingDetails.basePrice == sum(active bid_room_options.totalPrice)`.
     - `feePercent = 15`, `feePrice = round(basePrice * 0.15)`, `subTotalPrice = basePrice + feePrice`, `vat = 10`, `vatPrice = round(subTotalPrice * 0.10)`, `totalPrice = subTotalPrice + vatPrice`, `priceBasis = "TAX_AND_FEE_INCLUDED"`.
     - `hotel_bids.totalPrice == hotel_bids.pricingDetails.totalPrice` and `accommodation_bookings.totalPrice == winning_bid.totalPrice`.
- **Valid Unsubmitted Opportunity** (`~15–25%` of `hotel_bids`):
  - `respondAt = null`, `responseTime = null`, `bidRoomOptions = []`, `totalPrice = null`, `totalRooms = null`, `pricingDetails = null`, `bidStatus` in `{pending, rejected, expired, cancelledByHotel}`.
  - Exceptions ONLY in explicitly registered `ambiguous_submission_trap` cases (`responseTime = 0` or stale `totalPrice` without `respondAt`/`bidRoomOptions`) proving that single fields never establish fast response or submission.
- **Non-Comparable Price/Currency Cases**:
  - Clean comparable peers in the same request share identical `currency` (`VND` or `KRW`), same `roomCount`/`nights`, and `priceBasis = "TAX_AND_FEE_INCLUDED"`.
  - Registered non-comparable cases span all 3 PDF p.5 comparability axes: (a) currency mismatch (`currency = "USD"` in a `VND`/`KRW` request, non-winning), (b) fee/tax basis mismatch (`priceBasis = "TAX_EXCLUDED"`, `vat = 0`, non-winning), (c) room/night scope mismatch (partial-stay/partial-room non-winning offer, `priceBasis = "ROOM_NIGHT_SCOPE_MISMATCH"`), and (d) non-comparable OTA references (`pricingCompareOTAs.comparable = false`). All are explicitly logged in D04; NEVER silently convert FX or substitute current `hotel_room_configs.pricePerNight` / `stockCount` / `hotel_branches.rating` as historical evidence.
- **Manual Bid Resubmission**:
  - Updates `respondAt`, `responseTime`, `expiredAt`, `bidRoomOptions`, `totalPrice`, and `pricingDetails` on the **same `hotel_bids.id`** (never creates a second bid row).
  - The prior option stays in `bid_room_options.jsonl` with `hotelBid = <same bid id>`, `optionVersion = 1`, `isSuperseded = true`, `supersededAt = <resubmit respondAt>` (`mock-only` historical evidence metadata). Active option carries `optionVersion = 2`, `isSuperseded = false`, `supersededAt = null`.
  - **Temporal window for pre-resubmit events (`B-01`)**: Normal/post-resubmit GA4 offer events satisfy `bid.respondAt <= event_ts < 2026-12-01T00:00:00Z`. Pre-resubmit historical GA4 events referencing a superseded v1 option (`isSuperseded == true`) satisfy `bid.createdAt <= event_ts < bid_room_options.supersededAt` (where `supersededAt == v2 bid.respondAt`) and are explicitly **VALID historical data**, NOT temporal or orphan errors.

---

## 6. STEP 03 — GA4 Raw Event Schema & `observation_windows` Mock Metadata

### 6.1 Canonical Join Keys, Session Keys & Locked `room_option_id` Target
Per PDF p.8, the canonical STEP 03 parameter keys are used across all events (with legacy aliases from `Workbook v4` / `[GNS] Database Schema.xlsx` documented for traceability):

| Canonical Key | GA4 Value Type | Legacy Alias | Grain & Join Target |
| :--- | :--- | :--- | :--- |
| `event_uid` | top-level `string` | `event_id` | Globally unique in clean main dataset. |
| `customer_request_id` | `string_value` | `request_id` | FK -> `customer_requests.id`. Required on all request & offer events. |
| `hotel_bid_id` | `string_value` | `offer_id` | FK -> `hotel_bids.id`. Null/omitted on request-level `offer_listing_view`. |
| `room_option_id` | `string_value` | `room_id` | **LOCKED FK -> `bid_room_options.id`** belonging to `hotel_bid_id` at `event_timestamp` (for normal/post-resubmit events: `bid.respondAt <= event_ts < cutoff`; for valid historical pre-resubmit v1 options with `isSuperseded == true`: `bid.createdAt <= event_ts < bid_room_options.supersededAt`; joins onward to `hotel_room_configs.id` via `bid_room_options.roomOptions[]`). `offer_room_option_switch` is emitted ONLY on multi-option bids (`len(active bid_room_options) >= 2` or resubmitted multi-option bids). |
| `hotel_branch_id` | `string_value` | `property_id` | Optional supporting ref to `hotel_branches.id` emitted consistently across all bid-level events (omitted on request-level `offer_listing_view`; conceptually server-derived, never trusted from client for tenant scope). |
| `user_pseudo_id` | top-level `string` | `user_pseudo_id` | Pseudonymous traveler ID (`usr_<nnnnnn>`); zero PII. |
| `ga_session_id` | `int_value` | `session_id` | Integer Unix epoch seconds of GA4 session start; multi-session revisits use distinct `ga_session_id`. |
| `view_session_id` | `string_value` | `view_session_id` | Created on `offer_browse_click` and carried on all `explore_stay_*` events of that modal open (`vs_<bid_suffix>_<n>`). |

### 6.2 All 13 Tracking Groups + 8 Supporting Events (Summary)
> Groups **1 (`Exposure`)** and **2 (`Position`)** share the single event `offer_card_impression`. The 13 groups are logical behavioral categories within ONE unified raw event stream — NOT 13 separate tables or tracking systems.

| Group ID | Group Name | Primary Event(s) | Core Grain |
| :-: | :--- | :--- | :--- |
| `G01` | Exposure | `offer_card_impression` | Bid-level (`event_uid`) |
| `G02` | Position | `offer_card_impression` (`card_position`, `total_offers_count`) | Bid-level (`event_uid`, shared with `G01`) |
| `G03` | Card Interaction | `offer_card_photo_slide` | Bid + room option (`event_uid`) |
| `G04` | Room Interest | `offer_room_option_switch` | Bid + room option (`event_uid`) |
| `G05` | Detail Interest | `offer_browse_click`, `explore_stay_modal_view` | Bid + `view_session_id` (`event_uid`) |
| `G06` | Content Interest | `explore_stay_description_engage` | Bid + `view_session_id` (`event_uid`) |
| `G07` | Gallery Interest | `explore_stay_gallery_open`, `explore_stay_media_click` | Bid + `view_session_id` (`event_uid`) |
| `G08` | Location Interest | `explore_stay_map_interact` | Bid + `view_session_id` (`event_uid`) |
| `G09` | Review Interest | `explore_stay_review_inspect` | Bid + `view_session_id` (`event_uid`) |
| `G10` | Price Interest | `explore_stay_ota_compare_click` | Bid + `view_session_id` (`event_uid`) |
| `G11` | Selection | `offer_card_select_click`, `explore_stay_select_click` | Bid + room option (`event_uid`) |
| `G12` | Rejection | `offer_reject_confirm` *(+ supporting `offer_reject_attempt`, `offer_rejection_feedback_submit`)* | Bid-level (`event_uid`) |
| `G13` | Engagement Time | `explore_stay_active_time_summary` *(incl. valid cumulative checkpoints)* | Bid + `view_session_id` (`event_uid`) |
| `SUP` | Supporting Events (8) | `offer_listing_view` (request-level), `offer_card_ota_expand`, `offer_reject_attempt`, `offer_rejection_feedback_submit`, `explore_stay_room_carousel_interact`, `explore_stay_gallery_tab_switch`, `explore_stay_scroll_summary`, `explore_stay_modal_close` | Request-level (`offer_listing_view`) or Bid / `view_session_id` |

*(Full parameter-by-parameter types, triggers, join keys, sample values, and `availability_status` live in [`GA4_tracking_dictionary.csv`](./GA4_tracking_dictionary.csv).)*

### 6.3 `observation_windows` Mock Metadata & Three-Way Missingness Semantics
> **MOCK METADATA ONLY (`availability_status = mock-only`)**: `observation_windows_requests.jsonl` and `observation_windows_bids.jsonl` are exercise fixtures per PDF p.8 — **NOT** new BE or GA4 production tables.

- **Request-level (`observation_windows_requests.jsonl`)**: `{"requestId": "<id>", "asOf": "<UTC ISO-8601 <= 2026-12-01T00:00:00Z>", "sourceComplete": true|false}`
  - **Locked `sourceComplete` Rule**: `sourceComplete = false` iff `customer_requests.requestStatus == "open"` OR any submitted `hotel_bid` of that request has `coverage in {"UNKNOWN", "PARTIAL"}`; `sourceComplete = true` otherwise (closed/ended requests where every bid is `FULL` or `NOT_APPLICABLE`, including `cancelledNoMatchedHotel` requests).
- **Bid-level (`observation_windows_bids.jsonl`)**: `{"requestId": "<id>", "bidId": "<id>", "asOf": "<UTC ISO-8601 <= 2026-12-01T00:00:00Z>", "coverage": "FULL"|"PARTIAL"|"UNKNOWN"|"NOT_APPLICABLE", "measuredEvents": ["ALL_13"] | ["offer_card_impression", ...] | []}`
  - **`PARTIAL` `view_session_id` Rule**: Under `coverage == "FULL"` (or whenever `explore_stay_modal_view` is in `measuredEvents`), every `explore_stay_*` event's `view_session_id` MUST match a preceding `explore_stay_modal_view`. Under `coverage == "PARTIAL"` where `explore_stay_modal_view` is NOT in `measuredEvents`, a measured `explore_stay_*` event (e.g. `explore_stay_select_click`) MAY legitimately carry a `view_session_id` whose opening `explore_stay_modal_view` was unmeasured.
- **Strict 3-Way Missingness Contract**:
  1. **`0` Observed**: Bid submitted, `coverage = "FULL"` (`measuredEvents = ["ALL_13"]`) OR event/group is in `measuredEvents`, and 0 events emitted -> valid observed zero.
  2. **`null / UNKNOWN`** (`~10–15%` of submitted offers): `coverage = "UNKNOWN"` (`measuredEvents = []`) OR `coverage = "PARTIAL"` with target event/group absent from `measuredEvents`. **One event present NEVER implies other groups were measured!**
  3. **`N/A`**: Unsubmitted opportunity (`respondAt == null`, `bidRoomOptions == []`) -> `coverage = "NOT_APPLICABLE"`, `measuredEvents = []`, strictly **0 GA4 offer events**.

### 6.4 Dual Representation Parity (JSONL + CSV — Locked Column & Bijection Contract)
D03 delivers **both** `ga4_raw_events.jsonl` (typed `event_params` struct: `string_value` / `int_value` / `float_value` / `double_value`) **and** `ga4_raw_events.csv` (locked 15-column schema + `parameters_json`). Both files are **exact 1:1 representations of the identical event set** (identical row count, identical `event_uid` set, identical timestamps & parameter values) — **NEVER sum or double-count them**:
- **Locked CSV Header (15 columns, exact order)**:
  `event_uid,event_date,event_timestamp,event_timestamp_utc,event_name,user_pseudo_id,ga_session_id,view_session_id,customer_request_id,hotel_bid_id,room_option_id,platform,device_category,device_os,parameters_json`
- **Lossless Bijection Rule**: `parameters_json` holds the **complete JSON object of ALL `event_params`** from JSONL (native JSON string/int/float values matching `string_value`/`int_value`/`double_value`/`float_value`). The 5 promoted flat join/session columns (`ga_session_id`, `view_session_id`, `customer_request_id`, `hotel_bid_id`, `room_option_id`) are exact 1:1 projections of the same keys in `parameters_json` (empty string `""` when absent in `event_params`).

---

## 7. End-to-End Entity & Event Join Diagram

```mermaid
erDiagram
    hotel_branches ||--o{ hotel_room_configs : "logical 1:3..6 (Strapi oneToOne caveat)"
    hotel_branches ||--o{ hotel_bids : "hotelBranch -> id"
    customer_requests ||--o{ hotel_bids : "customerRequest -> id (0..4 same destination)"
    hotel_bids ||--o{ bid_room_options : "hotelBid -> id (active + superseded v1)"
    bid_room_options }o--o{ hotel_room_configs : "roomOptions[] M:N (same hotelBranch)"
    hotel_bids ||--o| accommodation_bookings : "hotelBidId (string) -> id"
    customer_requests ||--o| accommodation_bookings : "customerRequestId (string) -> id"
    customer_requests ||--o{ ga4_raw_events : "customer_request_id -> id"
    hotel_bids ||--o{ ga4_raw_events : "hotel_bid_id -> id (null on listing)"
    bid_room_options ||--o{ ga4_raw_events : "room_option_id -> id (time-valid)"
    customer_requests ||--|| observation_windows_requests : "requestId (mock metadata)"
    hotel_bids ||--|| observation_windows_bids : "bidId (mock metadata)"
```

---

## 8. Verified Catalogs vs. Mock-Only Catalog Mapping

| Catalog | Status | Codes | Notes |
| :--- | :--- | :--- | :--- |
| **Countries** | `source-verified` | `VN` (`VND`, `Asia/Ho_Chi_Minh`), `KR` (`KRW`, `Asia/Seoul`) | Staging `/api/locations/countries`. |
| **Destinations** | `source-verified` | VN: `VN-DN` (Da Nang, 4 hotels), `VN-HCM` (Ho Chi Minh City, 3), `VN-HN` (Ha Noi, 3); KR: `KR-11` (Seoul, 4), `KR-26` (Busan, 3), `KR-49` (Jeju, 3) | Staging `/api/locations/children` + `OP-834` (`stayingCity = stayingProvince` for VN/KR metro cities; empty district/ward). |
| **`accommodation-config`** | `source-verified` | `acfg_1` -> Strapi `id = 1`, `code = "hotel"`, `hardRulesFilter = ["accommodation.room"]` | Relation target, NOT a new enum. |
| **`roomTypes`** | `source-verified` | `standard`, `deluxe`, `executive`, `suite`, `superior`, `anyRoom` | `anyRoom` request-side wildcard only. |
| **`bedTypes`** | `source-verified` | `single`, `doubleSingle`, `double`, `queen`, `anyBed` | `anyBed` request-side wildcard only. |
| **`serviceTypes`** | `source-verified` | `breakfast`, `swimmingPool`, `wifi`, `parkingLot`, `petAllow`, `lateCheckout`, `amenities`, `OTT`, `laundry`, `wheelChair`, `elevator` | 11 verified service keys; clean requests pick 0–2 per `Workbook v4 EC-14`. |
| **OTA Codes** | `source-verified` | `agoda`, `booking`, `trip`, `expedia` | Staging `pricingCompareOTAs` + `[GNS] Database Schema.xlsx`. |
| **`viewTypes` / `viewType`** | `mock-only` | `cityView`, `oceanView`, `riverView`, `mountainView`, `gardenView`, `anyView` | Field verified; concrete keys absent from Staging `system-configs` -> explicitly mapped mock-only. |
| **`reason_code` (rejection feedback)** | `mock-only` | `PRICE_HIGH`, `LOCATION`, `ROOM_MISMATCH`, `AMENITY_MISSING`, `FOUND_BETTER`, `PLANS_CHANGED` | Structured synthetic codes only (ZERO free-text PII). |

---

## 9. Separation of Clean Main Data vs. Intentional Data Quality Test Cases

Per PDF pp. 9–10, clean main data MUST remain valid while covering all 10 intentional quality categories without silent corruption or pre-cleaning:
- **Class A — Valid Historical / Cumulative / Business-Evidence Edge Cases (IN MAIN DATASET, explicitly registered with exact IDs & reasons in D04)**:
  1. `historical_room_option` (**VALID historical data — NOT an error**): superseded v1 `bid_room_options.id` referenced by pre-resubmit GA4 events (`event_ts < supersededAt`).
  2. `cumulative_checkpoint` (**VALID cumulative data — NOT an error**): multiple monotonically increasing `explore_stay_active_time_summary` checkpoints in the same `view_session_id`.
  3. `non_comparable_price_or_currency`: non-winning offers covering all 3 PDF p.5 axes — currency mismatch (`USD` in `VND`/`KRW` request), tax-basis mismatch (`TAX_EXCLUDED`), room/night scope mismatch (`ROOM_NIGHT_SCOPE_MISMATCH`), plus non-comparable OTA references (`comparable = false`).
  4. `missing_or_conflicting_award_evidence`: strictly independent of the ~1% open requests (`requestStatus="completed"` accepted bid missing booking row; booking with `fulfillmentSnapshot = null`; and conflicting award evidence such as `requestStatus="cancelled"` with booking or `requestStatus="expired"` with `bidStatus="accepted"`).
  5. `ambiguous_submission_trap`: unsubmitted opportunities carrying `responseTime = 0` or stale `totalPrice` without `respondAt`/`bidRoomOptions`.
- **Class B — Intentional Fault Injection Test Cases (ISOLATED per-entity files under `quality_test_cases/`: `qt_customer_requests.jsonl`, `qt_hotel_bids.jsonl`, `qt_accommodation_bookings.jsonl`, `ga4_quality_test_events.jsonl`, `ga4_quality_test_events.csv`, `observation_windows_quality_test.jsonl`, reserved `*_qt_*` IDs, registered in D04)**:
  6. `duplicate_event` & `duplicate_bid`
  7. `missing_required_field` (BE + GA4)
  8. `orphan_bid` (BE + GA4)
  9. `request_mismatch` (GA4 `customer_request_id` vs bid parent + booking `customerRequestId` vs bid parent)
  10. `post_cutoff_event` (BE/GA4 records `>= 2026-12-01T00:00:00Z` + `observation_windows` record `asOf > 2026-12-01T00:00:00Z`)
