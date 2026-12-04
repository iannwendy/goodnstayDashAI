# goodNstay STEP 02–03 MVP Synthetic Input Data — Baseline Spec & Contract (`DEC-AIDA-004`)

> **Scope & Authority**: This document consolidates every accessible authoritative specification for the **goodNstay STEP 02–03 MVP Synthetic Input Data** project (**20 Hotels, 15 Months, Deliverables D01–D04 ONLY**). **STEP 04–10** (preprocessing, KPI computation, win/loss classification, AI insights, DB migrations, live tracking, Finance/RBAC/UI changes) are **explicitly OUT OF SCOPE**.
>
> **Core Honesty Rule (`DEC-AIDA-004` C01–C10)**: Never invent production fields, production enums, or unverified catalog codes. Every field, enum, and parameter below carries an explicit `source_status` separating **`source-verified`** items from **`unverified / mock-only`** items.

---

## 1. Sources Inventory (Accessible vs. Inaccessible / Missing)

Machine-readable inventory: [`sources_inventory.json`](./sources_inventory.json)

### 1.1 Accessible & Verified Sources

| Source ID | Source Name | Identifier / Location / Revision | Authority & What Was Extracted |
| :--- | :--- | :--- | :--- |
| `SRC-PDF-001` | `[VI] STEP 02–03 — Yêu cầu dữ liệu đầu vào MVP (20 Hotel, 15 tháng)` (`DEC-AIDA-004`, 12 pages) | `/Users/iannwendy/Downloads/O-[VI] STEP 02–03 — Yêu cầu dữ liệu đầu vào MVP (20 Hotel, 15 tháng)-041226-055016.pdf` | **Primary task spec**: 20 hotels (10 VN / 10 KR), 15-month UTC window `[2025-09-01T00:00:00Z, 2026-12-01T00:00:00Z)`, cutoff `2026-12-01T00:00:00Z`, 34,800 bid target table, 6 BE entities, 13 GA4 groups, `observation_windows` fields, Section 4 counter-examples & intentional quality cases, D01–D04 criteria, C01–C10 constraints, embedded links to Confluence `198967340`, Workbook v4, and `ota-admin-strapi@42738a0e`. |
| `SRC-IMG-001` | Input Data Architecture Diagram (`2. Bộ Input Data cần chuẩn bị`) | `/Users/iannwendy/.gemini/antigravity/brain/652198f8-9767-4ad3-bce3-4b22079faad6/.user_uploaded/media_1796364202268_ffdce2ed.jpg` | Confirms STEP 02 (6 BE groups) + STEP 03 (13 GA4 tracking groups) linked by `Customer Request ID + Hotel Bid ID` -> Ready for STEP 04. |
| `SRC-DRIVE-WB4` | `GoodNStay_Partner_Dashboard_MVP_Analytics_Schema_v4.xlsx` (**Workbook v4**) | Google Drive ID `1JGZfZdZbo1OTmqtkxutl0d5um9KiArtB` (`gid=673080683`), all 10 sheets parsed | **Authoritative baseline workbook**: `README`, `Event_Tracking` (59 events incl. `explore_stay_active_time_summary`, `offer_outcome_finalized`, `offer_rejection_feedback_submit`), `KPI_Catalog` (KPI-01..17), `Table_Inventory` (14 entities), `Access_Scope`, `Accommodation_Rules` (122 rows), `Dashboard_Questions`, `AI_Analysis`, `Edge_Cases_MVP` (EC-01..18), `Dev_Notes` (12 rules). |
| `SRC-STAG-API` | goodNstay Staging Read-Only APIs (`services.stag.goodnstay.com`, `partners.stag.goodnstay.com`) | Read-only `GET`: `/api/system-configs`, `/api/locations/{countries,children}`, `/api/traveler/request-bids`, `/api/customer-requests` | **Runtime Staging verification**: Verified VN/KR L1–L2 location codes (`VN-DN`, `VN-HCM`, `VN-HN`, `KR-11`, `KR-26`, `KR-49`), Hotel `accommodationConfigs` (`id=1`, `roomTypes`, `bedTypes`, `serviceTypes`, `amenityTypes`, `systemParameter`), live Strapi JSON structures (`guestComposition`, `pricingDetails`, `pricingCompareOTAs`, `bidRoomOptions`, `unmatchedItems`), live `requestStatus` & `bidStatus` values. |
| `SRC-LOCAL-XLSX` | `[GNS] Database Schema.xlsx` | Local workspace + Drive ID `1y8z02l_JBR5_qP41CV6Ex4HARZkA_SDpP64iRDma8QI` | Granular parameter-level definitions for `offer_listing` (10 events) and `explore_stays` (12 events). |
| `SRC-LOCAL-ACCOPS` | Partner Ops Staging QA Audit (`bug_report_acc_ops_27-11-2026`) | `bug_report_acc_ops_27-11-2026/BUG_REPORT_ACC_OPS_STAG_27-11-2026.md` | Verifies all 6 raw `bidStatus` values (`pending`, `waiting`, `accepted`, `rejected`, `expired`, `cancelledByHotel`) and `hotel-room-config` fields (`stockCount`, `isAutoBidEnabled`, `pricePerNight`, `maxGuestPerRoom`, `roomType`, `bedType`, `viewType`, `comparePriceAgoda`, `comparePriceBooking`). |
| `SRC-LOCAL-BIZ` | `goodNstay_Bao_Cao_Chi_Tiet_Nghiep_Vu_Va_He_Thong.md` | `docs/business-and-system/goodNstay_Bao_Cao_Chi_Tiet_Nghiep_Vu_Va_He_Thong.md` | Reverse-auction lifecycle state machine, Hard vs Soft rules, pricing formula (`basePrice` -> fee -> VAT), 1h TTL, Auto-Bid guardrails. |
| `SRC-LOCAL-GA4BQ` | Local GA4 + BigQuery Architecture Docs & SQL Templates | `docs/ga4-bigquery/goodNstay_GA4_BigQuery_Research_Va_Trien_Khai_Dashboard.md`, `docs/analytics-and-schema/goodNstay_Dashboard_Event_Metadata_Mapping.md`, `ga4-bigquery-company-connect/sql/build_analytics_marts.template.sql` | Standard GA4 BigQuery Export raw JSONL `event_params` typed struct (`string_value` / `int_value` / `float_value` / `double_value`), `event_date`, `event_timestamp` (micros). |

### 1.2 Inaccessible or Missing Sources (Explicitly Logged)

| Source ID | Resource | Attempted Access & Exact Error | Handling Policy Under `DEC-AIDA-004` |
| :--- | :--- | :--- | :--- |
| `MISSING-CONF-198967340` | Confluence Page `198967340` (`Tài liệu Hotel Partner Analytics — Tiếng Việt`, STEP 01–03, STEP 03.1–3.3) | (1) `.env.jira` REST API -> `403 FORBIDDEN` (caller cannot access Confluence); (2) Atlassian MCP (`mcp.atlassian.com/v2/mcp`) -> `401` / `Cloud id f990f95c-... isn't explicitly granted by the user`; (3) User-authorized read-only `agent-chrome` -> Atlassian account check confirmed the intern account has no Confluence access permission. | Use verified rules from `DEC-AIDA-004` PDF + `Workbook v4` + Staging API; mark every detail whose verbatim wording lives only on Confluence STEP 01 / STEP 03.1–3.3 as `unverified / mock-only`. |
| `MISSING-DECAIDA003-PACK` | `GoodNStay_Hotel_Analytics_DEC-AIDA-003_Input_Pack.zip` (`BE_data_dictionary.csv`, `GA4_tracking_dictionary.csv`, `join_map`, `REAL_EXPORT_REQUIREMENTS`, `observation_windows` example, Fixtures A & B) | PDF p.11 notes the ZIP was never attached to Confluence due to an upload-environment host resolution error (mentor-only pack). Full Google Drive, Jira, and local disk searches returned 0 matches. | Reuse all fields/conventions specified in PDF Sections 2, 3, 5, 6 + `Workbook v4`; explicitly flag mock-convention labels (e.g., opaque ID prefixes, `observation_windows.coverage` enum values). |
| `MISSING-GH-STRAPI` | `https://github.com/Tali-Optibide/ota-admin-strapi` @ revision `42738a0e8f503cd870c2a1e9376fe9b59b7de044` | Both `gh` CLI and GitHub MCP returned `HTTP 404 Not Found` (private org repo). | Mitigated via live Staging API responses, Partner Ops QA evidence, and PDF pp. 4–5 field lists; unverified Strapi columns/types explicitly tagged `unverified / mock-only`. |

---

## 2. Global Scope, Scale Matrix, Time Contract & STEP 01 Evidence Rules

### 2.1 Mandatory Scale, Geography & 15-Month Target Matrix

- **Scope**: **Accommodation — Hotel only**. `Current Hotel` = logged-in property anchored by `hotelBranch.id`; other hotels are internal request-level comparison peers only (never exposed individually).
- **20 Synthetic Hotels (Mandatory — ZERO real hotels, ZERO PII)**:
  - **Vietnam (`VN`, `VND`, `Asia/Ho_Chi_Minh`) — 10 Hotels**: **Da Nang (`VN-DN`) = 4**, **Ho Chi Minh City (`VN-HCM`) = 3**, **Ha Noi (`VN-HN`) = 3**.
  - **South Korea (`KR`, `KRW`, `Asia/Seoul`) — 10 Hotels**: **Seoul (`KR-11`) = 4**, **Busan (`KR-26`) = 3**, **Jeju (`KR-49`) = 3**.
  - Every one of the 20 hotels MUST have bid activity in **all 15 months** (`2025-09` through `2026-11`), with **non-uniform distribution** across hotels and calendar days, distinct trajectories (growing / declining / stable), 2–5 star diversity, varied price distributions (remember: *budget/standard/premium* is distribution metadata ONLY, NEVER a catalog enum!), rated & unrated hotels, varied service sets, and Auto-Bid ON/OFF mix.
- **Time Window & Cutoff (Strict UTC)**:
  - **Window**: `[2025-09-01T00:00:00Z, 2026-12-01T00:00:00Z)` (15 full UTC calendar months, allowing YoY same-month comparison for months `09–11` across 2025 vs. 2026; do NOT extend beyond 15 months).
  - **Monthly Anchor**: Counted by **`hotel_bids.createdAt` (UTC month)**.
  - **Global Cutoff**: **`2026-12-01T00:00:00Z`**. Strict inequality contract: all clean BE/GA4 event and outcome timestamps (`customer_requests.createdAt`, `hotel_bids.createdAt`, `hotel_bids.respondAt`, `hotel_bids.cancelledAt`, `accommodation_bookings.createdAt`, `GA4.event_timestamp`) MUST be strictly **`< 2026-12-01T00:00:00Z`** (post-cutoff quality test cases are `>= 2026-12-01T00:00:00Z`). By contrast, `observation_windows.asOf` is **`<= 2026-12-01T00:00:00Z`** (exact cutoff valid for open requests near cutoff; post-cutoff `observation_windows` fault is strictly `> 2026-12-01T00:00:00Z`). (`checkInDate` / `checkOutDate` are stay dates and MAY fall in a later month or past cutoff; open requests MUST be realistic near cutoff).
  - Keep **UTC timestamps** AND hotel local timezone (`Asia/Ho_Chi_Minh` / `Asia/Seoul`). **NEVER** treat `updatedAt` as status transition history.

| UTC Month (`hotel_bids.createdAt`) | Vietnam (`VN`) Target | South Korea (`KR`) Target | Total Bid Records | Mock Seasonality Scenario |
| :--- | ---: | ---: | ---: | :--- |
| `2025-09` | 900 | 1,000 | 1,900 | Bình thường |
| `2025-10` | 800 | 1,600 | 2,400 | Korea Holiday |
| `2025-11` | 800 | 800 | 1,600 | Thấp điểm |
| `2025-12` | 1,400 | 1,400 | 2,800 | Holiday cuối năm |
| `2026-01` | 1,000 | 1,000 | 2,000 | Đầu năm / mùa đông |
| `2026-02` | 1,600 | 1,600 | 3,200 | Lunar New Year |
| `2026-03` | 800 | 800 | 1,600 | Bình thường |
| `2026-04` | 1,200 | 1,100 | 2,300 | Holiday / mùa xuân |
| `2026-05` | 1,200 | 1,200 | 2,400 | Cao điểm |
| `2026-06` | 1,400 | 1,000 | 2,400 | Mùa hè |
| `2026-07` | 1,600 | 1,200 | 2,800 | Cao điểm hè |
| `2026-08` | 1,600 | 1,400 | 3,000 | Cao điểm hè |
| `2026-09` | 1,100 | 1,600 | 2,700 | Korea Holiday |
| `2026-10` | 900 | 1,200 | 2,100 | Mùa thu |
| `2026-11` | 800 | 800 | 1,600 | Thấp điểm |
| **Total** | **17,100** | **17,700** | **34,800** | *(Mock target; document any justified deviation in D04)* |

- **Entity Volume Targets**:
  - `hotel_branches`: **20** (mandatory)
  - `hotel_room_configs`: **60–120** logical configs (3–6 per hotel)
  - `customer_requests`: **~12,000** estimate (varies naturally with eligible hotels per request — **NEVER force 3 bids/request**, **NEVER create cross-country or cross-destination bids**, **NEVER force all 3–4 hotels in a destination pool to match**, **NEVER re-implement the Matching Engine**, and **NEVER create a bid or count a loss for an ineligible/no-match hotel**)
  - `hotel_bids`: **34,800** target (includes both submitted offers ~75–85% and unsubmitted opportunities ~15–25%)
  - `bid_room_options`: per submitted offer (1+ lines per offer, plus prior superseded options for the few manual resubmission cases)
  - `accommodation_bookings`: per valid award (~65% of eligible requests)
  - `GA4 Raw Events`: **~100,000–250,000** estimate across all 13 tracking groups

### 2.2 Authoritative STEP 01 Raw-Status -> Evidence Guardrails (DO NOT Bake STEP 01 Outputs into Raw BE!)

> **CRITICAL RULE (`DEC-AIDA-004` C01–C10, PDF p.6)**: **NEVER** create or store derived outcome enums (`WIN`, `LOSS_TO_OTHER`, `NO_WINNER`, `PENDING`, `UNKNOWN`), price buckets, or loss reasons inside raw BE tables. Preserve ONLY raw `requestStatus`, `bidStatus`, `bookingStatus`, timestamps, options, and booking links so STEP 01 logic can derive outcomes downstream.

#### A. Raw Status Enums
1. **`hotel_bids.bidStatus`** (`source-verified`, all 6 values confirmed on Staging Traveler + Partner Ops + PDF p.4):
   - `pending`, `waiting`, `accepted`, `rejected`, `expired`, `cancelledByHotel`
2. **`customer_requests.requestStatus`** (`partially source-verified`):
   - Staging-verified (4): `open`, `completed`, `cancelled`, `cancelledNoMatchedHotel`
   - State-machine candidate (`unverified-against-Confluence-STEP01 / Strapi`): `expired` (and `closed` query filter) — if `expired` is used for time-expired no-winner requests, flag its provenance clearly in D01.
3. **`accommodation_bookings.bookingStatus`** (`source-verified`, PDF p.5):
   - `CONFIRMED`, `CANCELLED`, `REFUNDED` (with `productType = "accommodation"`).
   - **Post-cancel/refund guardrail (PDF p.5)**: Include `CONFIRMED`, `CANCELLED`, and `REFUNDED` bookings plus a few cases with missing historical award evidence, but **DO NOT invent custom outcome remapping rules** after cancellation/refund.

#### B. Valid Submission Evidence Rule (PDF p.6)
- **`responseTime = 0`**, **raw `bidStatus = "rejected"`**, and **`totalPrice` alone** are **NOT sufficient** to prove fast response, traveler rejection, or a submitted offer!
- **Valid Submitted Offer** (~75–85% of opportunities) MUST carry coherent multi-field submission evidence:
  - `respondAt` populated (`createdAt <= respondAt < 2026-12-01T00:00:00Z`) and consistent `responseTime` (seconds)
  - At least 1 active `bid_room_options` row linked via `bidRoomOptions[]`, reconciling `totalRooms` and `totalPrice` / `pricingDetails` / `currency`
  - `bidStatus` in `{waiting, accepted, rejected, expired, cancelledByHotel}`
- **Valid Unsubmitted Opportunity** (~15–25% of opportunities):
  - `respondAt = null`, `bidRoomOptions = []`, `totalPrice = null` (except explicit intentional quality test cases testing `totalPrice` without submission or `responseTime = 0` traps!), `bidStatus` in `{pending, rejected, expired, cancelledByHotel}` (e.g., hotel never responded before request was awarded to another hotel, cancelled, or expired).
  - **GA4 invariant**: Unsubmitted opportunities MUST have **0 GA4 offer events** and `observation_windows.coverage = "NOT_APPLICABLE"` (`measuredEvents = []`).
- **Manual Bid Resubmission (PDF pp. 4–6)**:
  - Include a few clean cases where a Manual Bid (`isAutoBid = false`) is resubmitted: updates `respondAt` and replaces the active `bid_room_options` on the **SAME single `hotel_bids.id`** (NEVER creates a second `hotel_bids` record). The superseded option row is preserved with mock historical evidence (`optionVersion: 1`, `isSuperseded: true`, `supersededAt = updated bid.respondAt`) so any earlier GA4 event referencing that v1 `room_option_id` with `bid.createdAt <= event_ts < supersededAt` is recognized as **valid historical data**, NOT a temporal error!

#### C. Valid Request-Level Outcome Scenario Combinations (Reference Targets)
- **Scenario 1 — Confirmed Winner (~65% of requests)**:
  - `customer_requests.requestStatus = "completed"`, `isNoMatchedHotel = false`.
  - Exactly **1 winning bid**: `bidStatus = "accepted"`, valid submission evidence, AND linked `accommodation_bookings` record (`hotelBidId = winning_bid.id`, `customerRequestId = request.id`, `productType = "accommodation"`, `bookingStatus` in `CONFIRMED`/`CANCELLED`/`REFUNDED`, `bid.respondAt <= booking.createdAt <= bid.expiredAt` and `booking.createdAt < 2026-12-01T00:00:00Z`). Winner can be Current Hotel or another eligible peer in the same destination.
  - Peer bids on the same request: mix of submitted non-winning offers (`bidStatus` = `rejected` or `expired`) and unsubmitted opportunities (`bidStatus` = `rejected`, `respondAt = null`, `bidRoomOptions = []`).
- **Scenario 2 — Ended No Winner (~34% of requests)**:
  - Subtype 2a (with eligible bids): `requestStatus` in `{cancelled, expired}`, **0 `accommodation_bookings`**, covering: multiple submitted offers, single submitted offer, and zero submitted offers (all bids `rejected` / `expired` / `cancelledByHotel`), both with and without GA4 interaction.
  - Subtype 2b (No-Match): `requestStatus = "cancelledNoMatchedHotel"`, `isNoMatchedHotel = true`, **0 `hotel_bids`**, **0 `accommodation_bookings`**. Ineligible hotels get NO bid record and MUST NOT be counted as a hotel loss.
- **Scenario 3 — Still Open / Unfinished (~1% of requests)**:
  - `requestStatus = "open"`, `createdAt` close to cutoff `2026-12-01T00:00:00Z` with realistic active window (`expiredAt > cutoff` or active TTL), **0 `accommodation_bookings`**, bids in `pending` / `waiting`. May include GA4 `offer_card_select_click` / `explore_stay_select_click` without confirmed award/booking yet.
- **Independent Dimension — Missing / Conflicting Evidence (NOT a business state; independent of ~1% pending)**:
  - NEVER use the ~1% `pending` share to represent `UNKNOWN`!
  - Missing/conflicting submission, award, or history evidence (e.g., `bidStatus = "accepted"` with missing `accommodation_bookings`, `totalPrice` present without `respondAt`/`bidRoomOptions`, `responseTime = 0` anomaly) is generated as an **independent, explicitly registered set of quality cases** documented in D04.

---

## 3. STEP 02 — Complete BE Entity Dictionary (6 Entities)

Machine-readable extract: [`be_schema_extracted.json`](./be_schema_extracted.json)

### 3.1 Entity Join Map & Cardinality Caveats

| Parent Entity | Child / Target Entity | Join Key(s) | Logical Cardinality | Source / Schema Notes |
| :--- | :--- | :--- | :--- | :--- |
| `hotel_branches` | `hotel_room_configs` | `hotel_room_configs.hotelBranch` -> `hotel_branches.id` | Logical `1:N` (3–6/hotel) | **CRITICAL SOURCE CAVEAT (PDF p.5)**: `ota-admin-strapi@42738a0e` declares `hotel-room-config.hotelBranch` as **`oneToOne`**. 3–6 configs/hotel is a logical export structure for the MVP exercise ONLY — do NOT claim physical 1:N cardinality or propose DB migrations. |
| `customer_requests` | `accommodation-config` | `customer_requests.accommodationType` | `N:1` relation (`id=1`, `"hotel"`) | Relation to `accommodation-config`, **NOT** a new standalone enum. |
| `customer_requests` | `hotel_bids` | `hotel_bids.customerRequest` -> `customer_requests.id` | `1:0..N` (0 for no-match; 1..4 within same destination pool) | Never force 3 bids/request; never cross country/destination. |
| `hotel_branches` | `hotel_bids` | `hotel_bids.hotelBranch` -> `hotel_branches.id` | `1:N` | Unique `(customerRequest, hotelBranch)` per request (manual resubmit updates same bid). |
| `hotel_bids` | `bid_room_options` | `bid_room_options.hotelBid` -> `hotel_bids.id` (and parent `bidRoomOptions[]`) | `1:0..N` | Active options reconcile parent `totalRooms` and `totalPrice`; superseded options kept only for manual resubmit historical evidence. |
| `bid_room_options` | `hotel_room_configs` | `bid_room_options.roomOptions[]` -> `hotel_room_configs.id` | `M:N` (array of opaque IDs) | Preserve list of IDs; do not invent physical join table. All referenced room configs MUST belong to parent bid's `hotelBranch`. |
| `hotel_bids` / `customer_requests` | `accommodation_bookings` | `accommodation_bookings.hotelBidId` -> `hotel_bids.id`; `accommodation_bookings.customerRequestId` -> `customer_requests.id` | `1:0..1` | Both FK fields are **opaque `string`** in Strapi schema; keep identical opaque string namespace across all exports. |

### 3.2 Six Entities Field Summary (`source-verified` vs. `unverified / mock-only`)

1. **`hotel_branches`** (20 rows):
   - **Verified fields**: `id`, `hotelName` (synthetic), `countryCode` (`VN`|`KR`), `provinceCode` (`VN-DN`|`VN-HCM`|`VN-HN`|`KR-11`|`KR-26`|`KR-49`), `cityCode`, `timezone` (`Asia/Ho_Chi_Minh`|`Asia/Seoul`), `currency` (`VND`|`KRW`), `accommodationType` (`"hotel"`), `starRating` (`2..5`, partially-verified alias of Staging `hotelRatingStar`), `roomTypes[]`, `bedTypes[]`, `serviceTypes[]`, `enableAutoBid` (`boolean`), `rating` (`number|null`), `reviewCount` (`int`), `createdAt` (UTC ISO-8601).
   - **Mock-only / Unverified fields**: `destinationLabel` (`mock-only`), `viewTypes[]` (field PDF-verified; catalog values `mock-only`), `eloScore` (`number|null` — `mock-only` if populated; Partner Ops UI shows ELO card while Strapi column name is unverified), `mediaCount` (`int|null` — `mock-only` summary count only).
2. **`hotel_room_configs`** (~60–120 logical rows):
   - **Verified fields**: `id`, `hotelBranch`, `roomName`, `roomType`, `bedType`, `maxGuestPerRoom`, `pricePerNight` (current catalog rate, NOT historical offer evidence), `minNights` (PDF-verified), `stockCount`, `isVisible` (PDF-verified), `isAutoBidEnabled`, `comparePriceAgoda`, `comparePriceBooking`, `pricingCompareOTAs` (partially-verified; optional `basis`/`comparable`/`currency` comparability tags are `mock-only`).
   - **Mock-only / Unverified fields**: `viewType` (field verified; catalog values `mock-only`), `currency` (explicit `mock-only` export tag avoiding Staging `OP-2136` ambiguity), `mediaCount` (`mock-only` summary).
3. **`customer_requests`** (~12,000 rows):
   - **Verified fields**: `id`, `code` (`CRQ-...`), `createdAt` (UTC ISO-8601 `< 2026-12-01T00:00:00Z`; Staging traveler DTO aliases `createAt`), `requestStatus`, `checkInDate`, `checkOutDate`, `roomCount` (1, 2, 3, 4+), `guestCount`, `guestComposition` (`{adults, children, infants, pets}` — expresses solo/couple/family/group without inventing a segment enum!), `roomTypes[]`, `bedTypes[]`, `viewTypes[]` (catalog items `mock-only`), `serviceTypes[]`, `filterOptions` (`object`), `others` (`array<string>`), `accommodationType` (relation ref to `accommodation-config` `id=1`/`"hotel"`), `locationCodes` (permitted projection), `locationSnapshot` (permitted non-PII projection), `currency` (`VND`|`KRW`), `expiredAt`, `isNoMatchedHotel`.
   - **Unverified-nullable fields**: `segmentType` (named in PDF p.4, absent from Staging traveler DTO; keep strictly `null` / `unverified-nullable` — NEVER populate with `solo/couple/family/group`!).
   - **Required Request Diversity (PDF p.4)**: 1, 2, 3, 4+ rooms; solo/couple/family/group via valid `guestComposition`; 1, 2–3, 4–7, 8+ nights; lead time same-day (`0`), 1–3, 4–7, 8–30, >30 days; weekday/weekend/holiday stays; Hotel preferences only.
4. **`hotel_bids`** (34,800 target rows):
   - **Verified fields**: `id`, `customerRequest`, `hotelBranch`, `bidStatus` (all 6 raw values), `createdAt` (monthly UTC anchor `< 2026-12-01T00:00:00Z`), `respondAt` (`< 2026-12-01T00:00:00Z` in clean data), `responseTime` (seconds — unit explicitly noted as unverified against Strapi), `expiredAt` (`respondAt + 1h` typical TTL), `cancelledAt` (`< 2026-12-01T00:00:00Z` in clean data), `isAutoBid` (Auto-Bid clean guardrails: `branch.enableAutoBid=true`, `room.isAutoBidEnabled=true`, `guestCount<=8`, `roomCount<=4`), `isDeleted`, `totalPrice`, `currency`, `totalRooms`, `matchScore` (`0..100`), `unmatchedItems` (`object`), `bidRoomOptions[]`, `pricingDetails` (`partially-verified`: `{vat, currency, vatPrice, subTotalPrice, totalPrice}` Staging-verified; `{basePrice, feePercent, feePrice}` Prod-verified; `priceBasis` is `mock-only`), `pricingCompareOTAs` (`{agoda, booking, trip, expedia}` — present / partial / null / non-comparable).
   - **Mock-only metadata**: `resubmissionCount` (optional mock helper for the few manual resubmission cases).
5. **`bid_room_options`** (per submitted offer + historical resubmitted options):
   - **Verified fields**: `id`, `hotelBid`, `roomOptions[]` (M:N list of `hotel_room_configs.id` belonging to parent bid's hotel), `quantity`, `nights`, `unitPrice`, `totalPrice`, `nightlyBreakdown` (field PDF-verified; item keys `[{date, unitPrice, quantity, lineTotal}]` mock-convention).
   - **Mock-only metadata**: `optionVersion`, `isSuperseded`, `supersededAt` (permits preserving prior v1 options on manual resubmission as valid historical evidence — with pre-resubmit GA4 events satisfying `bid.createdAt <= event_ts < supersededAt` — without counting as a second bid).
6. **`accommodation_bookings`** (per valid award):
   - **Verified fields**: `id`, `hotelBidId` (string), `customerRequestId` (string), `productType` (`"accommodation"`), `bookingStatus` (`CONFIRMED` | `CANCELLED` | `REFUNDED`), `createdAt` (UTC ISO-8601 `< 2026-12-01T00:00:00Z` in clean data), `checkInDate`, `checkOutDate`, `nights`, `totalPrice`, `currency`, `fulfillmentSnapshot` (field PDF-verified as permitted analytical projection only; exact non-PII sub-keys mock-convention, zero PII / zero card data).

### 3.3 Currency & Pricing Comparability Rules (PDF p.5 & Staging Verification)
- **Clean comparable offers** within the same request MUST share identical `currency` (`VND` for VN requests, `KRW` for KR requests), same rooms/nights (`sum(active bid_room_options.quantity) == customer_requests.roomCount`, `nights == checkOutDate - checkInDate`), and identical fee/tax basis declared in `pricingDetails` (e.g., `subTotalPrice = basePrice * (1 + feePercent/100)`, `totalPrice = subTotalPrice * (1 + vat/100)` with `vat = 10` and consistent `feePercent = 15` [Production] or `10` [Staging] — pick ONE single basis globally for clean comparable offers and state it in D01!).
- **Non-comparable price/currency cases** (e.g., `USD` offer mixed into `KRW` request, or `tax_excluded` vs `tax_included` basis mismatch, or OTA comparison in mismatched currency/per-night vs per-stay) MUST be isolated / explicitly listed in the Intentional Data Quality Test Case Registry (D04) — NEVER silently convert FX or use current room price/stock/rating as historical evidence.

---

## 4. STEP 03 — Complete GA4 Raw Event Contract (13 Tracking Groups + `observation_windows`)

Machine-readable extract: [`ga4_schema_extracted.json`](./ga4_schema_extracted.json)

### 4.1 Scope & Non-Negotiable Rules
- **NO `payment_*` or post-booking events** (PDF p.8).
- **NO fake events sent to real GA4, Staging, or Production** (PDF p.9).
- **13 Tracking Groups != 13 tables/systems**: Groups 1 (`Exposure`) and 2 (`Position`) share the single event `offer_card_impression`. Generate ONE unified event-level stream with realistic, diverse traveler journeys (card -> select; detail/gallery/review; OTA compare -> close; room option switch; reject attempt vs confirm + feedback; impression only; multi-session revisit; direct select without impression; tracking unknown).
- **Canonical Join & Session Keys (PDF p.8)** + Legacy Alias Table:

| Canonical STEP 03 Key (`DEC-AIDA-004` PDF p.8) | GA4 Value Type | Legacy Alias (`Workbook v4` / `[GNS] Database Schema.xlsx`) | Grain & Join Rule |
| :--- | :--- | :--- | :--- |
| `event_uid` | `string_value` (top-level) | `event_id` | Globally unique in clean main dataset; duplicates ONLY in registered quality cases. |
| `customer_request_id` | `string_value` | `request_id` | Joins to `customer_requests.id`. Required on all request & offer events. |
| `hotel_bid_id` | `string_value` | `offer_id` | Joins to `hotel_bids.id`. Null/omitted on request-level `offer_listing_view`. |
| `room_option_id` | `string_value` | `room_id` | Joins to `bid_room_options.id` (or `hotel_room_configs.id` — lock 1 consistent FK target in D01!) valid for `hotel_bid_id` at event time. |
| `hotel_branch_id` | `string_value` (optional) | `property_id` | Optional supporting ref; server-derived conceptually (never trusted from client). |
| `user_pseudo_id` | `string_value` | `user_pseudo_id` | Pseudonymous traveler device/client ID; zero PII. |
| `ga_session_id` | `int_value` | `session_id` | Integer session identifier; multi-session revisits use distinct `ga_session_id`. |
| `view_session_id` | `string_value` | `view_session_id` | Created on `offer_browse_click`, carried across all `explore_stay_*` events of that modal open. |

### 4.2 The 13 Tracking Groups + Supporting Events

| # | Tracking Group | Authoritative Event Name(s) | Required Diversity (PDF pp. 6–7) | Key Parameters & Provenance |
| :-: | :--- | :--- | :--- | :--- |
| **1** | **Exposure** | `offer_card_impression` | 0 observed (under full coverage), 1 or many impressions, unqualified impression (`visible_pct < 50` or `visible_duration_ms < 1000`). | `customer_request_id`, `hotel_bid_id`, `ga_session_id`, `card_position`, `total_offers_count`, `is_auto_bid`, `match_rate_pct`, `offer_total_price`, `currency`, `is_expired` (`source-verified`); `visible_pct`, `visible_duration_ms`, `is_qualified_impression` (`mock-only / unverified`). |
| **2** | **Position** | `offer_card_impression` *(params)* | Top / middle / bottom of list; position changes across repeated impressions. | Uses `card_position` & `total_offers_count` on `offer_card_impression` (shared event with Group 1). |
| **3** | **Card Interaction** | `offer_card_photo_slide` | No slide, 1/multiple slides, slide back to previous photo. | `customer_request_id`, `hotel_bid_id`, `room_option_id`, `ga_session_id`, `slide_index` (**1-based**, `source-verified` `[GNS] xlsx`); `direction` (`mock-only`). |
| **4** | **Room Interest** | `offer_room_option_switch` | No switch, switch 1/multiple options, return to prior option (**ONLY on multi-option bids** with `>= 2` active `bid_room_options`). | `customer_request_id`, `hotel_bid_id`, `room_option_id`, `ga_session_id`, `room_option_index`, `room_type_key` (`source-verified`). |
| **5** | **Detail Interest** | `offer_browse_click`, `explore_stay_modal_view` | Never opened, 1 or multiple view sessions, `offer_browse_click` without `explore_stay_modal_view` rendering. | `view_session_id`, `trigger_element` (`browse_button`\|`card_thumbnail`), `card_position`, `match_rate_pct`, `offer_total_price`, `elapsed_since_bid_sec`, `remaining_ttl_sec`, `star_rating`, `review_score`, `review_count`, `currency` (`source-verified` `[GNS] xlsx`). |
| **6** | **Content Interest** | `explore_stay_description_engage` | No interaction, expand/engage once, multiple valid engagements. | `view_session_id`, `room_option_id`, `description_dwell_ms`, `action_type` (`read_script`\|`ai_translate`\|`expand` — `partially-verified`: `read_script`/`ai_translate` in `[GNS] xlsx`, `expand` per PDF p.7), `target_lang`. |
| **7** | **Gallery Interest** | `explore_stay_gallery_open`, `explore_stay_media_click` | Room/hotel/facility photos, video if supported; media click with AND without gallery open. | `view_session_id`, `media_count`, `trigger_element` (param verified; gallery values `mock-only`), `media_id`, `media_type` (`image`\|`video`), `content_category` (`rooms`\|`property_views`\|`facilities`\|`dining`\|`nearby_attractions`\|`videos`), `action_type` (`photo_open`\|`video_play`\|`video_complete`, `source-verified` `[GNS] xlsx`), `view_duration_sec`. |
| **8** | **Location Interest** | `explore_stay_map_interact` | No interaction, zoom/pan/open external maps. | `view_session_id`, `map_action` (`zoom_in`\|`zoom_out`\|`pan_drag`\|`open_google_maps_link`, `source-verified` `[GNS] xlsx`). |
| **9** | **Review Interest** | `explore_stay_review_inspect` | Never inspected, 1 or multiple inspections. | `view_session_id`, `review_id`, `review_count` (`source-verified`). |
| **10** | **Price Interest** | `explore_stay_ota_compare_click` | No comparison, click 1 or multiple OTAs. | `view_session_id`, `ota_code` (`agoda`\|`booking`\|`trip`\|`expedia` — `partially-verified`: Staging BE keys vs `[GNS] xlsx` short aliases `A`/`B`/`T`/`E`), `ota_price`, `offer_total_price`, `saving_pct`. |
| **11** | **Selection** | `offer_card_select_click`, `explore_stay_select_click` | Direct select (including without impression), select from detail, valid retry, selected without award/booking. | `room_option_id`, `view_session_id` (detail only), `offer_total_price`, `currency`, `match_rate_pct`, `decision_duration_sec`, `was_detail_viewed`, `browse_count_before_select`, `total_dwell_ms`, `media_clicked_count` (`source-verified`). |
| **12** | **Rejection** | `offer_reject_confirm` *(+ supporting `offer_reject_attempt`, `offer_rejection_feedback_submit`)* | Confirmed reject, opened confirm modal without confirming, optional structured self-reported feedback (NO free-text PII). | `match_rate_pct`, `unmatched_keys`, `offer_total_price`, `decision_duration_sec`, `was_detail_viewed` (`source-verified`); `reason_code` on feedback (`mock-only enum`). |
| **13** | **Engagement Time** | `explore_stay_active_time_summary` | Short/medium/long active time, multi-session, multiple **cumulative checkpoints** (**VALID cumulative data — NOT errors!**), missing summary. | Capture verified in Workbook v4 r43 (`active_time_ms`, `hidden_time_ms`, `idle_time_ms`, `interaction_count`, `max_scroll_depth_pct`); exact snake_case param names & checkpoint flags (`checkpoint_seq`, `is_cumulative`, `flush_reason`) explicitly marked **`unverified / mock-only`** (Confluence STEP 03.2–3.3 inaccessible). |

- **Supporting Events in Scope** (`Workbook v4` + `[GNS] Database Schema.xlsx`): `offer_listing_view` (request-level, no `hotel_bid_id`), `offer_card_ota_expand` (`action_type`: `expand_badges`\|`collapse_badges`), `offer_reject_attempt`, `offer_rejection_feedback_submit`, `explore_stay_room_carousel_interact` (`slide_index` 1-based; `action_type`: `slide_switch`\|`open_gallery_from_room`), `explore_stay_gallery_tab_switch`, `explore_stay_scroll_summary`, `explore_stay_modal_close` (`close_method`: `close_x_button`\|`escape_key`\|`backdrop_click`).

### 4.3 `observation_windows` Mock Metadata Contract & Missingness Semantics (PDF p.8)
> **Mock Metadata ONLY — NOT a new BE or GA4 production schema.**

- **Request-level**: `{ "requestId": "<req_id>", "asOf": "<ISO-8601 UTC <= 2026-12-01T00:00:00Z>", "sourceComplete": true|false }`
- **Bid-level**: `{ "requestId": "<req_id>", "bidId": "<bid_id>", "asOf": "<ISO-8601 UTC <= 2026-12-01T00:00:00Z>", "coverage": "FULL"|"PARTIAL"|"UNKNOWN"|"NOT_APPLICABLE", "measuredEvents": ["ALL_13"] | ["offer_card_impression", ...] | [] }` *(exact `coverage` enum labels marked `mock-convention` since Confluence example is inaccessible)*.
- **Three-Way Missingness Distinction (Strict)**:
  1. **`0` Observed**: Bid submitted, tracking group IS covered (`coverage = "FULL"` or group in `measuredEvents`), and 0 events occurred.
  2. **`null / UNKNOWN`** (~10–15% of submitted offers mock target): `coverage = "UNKNOWN"` or `PARTIAL` with group absent from `measuredEvents`. **One event present NEVER proves other groups were measured!**
  3. **`N/A`**: Bid opportunity never submitted an offer -> `coverage = "NOT_APPLICABLE"`, `measuredEvents = []`, 0 events.

### 4.4 Dual Format Parity Rule (CSV `parameters_json` vs. JSONL Typed `event_params`)
- Per PDF pp. 8–9, emit **either** 1 raw CSV (`parameters_json`) **or** 1 raw JSONL (typed `event_params` with `string_value`/`int_value`/`float_value`/`double_value`), **or BOTH**. If both are delivered, they MUST represent the **exact same event set** (1:1 `event_uid` parity, identical row counts — NEVER summed/double-counted).

### 4.5 Section 4 Combined BE + GA4 Counter-Examples & Intentional Data Quality Cases (PDF pp. 9–10)
- **Behavioral / Business Counter-Examples** (across whole dataset; ~30+ eligible offers in key cohorts to test downstream rules without forcing 30 on every cell):
  - **Price / Matching**: Low price wins AND loses; high price still wins; high matchScore wins AND loses; Current Hotel higher than winner yet lower than median of other comparable peers (eligible & comparable offers only).
  - **Response / Availability**: Fast wins AND loses; slow still wins; unsubmitted raw `rejected`; expired/withdrawn (`cancelledByHotel`) before award; manual resubmit replacing room option.
  - **Behavior**: High impressions / long engagement still loses; low interaction or direct select (no impression) still wins; OTA/map/review clicks do NOT imply loss; selected without confirmed award.
  - **Competition / No Winner**: Single offer wins OR fails to convert; multiple offers end with no winner (with AND without heavy interaction); zero submitted offers; winner is NOT the cheapest offer.
  - **Aggregate / Seasonality**: Holiday demand spike where some hotels' win rate rises AND others' falls; Auto vs Manual differences; growing / declining / stable hotels; cohorts with positive, negative, mixed, unclear, and insufficient-evidence patterns.
- **Intentional Data Quality Test Cases (10 Required Categories — PDF pp. 9–10)**:
  - MUST NOT silently corrupt clean main data; keep either in dedicated quality-test files or explicitly registered with exact IDs & reasons in D04 (never randomly sprinkled, never pre-cleaned away):
    1. `duplicate_event` (duplicate `event_uid`)
    2. `missing_required_field` (required BE/GA4 field missing)
    3. `orphan_bid` (GA4 event referencing non-existent `hotel_bid_id` or bid referencing non-existent request)
    4. `request_mismatch` (GA4 `customer_request_id` disagrees with `hotel_bid_id`'s parent request)
    5. `post_cutoff_event` (timestamp `>= 2026-12-01T00:00:00Z`)
    6. `historical_room_option` (**VALID historical data — NOT an error!** Event referencing superseded `room_option_id` with valid manual resubmission version evidence)
    7. `cumulative_checkpoint` (**VALID cumulative data — NOT an error!** Multiple monotonic `explore_stay_active_time_summary` checkpoints in the same `view_session_id`)
    8. `non_comparable_price_or_currency` (mismatched currency `USD` vs `KRW`/`VND` or mismatched fee/tax basis)
    9. `missing_award_evidence` (`bidStatus = "accepted"` with missing `accommodation_bookings`, or booking with incomplete award history)
    10. `ambiguous_submission_trap` (e.g., `responseTime = 0` or `totalPrice` present without `respondAt`/`bidRoomOptions` to prove single-field shortcuts fail).

---

## 5. Verified Catalog & Location Codes vs. Mock-Only Codes

| Domain | Verification Status | Exact Codes / Values | Notes |
| :--- | :--- | :--- | :--- |
| **Countries (`stayingCountry`)** | `source-verified` (Staging `/api/locations/countries`) | `VN` (Vietnam, `VND`, `Asia/Ho_Chi_Minh`); `KR` (Republic of Korea, `KRW`, `Asia/Seoul`) | VN has 2-level hierarchy (`state -> city/ward`); KR has 4-level (`state -> city -> district -> ward`). |
| **Destinations (`stayingProvince` / `stayingCity`)** | `source-verified` (Staging `/api/locations/children`) | **VN**: `VN-DN` (Da Nang City — 4 hotels), `VN-HCM` (Ho Chi Minh City — 3 hotels), `VN-HN` (Ha Noi City — 3 hotels)<br>**KR**: `KR-11` (Seoul — 4 hotels), `KR-26` (Busan — 3 hotels), `KR-49` (Jeju — 3 hotels) | Staging `OP-834`: KR special/metro cities mirror `stayingCity = stayingProvince` with empty district/ward. Any finer L3 district/ward code if added MUST be tagged `mock-only`. |
| **Accommodation Config** | `source-verified` (Staging `/api/system-configs`) | `id = 1`, `accommodationType = "hotel"`, `hardRulesFilter = ["accommodation.room"]` | Relation to `accommodation-config`, NOT a new enum. |
| **Room Types (`accommodation.room`)** | `source-verified` (Staging `/api/system-configs`) | `standard`, `deluxe`, `executive`, `suite`, `superior`, `anyRoom` | `anyRoom` is request-side wildcard only; room configs use the 5 concrete types. |
| **Bed Types (`accommodation.bed`)** | `source-verified` (Staging `/api/system-configs`) | `single`, `doubleSingle` ("Standard"), `double`, `queen`, `anyBed` | `anyBed` is request-side wildcard only. |
| **Service Types (`accommodation.service`)** | `source-verified` (Staging `/api/system-configs`) | `breakfast`, `swimmingPool`, `wifi`, `parkingLot`, `petAllow`, `lateCheckout`, `amenities`, `OTT`, `laundry`, `wheelChair`, `elevator` | 11 verified service keys. (Note: Workbook v4 `EC-14` notes `<= 2` services per form as an agreed UI rule; reflect realistic 0–2 selections on clean requests). |
| **Amenity Types** | `source-verified` (Staging `/api/system-configs`) | `minibar`, `tv`, `wifi`, `airConditioner` | Room-level amenities. |
| **System Parameters** | `source-verified` (Staging `/api/system-configs`) | `BID_TTL_HOURS = 1`, `MAX_GUESTS_FOR_AUTOBID = 8`, `MAX_ROOMS_FOR_AUTOBID = 4`, `VAT_PERCENT = 10`, `FEE_PERCENT = 10` (Stag) / `15` (Prod) | Auto-Bid cannot fire when `guestCount > 8` or `roomCount > 4`. |
| **View Types (`viewTypes` / `viewType`)** | **`mock-only / unverified catalog`** | e.g. `cityView`, `oceanView`, `riverView`, `mountainView`, `gardenView`, `anyView` | Field exists on Strapi/Staging (`anyView` wildcard seen in Partner Ops), but Staging `system-configs` has no `accommodation.view` group -> MUST carry explicit `mock-only` mapping in D01. |
| **`segmentType`** | **`mock-only / unverified`** | `null` (default) or explicitly mapped mock code | Listed in PDF p.4; NOT in Staging traveler DTO. NEVER use for `solo/couple/family/group`. |
| **OTA Codes (`pricingCompareOTAs`, `ota_code`)** | `source-verified` (Staging API + `[GNS] Database Schema.xlsx`) | `agoda`, `booking`, `trip`, `expedia` | Present, partial subset, `null`, or explicitly flagged non-comparable cases. |
