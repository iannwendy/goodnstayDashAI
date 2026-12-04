#!/usr/bin/env python3
"""
Independent Zero-Trust QA Validator for goodNstay STEP 02-03 MVP Synthetic Input Data
(20 Synthetic Hotels, 15 Months, Deliverables D01-D04 ONLY; NO STEP 04-10 analytics).

Validates:
  1. Contract & D01 dictionary alignment + exact file paths
  2. Schema, data types, enums & strict anti-leakage (zero derived STEP 01/04 fields,
     zero payment_*/post-booking GA4 events, zero real hotel names or PII)
  3. Scale, geography (10 VN / 10 KR), 60-120 room configs, 15-month matrix vs 34,800 target,
     non-uniformity across hotels & days, natural bids/request (not forced 3/request)
  4. PK/FK & logical integrity across all 6 BE entities + GA4 + observation_windows,
     M:N roomOptions[], parent totalRooms/totalPrice reconciliation, room-capacity & matching,
     Auto-Bid guardrails, offer_room_option_switch (>=2 options only), 1-based slide_index
  5. Strict UTC timeline & cutoff (< 2026-12-01T00:00:00Z on clean BE/GA4 events/outcomes;
     <= 2026-12-01T00:00:00Z on observation_windows.asOf), lifecycle ordering, valid
     pre-resubmit v1 temporal window [bid.createdAt, supersededAt), open requests near cutoff
  6. Lossless 1:1 dual-format parity between GA4 JSONL and 15-column CSV (main + Class B)
  7. All 13 GA4 tracking groups (G01-G13) + 8 supporting events, 10-15% UNKNOWN/PARTIAL
     on submitted offers, 3-way missingness (0 observed vs UNKNOWN vs NOT_APPLICABLE),
     exact sourceComplete rule, 15 GA4 journey diversity floors
  8. Section 4 combined BE+GA4 counter-example floors & raw sample adequacy (>=30 in key
     raw slices — strictly raw counts, NEVER computing STEP 04 KPIs or analytical rules)
  9. Class A special cases (verified accurate, NOT misclassified as errors) and all 50
     isolated Class B *_qt_* records actively triggering their exact expected fault class.

Usage:
  python3 scripts/validate_all.py --be-only --strict
  python3 scripts/validate_all.py --write-d04 --strict
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import statistics
import sys
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple


REPO_ROOT = Path(__file__).resolve().parents[2]
PKG_ROOT = Path(__file__).resolve().parents[1]
CONTRACT_PATH = PKG_ROOT / "config" / "generation_contract.json"

WINDOW_START_ISO = "2025-09-01T00:00:00Z"
CUTOFF_ISO = "2026-12-01T00:00:00Z"
WINDOW_START_US = 1756684800000000
CUTOFF_US = 1796083200000000

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?:\+\d{1,3}[\s-]?\d{7,12}|(?<!\w)0\d{9,10}(?!\w))")
CARD_PAN_RE = re.compile(r"(?<!\d)(?:\d{4}[-\s]){3}\d{4}(?!\d)")
REAL_BRAND_RE = re.compile(
    r"\b("
    r"marriott|hilton|hyatt|sheraton|intercontinental|novotel|lotte|shilla|signiel|"
    r"vinpearl|pullman|sofitel|four\s+seasons|ritz[-\s]carlton|accor|melia|ibis|"
    r"courtyard\s+by|stay\s+hotel\s+h11|l'amour|my\s+khe|radisson|wyndham|westin|"
    r"kempinski|shangri[-\s]la|grand\s+mercure|jw\s+marriott|fairmont"
    r")\b",
    re.IGNORECASE,
)

FORBIDDEN_FIELD_NAMES: Set[str] = {
    "segment",
    "group_type",
    "traveler_segment",
    "price_tier",
    "tier",
    "outcome",
    "win_loss",
    "bid_outcome",
    "loss_reason",
    "win_reason",
    "price_bucket",
    "price_band",
    "kpi_win_rate",
    "updatedAt",
    "otaProfile",
    "generator_profile",
    "price_positioning_note",
    "cohort_pattern",
    "trajectory",
    "holiday_win_behavior",
}

FORBIDDEN_BE_EXACT_VALUES_UPPER: Set[str] = {
    "WIN",
    "LOSS_TO_OTHER",
    "NO_WINNER",
    "PENDING",
    "UNKNOWN",
}

FORBIDDEN_BE_SEGMENT_TIER_VALUES_LOWER: Set[str] = {
    "budget",
    "premium",
    "solo",
    "couple",
    "family",
    "group",
}

IN_SCOPE_GA4_EVENTS: Dict[str, str] = {
    "offer_card_impression": "G01/G02",
    "offer_card_photo_slide": "G03",
    "offer_room_option_switch": "G04",
    "offer_browse_click": "G05",
    "explore_stay_modal_view": "G05",
    "explore_stay_description_engage": "G06",
    "explore_stay_gallery_open": "G07",
    "explore_stay_media_click": "G07",
    "explore_stay_map_interact": "G08",
    "explore_stay_review_inspect": "G09",
    "explore_stay_ota_compare_click": "G10",
    "offer_card_select_click": "G11",
    "explore_stay_select_click": "G11",
    "offer_reject_confirm": "G12",
    "explore_stay_active_time_summary": "G13",
    "offer_listing_view": "SUP",
    "offer_card_ota_expand": "SUP",
    "offer_reject_attempt": "SUP",
    "offer_rejection_feedback_submit": "SUP",
    "explore_stay_room_carousel_interact": "SUP",
    "explore_stay_gallery_tab_switch": "SUP",
    "explore_stay_scroll_summary": "SUP",
    "explore_stay_modal_close": "SUP",
}

ROOM_OPTION_REQUIRED_EVENTS: Set[str] = {
    "offer_card_photo_slide",
    "offer_room_option_switch",
    "offer_card_select_click",
    "explore_stay_select_click",
    "explore_stay_room_carousel_interact",
}

EXPLORE_STAY_EVENTS: Set[str] = {
    e for e in IN_SCOPE_GA4_EVENTS if e.startswith("explore_stay_")
}

PRIMARY_GROUP_EVENTS: Dict[str, List[str]] = {
    "G01_Exposure": ["offer_card_impression"],
    "G02_Position": ["offer_card_impression"],
    "G03_Card_Interaction": ["offer_card_photo_slide"],
    "G04_Room_Interest": ["offer_room_option_switch"],
    "G05_Detail_Interest": ["offer_browse_click", "explore_stay_modal_view"],
    "G06_Content_Interest": ["explore_stay_description_engage"],
    "G07_Gallery_Interest": ["explore_stay_gallery_open", "explore_stay_media_click"],
    "G08_Location_Interest": ["explore_stay_map_interact"],
    "G09_Review_Interest": ["explore_stay_review_inspect"],
    "G10_Price_Interest": ["explore_stay_ota_compare_click"],
    "G11_Selection": ["offer_card_select_click", "explore_stay_select_click"],
    "G12_Rejection": ["offer_reject_confirm"],
    "G13_Engagement_Time": ["explore_stay_active_time_summary"],
}

SUPPORTING_EVENTS: List[str] = [
    "offer_listing_view",
    "offer_card_ota_expand",
    "offer_reject_attempt",
    "offer_rejection_feedback_submit",
    "explore_stay_room_carousel_interact",
    "explore_stay_gallery_tab_switch",
    "explore_stay_scroll_summary",
    "explore_stay_modal_close",
]


def parse_iso_utc(ts: Any) -> Optional[int]:
    """Parse ISO-8601 UTC timestamp string into epoch microseconds."""
    if not isinstance(ts, str) or not ts:
        return None
    s = ts.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    dt_utc = dt.astimezone(timezone.utc)
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    delta = dt_utc - epoch
    return (delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds


def parse_date_ymd(val: Any) -> Optional[date]:
    if not isinstance(val, str) or len(val) != 10:
        return None
    try:
        return date.fromisoformat(val)
    except ValueError:
        return None


def us_to_utc_month(ts_us: int) -> str:
    dt = datetime.fromtimestamp(ts_us / 1_000_000, tz=timezone.utc)
    return dt.strftime("%Y-%m")


def us_to_utc_date_yyyymmdd(ts_us: int) -> str:
    dt = datetime.fromtimestamp(ts_us / 1_000_000, tz=timezone.utc)
    return dt.strftime("%Y%m%d")


def us_to_utc_day(ts_us: int) -> str:
    dt = datetime.fromtimestamp(ts_us / 1_000_000, tz=timezone.utc)
    return dt.strftime("%Y-%m-%d")


def read_jsonl(path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as fh:
        for line_no, raw in enumerate(fh, start=1):
            line = raw.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON at {path}:{line_no}: {exc}") from exc
    return rows


def extract_ga4_params(event_params: Any) -> Tuple[Dict[str, Any], List[str]]:
    """Convert GA4 JSONL typed event_params array to flat dict; collect type errors."""
    out: Dict[str, Any] = {}
    errs: List[str] = []
    if not isinstance(event_params, list):
        return out, ["event_params is not a list"]
    valid_val_keys = {"string_value", "int_value", "float_value", "double_value"}
    for idx, entry in enumerate(event_params):
        if not isinstance(entry, dict) or "key" not in entry or "value" not in entry:
            errs.append(f"event_params[{idx}] missing key/value")
            continue
        k = entry["key"]
        vobj = entry["value"]
        if not isinstance(vobj, dict):
            errs.append(f"event_params[{k}].value not dict")
            continue
        non_null_typed = [
            vk for vk in valid_val_keys if vk in vobj and vobj[vk] is not None
        ]
        unknown_keys = set(vobj.keys()) - valid_val_keys
        if unknown_keys:
            errs.append(f"event_params[{k}] unknown value keys {sorted(unknown_keys)}")
        if len(non_null_typed) == 0:
            out[k] = None
        elif len(non_null_typed) == 1:
            vk = non_null_typed[0]
            val = vobj[vk]
            if vk == "string_value" and not isinstance(val, str):
                errs.append(f"event_params[{k}] string_value not str")
            elif vk == "int_value" and (isinstance(val, bool) or not isinstance(val, int)):
                errs.append(f"event_params[{k}] int_value not int")
            elif vk in ("float_value", "double_value") and (
                isinstance(val, bool) or not isinstance(val, (int, float))
            ):
                errs.append(f"event_params[{k}] {vk} not numeric")
            out[k] = val
        else:
            errs.append(f"event_params[{k}] multiple typed values {non_null_typed}")
            out[k] = vobj[non_null_typed[0]]
    return out, errs


def resolve_repo_path(rel_path: str) -> Path:
    return REPO_ROOT / rel_path


class AuditCollector:
    """Tracks independent QA checks with pass/fail status, counts, and sample failures."""

    def __init__(self) -> None:
        self.checks: List[Dict[str, Any]] = []
        self.metrics: Dict[str, Any] = {}

    def record(
        self,
        check_id: str,
        category: str,
        description: str,
        passed: bool,
        details: Any = None,
        samples: Optional[List[Any]] = None,
        owner: Optional[str] = None,
    ) -> None:
        entry: Dict[str, Any] = {
            "check_id": check_id,
            "category": category,
            "description": description,
            "status": "PASS" if passed else "FAIL",
        }
        if details is not None:
            entry["details"] = details
        if samples:
            entry["failure_samples"] = samples[:10]
        if owner and not passed:
            entry["suspected_owner"] = owner
        self.checks.append(entry)

    def summary(self) -> Dict[str, Any]:
        total = len(self.checks)
        passed = sum(1 for c in self.checks if c["status"] == "PASS")
        failed = total - passed
        return {
            "total_checks": total,
            "passed_checks": passed,
            "failed_checks": failed,
            "overall_status": "PASS" if failed == 0 else "FAIL",
        }


def scan_object_anti_leakage(
    obj: Any,
    entity_name: str,
    record_id: str,
    is_be: bool,
    seen_strings: Set[str],
    forbidden_field_hits: List[str],
    forbidden_val_hits: List[str],
    pii_hits: List[str],
    parent_key: str = "",
) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in FORBIDDEN_FIELD_NAMES:
                if len(forbidden_field_hits) < 20:
                    forbidden_field_hits.append(f"{entity_name}:{record_id}.{k}")
            scan_object_anti_leakage(
                v,
                entity_name,
                record_id,
                is_be,
                seen_strings,
                forbidden_field_hits,
                forbidden_val_hits,
                pii_hits,
                parent_key=k,
            )
    elif isinstance(obj, list):
        for item in obj:
            scan_object_anti_leakage(
                item,
                entity_name,
                record_id,
                is_be,
                seen_strings,
                forbidden_field_hits,
                forbidden_val_hits,
                pii_hits,
                parent_key=parent_key,
            )
    elif isinstance(obj, str):
        if is_be:
            if obj in FORBIDDEN_BE_EXACT_VALUES_UPPER or (
                obj.lower() == "pending" and parent_key != "bidStatus"
            ):
                if len(forbidden_val_hits) < 20:
                    forbidden_val_hits.append(f"{entity_name}:{record_id}.{parent_key}={obj}")
            if parent_key not in {"roomName", "hotelName", "destinationLabel", "destinationName"}:
                if obj.lower() in FORBIDDEN_BE_SEGMENT_TIER_VALUES_LOWER:
                    if len(forbidden_val_hits) < 20:
                        forbidden_val_hits.append(f"{entity_name}:{record_id}.{parent_key}={obj}")
                if entity_name == "hotel_branches" and parent_key not in {"roomTypes"} and obj.lower() == "standard":
                    if len(forbidden_val_hits) < 20:
                        forbidden_val_hits.append(f"{entity_name}:{record_id}.{parent_key}={obj}")
        if obj and obj not in seen_strings:
            seen_strings.add(obj)
            if EMAIL_RE.search(obj):
                if len(pii_hits) < 20:
                    pii_hits.append(f"email:{entity_name}:{record_id}.{parent_key}={obj}")
            if PHONE_RE.search(obj) and not obj.startswith(("CRQ-", "req_", "bid_", "bro_", "bkg_", "evt_", "usr_", "vs_")):
                if len(pii_hits) < 20:
                    pii_hits.append(f"phone:{entity_name}:{record_id}.{parent_key}={obj}")
            if CARD_PAN_RE.search(obj):
                if len(pii_hits) < 20:
                    pii_hits.append(f"pan:{entity_name}:{record_id}.{parent_key}={obj}")
            if REAL_BRAND_RE.search(obj):
                if len(pii_hits) < 20:
                    pii_hits.append(f"real_brand:{entity_name}:{record_id}.{parent_key}={obj}")


def load_be_dictionary_columns(d01_dir: Path) -> Dict[str, Set[str]]:
    cols: Dict[str, Set[str]] = defaultdict(set)
    with (d01_dir / "BE_data_dictionary.csv").open("r", encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            cols[row["entity"]].add(row["field_name"])
    return dict(cols)


def check_capacity_possible(
    eligible_configs: List[Dict[str, Any]], room_count: int, guest_count: int
) -> bool:
    if not eligible_configs or room_count <= 0:
        return False
    max_cap_per_room = max(int(rc["maxGuestPerRoom"]) for rc in eligible_configs)
    return room_count * max_cap_per_room >= guest_count


def run_validation(be_only: bool = False, write_d04: bool = False) -> Tuple[AuditCollector, Dict[str, Any]]:
    t0 = time.time()
    audit = AuditCollector()
    contract = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
    out_paths = contract["output_paths"]
    d01_dir = resolve_repo_path(out_paths["d01_dir"])
    d02_files = out_paths["d02_files"]
    d03_files = out_paths["d03_files"]

    # ------------------------------------------------------------------
    # 1. File Presence & D01 Dictionary Checks
    # ------------------------------------------------------------------
    required_d01 = [
        d01_dir / "D01_Data_Dictionary.md",
        d01_dir / "BE_data_dictionary.csv",
        d01_dir / "GA4_tracking_dictionary.csv",
        d01_dir / "join_map.json",
    ]
    missing_d01 = [str(p.relative_to(REPO_ROOT)) for p in required_d01 if not p.exists()]
    audit.record(
        "FILE-01",
        "Files & Contract",
        "All D01 Data Dictionary files exist",
        len(missing_d01) == 0,
        {"missing": missing_d01},
        owner="@dict-architect",
    )

    be_required_keys = [
        "hotel_branches",
        "hotel_room_configs",
        "customer_requests",
        "hotel_bids",
        "bid_room_options",
        "accommodation_bookings",
        "catalog_reference",
    ]
    missing_be = [
        d02_files[k] for k in be_required_keys if not resolve_repo_path(d02_files[k]).exists()
    ]
    for qk, qrel in d02_files["quality_test_files"].items():
        if not resolve_repo_path(qrel).exists():
            missing_be.append(qrel)
    audit.record(
        "FILE-02",
        "Files & Contract",
        "All D02 BE clean files + Class B BE files exist at exact contract output_paths",
        len(missing_be) == 0,
        {"missing": missing_be},
        owner="@be-builder",
    )

    if not be_only:
        ga4_required_keys = [
            "ga4_raw_events_jsonl",
            "ga4_raw_events_csv",
            "observation_windows_requests",
            "observation_windows_bids",
        ]
        missing_ga4 = [
            d03_files[k] for k in ga4_required_keys if not resolve_repo_path(d03_files[k]).exists()
        ]
        for qk, qrel in d03_files["quality_test_files"].items():
            if not resolve_repo_path(qrel).exists():
                missing_ga4.append(qrel)
        audit.record(
            "FILE-03",
            "Files & Contract",
            "All D03 GA4 clean files + observation_windows + Class B GA4 files exist at exact contract output_paths",
            len(missing_ga4) == 0,
            {"missing": missing_ga4},
            owner="@ga4-builder",
        )

    if missing_d01 or missing_be or (not be_only and missing_ga4):
        return audit, {}

    be_dict_cols = load_be_dictionary_columns(d01_dir)
    join_map = json.loads((d01_dir / "join_map.json").read_text(encoding="utf-8"))

    # ------------------------------------------------------------------
    # 2. Load D02 BE Entities
    # ------------------------------------------------------------------
    branches = read_jsonl(resolve_repo_path(d02_files["hotel_branches"]))
    room_configs = read_jsonl(resolve_repo_path(d02_files["hotel_room_configs"]))
    requests = read_jsonl(resolve_repo_path(d02_files["customer_requests"]))
    bids = read_jsonl(resolve_repo_path(d02_files["hotel_bids"]))
    bid_options = read_jsonl(resolve_repo_path(d02_files["bid_room_options"]))
    bookings = read_jsonl(resolve_repo_path(d02_files["accommodation_bookings"]))
    catalog_ref = json.loads(resolve_repo_path(d02_files["catalog_reference"]).read_text(encoding="utf-8"))

    be_manifest_path = resolve_repo_path(d02_files["manifest"])
    be_manifest = json.loads(be_manifest_path.read_text(encoding="utf-8")) if be_manifest_path.exists() else {}

    # Load Class B BE files
    qt_reqs = read_jsonl(resolve_repo_path(d02_files["quality_test_files"]["customer_requests"]))
    qt_bids = read_jsonl(resolve_repo_path(d02_files["quality_test_files"]["hotel_bids"]))
    qt_bkgs = read_jsonl(resolve_repo_path(d02_files["quality_test_files"]["accommodation_bookings"]))

    # ------------------------------------------------------------------
    # 3. BE Schema, Anti-Leakage, PII, and PK Uniqueness
    # ------------------------------------------------------------------
    seen_strings: Set[str] = set()
    forbidden_field_hits: List[str] = []
    forbidden_val_hits: List[str] = []
    pii_hits: List[str] = []
    qt_leak_hits: List[str] = []
    schema_errors: List[str] = []

    be_entities_list = [
        ("hotel_branches", branches),
        ("hotel_room_configs", room_configs),
        ("customer_requests", requests),
        ("hotel_bids", bids),
        ("bid_room_options", bid_options),
        ("accommodation_bookings", bookings),
    ]

    pk_maps: Dict[str, Dict[str, Dict[str, Any]]] = {}
    pk_dup_errors: List[str] = []

    for ent_name, rows in be_entities_list:
        expected_cols = be_dict_cols.get(ent_name, set())
        allowed_extra = {"resubmissionCount"} if ent_name == "hotel_bids" else set()
        id_map: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            rid = str(row.get("id", ""))
            if not rid or rid in id_map:
                if len(pk_dup_errors) < 20:
                    pk_dup_errors.append(f"{ent_name}:{rid}")
            else:
                id_map[rid] = row
            if "_qt_" in rid:
                if len(qt_leak_hits) < 20:
                    qt_leak_hits.append(f"{ent_name}:{rid}")

            keys = set(row.keys())
            missing_k = expected_cols - keys
            extra_k = keys - expected_cols - allowed_extra
            if (missing_k or extra_k) and len(schema_errors) < 20:
                schema_errors.append(
                    f"{ent_name}:{rid} missing={sorted(missing_k)} extra={sorted(extra_k)}"
                )

            scan_object_anti_leakage(
                row,
                ent_name,
                rid,
                True,
                seen_strings,
                forbidden_field_hits,
                forbidden_val_hits,
                pii_hits,
            )
        pk_maps[ent_name] = id_map

    branch_by_id = pk_maps["hotel_branches"]
    rc_by_id = pk_maps["hotel_room_configs"]
    req_by_id = pk_maps["customer_requests"]
    bid_by_id = pk_maps["hotel_bids"]
    opt_by_id = pk_maps["bid_room_options"]
    bkg_by_id = pk_maps["accommodation_bookings"]

    audit.record(
        "BE-SCHEMA-01",
        "Schema & Anti-Leakage",
        "Exact BE column schema matches D01 BE_data_dictionary.csv across all 6 entities",
        len(schema_errors) == 0,
        {"error_count": len(schema_errors)},
        samples=schema_errors,
        owner="@be-builder",
    )
    audit.record(
        "BE-LEAK-01",
        "Schema & Anti-Leakage",
        "ZERO forbidden STEP 01/04 derived fields or generator-only keys in raw BE",
        len(forbidden_field_hits) == 0,
        {"hit_count": len(forbidden_field_hits)},
        samples=forbidden_field_hits,
        owner="@be-builder",
    )
    audit.record(
        "BE-LEAK-02",
        "Schema & Anti-Leakage",
        "ZERO forbidden derived outcome/segment/tier values in raw BE",
        len(forbidden_val_hits) == 0,
        {"hit_count": len(forbidden_val_hits)},
        samples=forbidden_val_hits,
        owner="@be-builder",
    )
    audit.record(
        "BE-PII-01",
        "Schema & Anti-Leakage",
        "ZERO real hotel names, emails, phones, or PANs in raw BE",
        len(pii_hits) == 0,
        {"hit_count": len(pii_hits)},
        samples=pii_hits,
        owner="@be-builder",
    )
    audit.record(
        "BE-PK-01",
        "PK/FK Integrity",
        "100% unique PKs across all 6 clean BE entities and zero *_qt_* leaks in clean main files",
        len(pk_dup_errors) == 0 and len(qt_leak_hits) == 0,
        {"duplicate_pks": len(pk_dup_errors), "qt_leaks": len(qt_leak_hits)},
        samples=pk_dup_errors + qt_leak_hits,
        owner="@be-builder",
    )

    # ------------------------------------------------------------------
    # 4. Catalog & Geography / Hotel / Room Config Scale Checks
    # ------------------------------------------------------------------
    expected_geo = {"VN-DN": 4, "VN-HCM": 3, "VN-HN": 3, "KR-11": 4, "KR-26": 3, "KR-49": 3}
    country_counts = Counter(b.get("countryCode") for b in branches)
    prov_counts = Counter(b.get("provinceCode") for b in branches)
    star_set = {b.get("starRating") for b in branches}
    autobid_on_hotels = [b["id"] for b in branches if b.get("enableAutoBid") is True]
    autobid_off_hotels = [b["id"] for b in branches if b.get("enableAutoBid") is False]
    unrated_hotels = [b["id"] for b in branches if b.get("rating") is None and b.get("reviewCount") == 0]
    rated_hotels = [b["id"] for b in branches if b.get("rating") is not None and (b.get("reviewCount") or 0) > 0]

    branch_field_errs: List[str] = []
    valid_room_concrete = set(contract["catalogs"]["roomTypes_concrete"])
    valid_room_req = set(contract["catalogs"]["roomTypes_request_allowed"])
    valid_bed_concrete = set(contract["catalogs"]["bedTypes_concrete"])
    valid_bed_req = set(contract["catalogs"]["bedTypes_request_allowed"])
    valid_view_concrete = set(contract["catalogs"]["viewTypes_mock_only"]["concrete"])
    valid_view_req = set(contract["catalogs"]["viewTypes_mock_only"]["request_allowed"])
    valid_services = set(contract["catalogs"]["serviceTypes_verified"])

    for b in branches:
        bid = b["id"]
        if b.get("accommodationType") != {"id": "acfg_1", "code": "hotel"}:
            branch_field_errs.append(f"{bid}: bad accommodationType")
        if b.get("countryCode") == "VN" and (b.get("currency") != "VND" or b.get("timezone") != "Asia/Ho_Chi_Minh"):
            branch_field_errs.append(f"{bid}: VN currency/timezone mismatch")
        if b.get("countryCode") == "KR" and (b.get("currency") != "KRW" or b.get("timezone") != "Asia/Seoul"):
            branch_field_errs.append(f"{bid}: KR currency/timezone mismatch")
        if b.get("cityCode") != b.get("provinceCode"):
            branch_field_errs.append(f"{bid}: cityCode != provinceCode")
        if not set(b.get("roomTypes") or []).issubset(valid_room_concrete):
            branch_field_errs.append(f"{bid}: invalid roomTypes")
        if not set(b.get("bedTypes") or []).issubset(valid_bed_concrete):
            branch_field_errs.append(f"{bid}: invalid bedTypes")
        if not set(b.get("viewTypes") or []).issubset(valid_view_concrete):
            branch_field_errs.append(f"{bid}: invalid viewTypes")
        if not set(b.get("serviceTypes") or []).issubset(valid_services):
            branch_field_errs.append(f"{bid}: invalid serviceTypes")
        ts = parse_iso_utc(b.get("createdAt"))
        if ts is None or ts >= WINDOW_START_US:
            branch_field_errs.append(f"{bid}: createdAt not < 2025-09-01")

    # Verify both Auto-Bid ON and OFF in every city pool
    city_autobid_mix_ok = all(
        any(b["enableAutoBid"] for b in branches if b["provinceCode"] == p)
        and any(not b["enableAutoBid"] for b in branches if b["provinceCode"] == p)
        for p in expected_geo
    )

    audit.record(
        "BE-SCALE-01",
        "Scale & Targets",
        "20 synthetic hotels (10 VN: 4 DN/3 HCM/3 HN; 10 KR: 4 Seoul/3 Busan/3 Jeju), 2-5 stars, rated/unrated, 12 Auto-Bid ON / 8 OFF",
        len(branches) == 20
        and dict(country_counts) == {"VN": 10, "KR": 10}
        and dict(prov_counts) == expected_geo
        and star_set == {2, 3, 4, 5}
        and len(autobid_on_hotels) == 12
        and len(autobid_off_hotels) == 8
        and len(unrated_hotels) >= 1
        and len(rated_hotels) >= 1
        and city_autobid_mix_ok
        and len(branch_field_errs) == 0,
        {
            "total_hotels": len(branches),
            "countries": dict(country_counts),
            "provinces": dict(prov_counts),
            "stars": sorted(star_set),
            "auto_bid_on": len(autobid_on_hotels),
            "auto_bid_off": len(autobid_off_hotels),
            "unrated_count": len(unrated_hotels),
            "city_autobid_mix_ok": city_autobid_mix_ok,
        },
        samples=branch_field_errs,
        owner="@be-builder",
    )

    # Room configs check
    rcs_by_branch: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    rc_errs: List[str] = []
    rc_ota_profiles = Counter()
    rc_zero_stock = 0
    rc_hidden = 0
    for rc in room_configs:
        rid = rc["id"]
        hb = rc.get("hotelBranch")
        if hb not in branch_by_id:
            rc_errs.append(f"{rid}: orphan hotelBranch {hb}")
            continue
        rcs_by_branch[hb].append(rc)
        br = branch_by_id[hb]
        if rc.get("currency") != br.get("currency"):
            rc_errs.append(f"{rid}: currency mismatch")
        if rc.get("roomType") not in valid_room_concrete:
            rc_errs.append(f"{rid}: bad roomType {rc.get('roomType')}")
        if rc.get("bedType") not in valid_bed_concrete:
            rc_errs.append(f"{rid}: bad bedType {rc.get('bedType')}")
        if rc.get("viewType") is not None and rc.get("viewType") not in valid_view_concrete:
            rc_errs.append(f"{rid}: bad viewType {rc.get('viewType')}")
        if not isinstance(rc.get("maxGuestPerRoom"), int) or not (1 <= rc["maxGuestPerRoom"] <= 6):
            rc_errs.append(f"{rid}: bad maxGuestPerRoom")
        if not isinstance(rc.get("pricePerNight"), (int, float)) or rc["pricePerNight"] <= 0:
            rc_errs.append(f"{rid}: bad pricePerNight")
        if rc.get("stockCount") == 0:
            rc_zero_stock += 1
        if rc.get("isVisible") is False:
            rc_hidden += 1
        if br.get("enableAutoBid") is False and rc.get("isAutoBidEnabled") is True:
            rc_errs.append(f"{rid}: isAutoBidEnabled=True on non-autobid branch")
        ota = rc.get("pricingCompareOTAs")
        if ota is None:
            rc_ota_profiles["missing"] += 1
        elif isinstance(ota, dict):
            if ota.get("comparable") is False:
                rc_ota_profiles["non_comparable"] += 1
            elif ota.get("booking") is None:
                rc_ota_profiles["partial"] += 1
            else:
                rc_ota_profiles["full"] += 1
        else:
            rc_errs.append(f"{rid}: invalid pricingCompareOTAs type")

    per_hotel_rc_counts = {hb_id: len(rcs_by_branch[hb_id]) for hb_id in branch_by_id}
    rc_per_hotel_ok = all(3 <= c <= 6 for c in per_hotel_rc_counts.values())
    audit.record(
        "BE-SCALE-02",
        "Scale & Targets",
        "60-120 logical room configs (3-6 per hotel), valid FKs, zero-stock/hidden & OTA full/partial/missing/non_comparable diversity",
        (60 <= len(room_configs) <= 120)
        and rc_per_hotel_ok
        and len(rc_errs) == 0
        and rc_zero_stock >= 1
        and rc_hidden >= 1
        and all(rc_ota_profiles[k] >= 1 for k in ("full", "partial", "missing", "non_comparable")),
        {
            "total_room_configs": len(room_configs),
            "min_per_hotel": min(per_hotel_rc_counts.values()),
            "max_per_hotel": max(per_hotel_rc_counts.values()),
            "zero_stock_count": rc_zero_stock,
            "hidden_count": rc_hidden,
            "ota_profiles": dict(rc_ota_profiles),
        },
        samples=rc_errs,
        owner="@be-builder",
    )

    # ------------------------------------------------------------------
    # 5. Customer Requests Validation & Diversity
    # ------------------------------------------------------------------
    valid_req_statuses = set(contract["catalogs"]["raw_status_enums"]["customer_requests_requestStatus"])
    req_errs: List[str] = []
    req_ts_map: Dict[str, int] = {}
    req_nights_map: Dict[str, int] = {}
    req_status_counts = Counter()
    req_room_buckets = Counter()
    req_night_buckets = Counter()
    req_lead_buckets = Counter()
    req_party_inferred = Counter()
    req_over_autobid_guests = 0
    req_over_autobid_rooms = 0
    req_stay_past_cutoff = 0
    open_req_ids: Set[str] = set()
    nomatch_req_ids: Set[str] = set()
    cutoff_date = date(2026, 12, 1)

    for r in requests:
        rid = r["id"]
        st = r.get("requestStatus")
        req_status_counts[st] += 1
        if st not in valid_req_statuses:
            req_errs.append(f"{rid}: invalid requestStatus={st}")
        if r.get("segmentType") is not None:
            req_errs.append(f"{rid}: segmentType must be null, got {r.get('segmentType')}")
        if r.get("accommodationType") != {"id": "acfg_1", "code": "hotel"}:
            req_errs.append(f"{rid}: invalid accommodationType")

        ts = parse_iso_utc(r.get("createdAt"))
        if ts is None or not (WINDOW_START_US <= ts < CUTOFF_US):
            req_errs.append(f"{rid}: createdAt out of [window_start, cutoff): {r.get('createdAt')}")
        else:
            req_ts_map[rid] = ts

        exp_ts = parse_iso_utc(r.get("expiredAt")) if r.get("expiredAt") is not None else None
        if r.get("expiredAt") is not None and (exp_ts is None or (ts is not None and exp_ts <= ts)):
            req_errs.append(f"{rid}: invalid expiredAt {r.get('expiredAt')}")

        ci = parse_date_ymd(r.get("checkInDate"))
        co = parse_date_ymd(r.get("checkOutDate"))
        if ci is None or co is None or co <= ci:
            req_errs.append(f"{rid}: invalid stay dates {r.get('checkInDate')}..{r.get('checkOutDate')}")
        else:
            nights = (co - ci).days
            req_nights_map[rid] = nights
            if ts is not None:
                cdate = datetime.fromtimestamp(ts / 1_000_000, tz=timezone.utc).date()
                lead = (ci - cdate).days
                if lead < 0:
                    req_errs.append(f"{rid}: checkInDate {ci} < createdAt date {cdate}")
                if lead == 0:
                    req_lead_buckets["same_day"] += 1
                elif lead <= 3:
                    req_lead_buckets["1_3_days"] += 1
                elif lead <= 7:
                    req_lead_buckets["4_7_days"] += 1
                elif lead <= 30:
                    req_lead_buckets["8_30_days"] += 1
                else:
                    req_lead_buckets["over_30_days"] += 1
            if nights == 1:
                req_night_buckets["1_night"] += 1
            elif nights <= 3:
                req_night_buckets["2_3_nights"] += 1
            elif nights <= 7:
                req_night_buckets["4_7_nights"] += 1
            else:
                req_night_buckets["8_plus_nights"] += 1
            if ci >= cutoff_date or co >= cutoff_date:
                req_stay_past_cutoff += 1

        rc_cnt = r.get("roomCount")
        gc = r.get("guestCount")
        comp = r.get("guestComposition") or {}
        if not isinstance(rc_cnt, int) or rc_cnt < 1:
            req_errs.append(f"{rid}: invalid roomCount={rc_cnt}")
        else:
            req_room_buckets["4+" if rc_cnt >= 4 else str(rc_cnt)] += 1
            if rc_cnt > 4:
                req_over_autobid_rooms += 1
        if not isinstance(gc, int) or gc < 1:
            req_errs.append(f"{rid}: invalid guestCount={gc}")
        else:
            if gc > 8:
                req_over_autobid_guests += 1
        if isinstance(comp, dict):
            adults = comp.get("adults", 0)
            children = comp.get("children", 0)
            infants = comp.get("infants", 0)
            if adults < 1 or (adults + children + infants) != gc:
                req_errs.append(f"{rid}: guestComposition sum != guestCount ({comp} vs {gc})")
            if isinstance(rc_cnt, int) and isinstance(gc, int):
                if rc_cnt > gc or math.ceil(gc / rc_cnt) > 4:
                    req_errs.append(f"{rid}: impossible room/guest ratio rooms={rc_cnt} guests={gc}")
            # Infer party profile purely for diversity check (NOT stored in BE)
            if adults == 1 and children == 0 and infants == 0:
                req_party_inferred["solo"] += 1
            elif adults == 2 and children == 0 and infants == 0:
                req_party_inferred["couple"] += 1
            elif children > 0 or infants > 0:
                req_party_inferred["family"] += 1
            else:
                req_party_inferred["group"] += 1

        if not (r.get("roomTypes") and set(r["roomTypes"]).issubset(valid_room_req)):
            req_errs.append(f"{rid}: bad roomTypes")
        if not (r.get("bedTypes") and set(r["bedTypes"]).issubset(valid_bed_req)):
            req_errs.append(f"{rid}: bad bedTypes")
        if not (r.get("viewTypes") and set(r["viewTypes"]).issubset(valid_view_req)):
            req_errs.append(f"{rid}: bad viewTypes")
        svcs = r.get("serviceTypes") or []
        if not set(svcs).issubset(valid_services) or len(svcs) > 2:
            req_errs.append(f"{rid}: bad serviceTypes {svcs}")

        loc = r.get("locationCodes") or {}
        snap = r.get("locationSnapshot") or {}
        prov = loc.get("stayingProvince")
        cc = loc.get("stayingCountry")
        if prov not in expected_geo:
            req_errs.append(f"{rid}: invalid stayingProvince={prov}")
        if loc.get("stayingCity") != prov or loc.get("stayingDistrict") != "" or loc.get("stayingWard") != "":
            req_errs.append(f"{rid}: OP-834 locationCodes violation {loc}")
        if snap.get("countryCode") != cc or snap.get("provinceCode") != prov or snap.get("cityCode") != prov:
            req_errs.append(f"{rid}: locationSnapshot mismatch {snap}")
        if (cc == "VN" and r.get("currency") != "VND") or (cc == "KR" and r.get("currency") != "KRW"):
            req_errs.append(f"{rid}: currency mismatch for {cc}")

        is_nm = r.get("isNoMatchedHotel")
        if (st == "cancelledNoMatchedHotel") != bool(is_nm):
            req_errs.append(f"{rid}: isNoMatchedHotel={is_nm} vs requestStatus={st}")
        if st == "cancelledNoMatchedHotel":
            nomatch_req_ids.add(rid)
        if st == "open":
            open_req_ids.add(rid)
            if ts is not None:
                hours_before_cutoff = (CUTOFF_US - ts) / 3_600_000_000.0
                if hours_before_cutoff > 48:
                    req_errs.append(f"{rid}: open request too far before cutoff ({hours_before_cutoff:.1f}h)")

    audit.record(
        "BE-REQ-01",
        "Schema & Diversity",
        "Customer requests valid schema/constraints, ~12k-14.5k scale, full room/night/lead/party/stay-past-cutoff diversity",
        len(req_errs) == 0
        and 11500 <= len(requests) <= 15500
        and all(req_room_buckets[k] >= 100 for k in ("1", "2", "3", "4+"))
        and all(req_night_buckets[k] >= 100 for k in ("1_night", "2_3_nights", "4_7_nights", "8_plus_nights"))
        and all(req_lead_buckets[k] >= 100 for k in ("same_day", "1_3_days", "4_7_days", "8_30_days", "over_30_days"))
        and all(req_party_inferred[k] >= 500 for k in ("solo", "couple", "family", "group"))
        and req_over_autobid_guests >= 20
        and req_over_autobid_rooms >= 20
        and req_stay_past_cutoff >= 50,
        {
            "total_requests": len(requests),
            "status_counts": dict(req_status_counts),
            "room_buckets": dict(req_room_buckets),
            "night_buckets": dict(req_night_buckets),
            "lead_buckets": dict(req_lead_buckets),
            "inferred_party_diversity": dict(req_party_inferred),
            "over_8_guests": req_over_autobid_guests,
            "over_4_rooms": req_over_autobid_rooms,
            "stay_past_cutoff": req_stay_past_cutoff,
            "error_count": len(req_errs),
        },
        samples=req_errs,
        owner="@be-builder",
    )

    # ------------------------------------------------------------------
    # 6. Index Bid Room Options & Bookings
    # ------------------------------------------------------------------
    opts_by_bid: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    active_opts_by_bid: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    superseded_opts_by_bid: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    opt_errs: List[str] = []

    for o in bid_options:
        oid = o["id"]
        bid_id = o.get("hotelBid")
        if bid_id not in bid_by_id:
            opt_errs.append(f"{oid}: orphan hotelBid {bid_id}")
            continue
        opts_by_bid[bid_id].append(o)
        parent_bid = bid_by_id[bid_id]
        parent_hb = parent_bid.get("hotelBranch")

        ro_list = o.get("roomOptions")
        if not isinstance(ro_list, list) or len(ro_list) == 0:
            opt_errs.append(f"{oid}: empty roomOptions[]")
        else:
            for rcid in ro_list:
                if rcid not in rc_by_id:
                    opt_errs.append(f"{oid}: orphan roomOption {rcid}")
                elif rc_by_id[rcid].get("hotelBranch") != parent_hb:
                    opt_errs.append(f"{oid}: roomOption {rcid} belongs to wrong branch")

        qty = o.get("quantity")
        nights = o.get("nights")
        unit_p = o.get("unitPrice")
        tot_p = o.get("totalPrice")
        if not (isinstance(qty, int) and qty >= 1 and isinstance(nights, int) and nights >= 1):
            opt_errs.append(f"{oid}: invalid qty/nights {qty}/{nights}")
        elif not (isinstance(unit_p, (int, float)) and unit_p > 0 and isinstance(tot_p, (int, float)) and tot_p > 0):
            opt_errs.append(f"{oid}: invalid unitPrice/totalPrice")
        else:
            nb = o.get("nightlyBreakdown")
            if nb is not None:
                if not isinstance(nb, list) or len(nb) != nights:
                    opt_errs.append(f"{oid}: nightlyBreakdown length != nights")
                else:
                    nb_sum = sum(x.get("lineTotal", 0) for x in nb)
                    if abs(nb_sum - tot_p) > 1e-6:
                        opt_errs.append(f"{oid}: nightlyBreakdown sum {nb_sum} != totalPrice {tot_p}")
            else:
                expected_tot = qty * nights * unit_p
                if abs(expected_tot - tot_p) > 1e-6:
                    opt_errs.append(f"{oid}: qty*nights*unitPrice {expected_tot} != totalPrice {tot_p}")

        is_sup = o.get("isSuperseded")
        sup_at = o.get("supersededAt")
        ver = o.get("optionVersion")
        if ver not in (1, 2):
            opt_errs.append(f"{oid}: invalid optionVersion={ver}")
        if is_sup is True:
            superseded_opts_by_bid[bid_id].append(o)
            sup_us = parse_iso_utc(sup_at)
            if sup_us is None or sup_us >= CUTOFF_US:
                opt_errs.append(f"{oid}: invalid supersededAt={sup_at}")
        elif is_sup is False:
            active_opts_by_bid[bid_id].append(o)
            if sup_at is not None:
                opt_errs.append(f"{oid}: active option has non-null supersededAt")
        else:
            opt_errs.append(f"{oid}: invalid isSuperseded={is_sup}")

    # Bookings index
    bkg_by_bid: Dict[str, Dict[str, Any]] = {}
    bkg_by_req: Dict[str, Dict[str, Any]] = {}
    bkg_errs: List[str] = []
    valid_bkg_statuses = set(contract["catalogs"]["raw_status_enums"]["accommodation_bookings_bookingStatus"])
    bkg_status_counts = Counter()
    class_a_missing_fulfillment_bkgs: List[str] = []
    class_a_conflicting_cancelled_req_bkgs: List[str] = []

    for bk in bookings:
        bkid = bk["id"]
        bid_id = bk.get("hotelBidId")
        req_id = bk.get("customerRequestId")
        bst = bk.get("bookingStatus")
        bkg_status_counts[bst] += 1
        if bk.get("productType") != "accommodation":
            bkg_errs.append(f"{bkid}: productType != accommodation")
        if bst not in valid_bkg_statuses:
            bkg_errs.append(f"{bkid}: invalid bookingStatus={bst}")
        if bk.get("currency") not in {"VND", "KRW"}:
            bkg_errs.append(f"{bkid}: invalid booking currency={bk.get('currency')} (must be VND|KRW)")
        if bid_id not in bid_by_id:
            bkg_errs.append(f"{bkid}: orphan hotelBidId={bid_id}")
            continue
        if req_id not in req_by_id:
            bkg_errs.append(f"{bkid}: orphan customerRequestId={req_id}")
            continue
        if bid_id in bkg_by_bid:
            bkg_errs.append(f"{bkid}: duplicate booking for hotelBidId={bid_id}")
        if req_id in bkg_by_req:
            bkg_errs.append(f"{bkid}: duplicate booking for customerRequestId={req_id}")
        bkg_by_bid[bid_id] = bk
        bkg_by_req[req_id] = bk

        parent_bid = bid_by_id[bid_id]
        parent_req = req_by_id[req_id]
        if parent_bid.get("customerRequest") != req_id:
            bkg_errs.append(f"{bkid}: customerRequestId {req_id} != bid.customerRequest {parent_bid.get('customerRequest')}")

        bk_ts = parse_iso_utc(bk.get("createdAt"))
        bid_resp_ts = parse_iso_utc(parent_bid.get("respondAt"))
        bid_exp_ts = parse_iso_utc(parent_bid.get("expiredAt"))
        if bk_ts is None or not (WINDOW_START_US <= bk_ts < CUTOFF_US):
            bkg_errs.append(f"{bkid}: booking createdAt out of bounds {bk.get('createdAt')}")
        if bid_resp_ts is None:
            bkg_errs.append(f"{bkid}: booking linked to unsubmitted bid {bid_id}")
        elif bk_ts is not None and bk_ts < bid_resp_ts:
            bkg_errs.append(f"{bkid}: booking createdAt < bid.respondAt")
        if bid_exp_ts is not None and bk_ts is not None and bk_ts > bid_exp_ts:
            bkg_errs.append(f"{bkid}: booking createdAt > bid.expiredAt")

        if bk.get("checkInDate") != parent_req.get("checkInDate") or bk.get("checkOutDate") != parent_req.get("checkOutDate"):
            bkg_errs.append(f"{bkid}: stay dates disagree with request")
        if bk.get("nights") != req_nights_map.get(req_id):
            bkg_errs.append(f"{bkid}: nights disagrees with request")
        if bk.get("totalPrice") != parent_bid.get("totalPrice") or bk.get("currency") != parent_bid.get("currency"):
            bkg_errs.append(f"{bkid}: price/currency disagrees with winning bid")

        if bk.get("fulfillmentSnapshot") is None:
            class_a_missing_fulfillment_bkgs.append(bkid)
        if parent_req.get("requestStatus") == "cancelled":
            class_a_conflicting_cancelled_req_bkgs.append(bkid)
        elif parent_req.get("requestStatus") != "completed":
            bkg_errs.append(f"{bkid}: unexpected booking on requestStatus={parent_req.get('requestStatus')}")

    # ------------------------------------------------------------------
    # 7. Hotel Bids Full Audit (Scale, Monthly Matrix, FK, Reconciliation, Class A)
    # ------------------------------------------------------------------
    valid_bid_statuses = set(contract["catalogs"]["raw_status_enums"]["hotel_bids_bidStatus"])
    months_ordered: List[str] = contract["time_contract"]["months_ordered"]
    target_by_month = {m["month"]: m for m in contract["monthly_bid_targets"]["months"]}

    bids_by_req: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    bid_req_branch_pairs: Set[Tuple[str, str]] = set()
    bid_errs: List[str] = []
    cross_dest_errs: List[str] = []
    reconcile_errs: List[str] = []
    autobid_errs: List[str] = []
    capacity_errs: List[str] = []
    timeline_be_errs: List[str] = []

    # Monthly / hotel counters
    month_country_bids: Dict[Tuple[str, str], int] = Counter()
    hotel_month_bids: Dict[Tuple[str, str], int] = Counter()
    hotel_month_submitted: Dict[Tuple[str, str], int] = Counter()
    hotel_month_accepted_booked: Dict[Tuple[str, str], int] = Counter()
    hotel_month_autobid: Dict[Tuple[str, str], int] = Counter()
    month_day_bids: Dict[str, Counter] = defaultdict(Counter)
    bid_status_counts = Counter()

    submitted_bid_ids: Set[str] = set()
    unsubmitted_bid_ids: Set[str] = set()
    comparable_submitted_bid_ids: Set[str] = set()
    valid_subsec_autobid_ids: List[str] = []

    # Class A BE detections
    class_a_resubmit_bids: List[str] = []
    class_a_usd_bids: List[str] = []
    class_a_tax_excl_bids: List[str] = []
    class_a_scope_mismatch_bids: List[str] = []
    class_a_non_comp_ota_bids: List[str] = []
    class_a_trap_rt0_bids: List[str] = []
    class_a_trap_stale_price_bids: List[str] = []
    class_a_completed_missing_bkg_bids: List[str] = []
    class_a_expired_req_accepted_bids: List[str] = []

    bid_created_us_map: Dict[str, int] = {}
    bid_respond_us_map: Dict[str, Optional[int]] = {}
    bid_superseded_us_map: Dict[str, Optional[int]] = {}

    for b in bids:
        bid_id = b["id"]
        req_id = b.get("customerRequest")
        hb_id = b.get("hotelBranch")
        st = b.get("bidStatus")
        bid_status_counts[st] += 1

        if st not in valid_bid_statuses:
            bid_errs.append(f"{bid_id}: invalid bidStatus={st}")
        if b.get("isDeleted") is not False:
            bid_errs.append(f"{bid_id}: isDeleted must be False on clean main data")
        if req_id not in req_by_id:
            bid_errs.append(f"{bid_id}: orphan customerRequest={req_id}")
            continue
        if hb_id not in branch_by_id:
            bid_errs.append(f"{bid_id}: orphan hotelBranch={hb_id}")
            continue

        pair = (req_id, hb_id)
        if pair in bid_req_branch_pairs:
            bid_errs.append(f"{bid_id}: duplicate (customerRequest, hotelBranch)={pair}")
        bid_req_branch_pairs.add(pair)
        bids_by_req[req_id].append(b)

        req = req_by_id[req_id]
        br = branch_by_id[hb_id]
        loc = req["locationCodes"]
        if br["countryCode"] != loc["stayingCountry"] or br["provinceCode"] != loc["stayingProvince"]:
            cross_dest_errs.append(f"{bid_id}: branch {br['provinceCode']} != request {loc['stayingProvince']}")

        # Timeline
        c_us = parse_iso_utc(b.get("createdAt"))
        r_us = parse_iso_utc(b.get("respondAt")) if b.get("respondAt") is not None else None
        can_us = parse_iso_utc(b.get("cancelledAt")) if b.get("cancelledAt") is not None else None
        exp_us = parse_iso_utc(b.get("expiredAt")) if b.get("expiredAt") is not None else None
        req_c_us = req_ts_map.get(req_id)

        if c_us is None or not (WINDOW_START_US <= c_us < CUTOFF_US):
            timeline_be_errs.append(f"{bid_id}: createdAt out of [window, cutoff): {b.get('createdAt')}")
            continue
        bid_created_us_map[bid_id] = c_us
        bid_respond_us_map[bid_id] = r_us
        if req_c_us is not None and c_us < req_c_us:
            timeline_be_errs.append(f"{bid_id}: bid.createdAt < request.createdAt")
        if b.get("respondAt") is not None:
            if r_us is None or r_us < c_us or r_us >= CUTOFF_US:
                timeline_be_errs.append(f"{bid_id}: respondAt invalid/out of [createdAt, cutoff): {b.get('respondAt')}")
        if b.get("cancelledAt") is not None:
            if can_us is None or can_us < c_us or can_us >= CUTOFF_US:
                timeline_be_errs.append(f"{bid_id}: cancelledAt invalid/out of [createdAt, cutoff): {b.get('cancelledAt')}")
        if st == "cancelledByHotel" and b.get("cancelledAt") is None:
            timeline_be_errs.append(f"{bid_id}: cancelledByHotel missing cancelledAt")
        if b.get("expiredAt") is not None and exp_us is None:
            timeline_be_errs.append(f"{bid_id}: invalid expiredAt {b.get('expiredAt')}")

        month_str = us_to_utc_month(c_us)
        month_country_bids[(month_str, br["countryCode"])] += 1
        hotel_month_bids[(hb_id, month_str)] += 1
        month_day_bids[month_str][us_to_utc_day(c_us)] += 1
        if b.get("isAutoBid") is True:
            hotel_month_autobid[(hb_id, month_str)] += 1

        # Matching / room-capacity eligibility check on hotel for request
        req_rt_set = set(req["roomTypes"])
        req_nights = req_nights_map[req_id]
        eligible_rcs = [
            rc
            for rc in rcs_by_branch[hb_id]
            if rc["isVisible"] is True
            and rc["stockCount"] >= 1
            and rc["minNights"] <= req_nights
            and ("anyRoom" in req_rt_set or rc["roomType"] in req_rt_set)
        ]
        if not check_capacity_possible(eligible_rcs, req["roomCount"], req["guestCount"]):
            capacity_errs.append(
                f"{bid_id}: branch {hb_id} lacks eligible visible stocked configs for req {req_id} "
                f"(rooms={req['roomCount']}, guests={req['guestCount']}, nights={req_nights}, rt={req['roomTypes']})"
            )

        # Active & superseded options
        act_opts = active_opts_by_bid.get(bid_id, [])
        sup_opts = superseded_opts_by_bid.get(bid_id, [])
        bid_opt_ids = b.get("bidRoomOptions") or []
        act_opt_id_set = {o["id"] for o in act_opts}
        if set(bid_opt_ids) != act_opt_id_set or len(bid_opt_ids) != len(act_opt_id_set):
            reconcile_errs.append(
                f"{bid_id}: bidRoomOptions {bid_opt_ids} != active bid_room_options {sorted(act_opt_id_set)}"
            )

        # Auto-Bid guardrails
        if b.get("isAutoBid") is True:
            if br["enableAutoBid"] is not True:
                autobid_errs.append(f"{bid_id}: isAutoBid=True on branch enableAutoBid=False")
            if req["guestCount"] > 8 or req["roomCount"] > 4:
                autobid_errs.append(f"{bid_id}: isAutoBid=True violates max guests/rooms ({req['guestCount']}/{req['roomCount']})")
            for o in act_opts:
                for rcid in o["roomOptions"]:
                    if rcid in rc_by_id and rc_by_id[rcid]["isAutoBidEnabled"] is not True:
                        autobid_errs.append(f"{bid_id}: Auto-Bid uses non-autobid roomConfig {rcid}")

        # Submitted vs Unsubmitted
        if r_us is not None:
            submitted_bid_ids.add(bid_id)
            hotel_month_submitted[(hb_id, month_str)] += 1
            if bid_id in bkg_by_bid and st == "accepted":
                hotel_month_accepted_booked[(hb_id, month_str)] += 1

            if len(act_opts) == 0:
                reconcile_errs.append(f"{bid_id}: submitted bid (respondAt!=null) has 0 active bid_room_options")

            # Resubmission check
            if sup_opts:
                if b.get("isAutoBid") is True:
                    reconcile_errs.append(f"{bid_id}: Auto-Bid should not have manual resubmit superseded options")
                sup_times = {parse_iso_utc(o["supersededAt"]) for o in sup_opts}
                if len(sup_times) != 1 or next(iter(sup_times)) != r_us:
                    reconcile_errs.append(f"{bid_id}: supersededAt {sup_times} != bid.respondAt {r_us}")
                else:
                    bid_superseded_us_map[bid_id] = r_us
                if not all(o.get("optionVersion") == 1 for o in sup_opts) or not all(o.get("optionVersion") == 2 for o in act_opts):
                    reconcile_errs.append(f"{bid_id}: resubmit optionVersion mismatch")
                class_a_resubmit_bids.append(bid_id)

            # responseTime check
            rt_sec = b.get("responseTime")
            expected_rt = int(round((r_us - c_us) / 1_000_000.0))
            if not isinstance(rt_sec, int) or rt_sec < 0 or abs(rt_sec - expected_rt) > 1:
                timeline_be_errs.append(f"{bid_id}: responseTime={rt_sec} vs respondAt-createdAt={expected_rt}s")
            if b.get("isAutoBid") is True and rt_sec == 0 and r_us == c_us and len(act_opts) >= 1:
                valid_subsec_autobid_ids.append(bid_id)

            # Pricing & room/night reconciliation
            pd = b.get("pricingDetails")
            if not isinstance(pd, dict):
                reconcile_errs.append(f"{bid_id}: submitted bid missing pricingDetails")
                continue

            p_basis = pd.get("priceBasis")
            b_curr = b.get("currency")
            sum_qty = sum(o["quantity"] for o in act_opts)
            sum_base = sum(o["totalPrice"] for o in act_opts)

            if b.get("totalRooms") != sum_qty:
                reconcile_errs.append(f"{bid_id}: totalRooms {b.get('totalRooms')} != sum(active qty) {sum_qty}")
            if abs((pd.get("basePrice") or 0) - sum_base) > 1e-6:
                reconcile_errs.append(f"{bid_id}: pricingDetails.basePrice {pd.get('basePrice')} != sum(active opts) {sum_base}")
            if b.get("totalPrice") != pd.get("totalPrice"):
                reconcile_errs.append(f"{bid_id}: totalPrice {b.get('totalPrice')} != pricingDetails.totalPrice {pd.get('totalPrice')}")
            if b_curr != pd.get("currency"):
                reconcile_errs.append(f"{bid_id}: bid.currency {b_curr} != pricingDetails.currency {pd.get('currency')}")

            is_non_comp_bid = False
            if b_curr == "USD" and req["currency"] in {"VND", "KRW"}:
                is_non_comp_bid = True
                class_a_usd_bids.append(bid_id)
                if st == "accepted" or bid_id in bkg_by_bid:
                    reconcile_errs.append(f"{bid_id}: non-comparable USD bid must be non-winning")
            if p_basis == "TAX_EXCLUDED":
                is_non_comp_bid = True
                class_a_tax_excl_bids.append(bid_id)
                if pd.get("vat") != 0 or pd.get("vatPrice") != 0 or abs(pd.get("totalPrice", 0) - pd.get("subTotalPrice", 0)) > 1e-6:
                    reconcile_errs.append(f"{bid_id}: TAX_EXCLUDED formula mismatch {pd}")
                if st == "accepted" or bid_id in bkg_by_bid:
                    reconcile_errs.append(f"{bid_id}: non-comparable TAX_EXCLUDED bid must be non-winning")
            elif p_basis == "ROOM_NIGHT_SCOPE_MISMATCH":
                is_non_comp_bid = True
                class_a_scope_mismatch_bids.append(bid_id)
                opt_nights_set = {o["nights"] for o in act_opts}
                if sum_qty == req["roomCount"] and opt_nights_set == {req_nights}:
                    reconcile_errs.append(f"{bid_id}: ROOM_NIGHT_SCOPE_MISMATCH actually matches roomCount and nights")
                if st == "accepted" or bid_id in bkg_by_bid:
                    reconcile_errs.append(f"{bid_id}: non-comparable ROOM_NIGHT_SCOPE_MISMATCH bid must be non-winning")
            elif p_basis == "TAX_AND_FEE_INCLUDED":
                exp_fee = round(sum_base * 0.15)
                exp_sub = sum_base + exp_fee
                exp_vat = round(exp_sub * 0.10)
                exp_tot = exp_sub + exp_vat
                if (
                    pd.get("feePercent") != 15
                    or pd.get("vat") != 10
                    or abs(pd.get("feePrice", -1) - exp_fee) > 1
                    or abs(pd.get("subTotalPrice", -1) - exp_sub) > 1
                    or abs(pd.get("vatPrice", -1) - exp_vat) > 1
                    or abs(pd.get("totalPrice", -1) - exp_tot) > 1
                ):
                    reconcile_errs.append(f"{bid_id}: 15% fee + 10% VAT formula mismatch {pd} vs exp_tot={exp_tot}")
                if sum_qty != req["roomCount"]:
                    reconcile_errs.append(f"{bid_id}: comparable bid totalRooms {sum_qty} != req.roomCount {req['roomCount']}")
                if any(o["nights"] != req_nights for o in act_opts):
                    reconcile_errs.append(f"{bid_id}: comparable bid option nights != req_nights {req_nights}")
                # Check allocated room capacity >= guestCount
                alloc_cap = sum(
                    o["quantity"] * max(rc_by_id[rcid]["maxGuestPerRoom"] for rcid in o["roomOptions"] if rcid in rc_by_id)
                    for o in act_opts
                )
                if alloc_cap < req["guestCount"]:
                    capacity_errs.append(f"{bid_id}: allocated option capacity {alloc_cap} < req.guestCount {req['guestCount']}")
            else:
                reconcile_errs.append(f"{bid_id}: unknown priceBasis={p_basis}")

            if not is_non_comp_bid and b_curr == req["currency"] and p_basis == "TAX_AND_FEE_INCLUDED":
                comparable_submitted_bid_ids.add(bid_id)

            # OTA non-comparable check
            ota = b.get("pricingCompareOTAs")
            if isinstance(ota, dict) and ota.get("comparable") is False:
                class_a_non_comp_ota_bids.append(bid_id)

            # Award evidence checks
            if st == "accepted" and req["requestStatus"] == "completed" and bid_id not in bkg_by_bid:
                class_a_completed_missing_bkg_bids.append(bid_id)
            elif st == "accepted" and req["requestStatus"] == "expired" and bid_id not in bkg_by_bid:
                class_a_expired_req_accepted_bids.append(bid_id)
        else:
            unsubmitted_bid_ids.add(bid_id)
            if len(act_opts) > 0 or len(sup_opts) > 0 or len(bid_opt_ids) > 0:
                reconcile_errs.append(f"{bid_id}: unsubmitted bid has bid_room_options")
            if b.get("totalRooms") is not None or b.get("pricingDetails") is not None:
                reconcile_errs.append(f"{bid_id}: unsubmitted bid has non-null totalRooms/pricingDetails")
            if st == "accepted":
                reconcile_errs.append(f"{bid_id}: unsubmitted bid cannot have bidStatus=accepted")

            rt_val = b.get("responseTime")
            tp_val = b.get("totalPrice")
            if rt_val == 0 and tp_val is None:
                class_a_trap_rt0_bids.append(bid_id)
            elif tp_val is not None and tp_val > 0 and st == "rejected":
                class_a_trap_stale_price_bids.append(bid_id)
            elif rt_val is not None or tp_val is not None:
                reconcile_errs.append(
                    f"{bid_id}: unsubmitted bid has unexpected responseTime={rt_val} or totalPrice={tp_val}"
                )

    # Verify no-match requests have 0 bids & 0 bookings; open requests have 0 bookings & pending/waiting bids
    req_bid_link_errs: List[str] = []
    bids_per_req_dist = Counter()
    for r in requests:
        rid = r["id"]
        rbids = bids_by_req.get(rid, [])
        bids_per_req_dist[len(rbids)] += 1
        if r["requestStatus"] == "cancelledNoMatchedHotel":
            if len(rbids) != 0 or rid in bkg_by_req:
                req_bid_link_errs.append(f"{rid}: cancelledNoMatchedHotel has {len(rbids)} bids or booking")
        else:
            pool_sz = expected_geo[r["locationCodes"]["stayingProvince"]]
            if len(rbids) == 0 or len(rbids) > pool_sz:
                req_bid_link_errs.append(f"{rid}: non-nomatch request has {len(rbids)} bids (pool={pool_sz})")
        if r["requestStatus"] == "open":
            if rid in bkg_by_req:
                req_bid_link_errs.append(f"{rid}: open request has booking")
            bad_open_st = [b["bidStatus"] for b in rbids if b["bidStatus"] not in {"pending", "waiting"}]
            if bad_open_st:
                req_bid_link_errs.append(f"{rid}: open request has non pending/waiting bids {bad_open_st}")

    # Monthly / hotel / non-uniformity checks
    actual_total_bids = len(bids)
    actual_vn_bids = sum(v for (m, cc), v in month_country_bids.items() if cc == "VN")
    actual_kr_bids = sum(v for (m, cc), v in month_country_bids.items() if cc == "KR")
    month_deltas: Dict[str, Dict[str, int]] = {}
    outside_months = [m for (m, _) in month_country_bids if m not in target_by_month]
    exact_matrix_match = True
    for m in months_ordered:
        tgt = target_by_month[m]
        avn = month_country_bids[(m, "VN")]
        akr = month_country_bids[(m, "KR")]
        atot = avn + akr
        dvn, dkr, dtot = avn - tgt["vn"], akr - tgt["kr"], atot - tgt["total"]
        if dvn != 0 or dkr != 0:
            exact_matrix_match = False
        month_deltas[m] = {
            "target_vn": tgt["vn"],
            "actual_vn": avn,
            "delta_vn": dvn,
            "target_kr": tgt["kr"],
            "actual_kr": akr,
            "delta_kr": dkr,
            "target_total": tgt["total"],
            "actual_total": atot,
            "delta_total": dtot,
        }

    zero_hotel_months = [
        f"{hb_id}:{m}"
        for hb_id in branch_by_id
        for m in months_ordered
        if hotel_month_bids[(hb_id, m)] == 0
    ]

    # Non-uniformity across hotels & days
    hotel_totals = [sum(hotel_month_bids[(hb_id, m)] for m in months_ordered) for hb_id in branch_by_id]
    hotel_cv = statistics.stdev(hotel_totals) / statistics.mean(hotel_totals) if len(hotel_totals) > 1 else 0.0
    day_cvs = []
    for m in months_ordered:
        vals = list(month_day_bids[m].values())
        if len(vals) > 1 and statistics.mean(vals) > 0:
            day_cvs.append(statistics.stdev(vals) / statistics.mean(vals))
    min_day_cv = min(day_cvs) if day_cvs else 0.0

    # Bids per request non-uniformity (prove NOT forced 3/request)
    share_3_bids = bids_per_req_dist[3] / max(1, len(requests) - len(nomatch_req_ids))
    non_forced_3 = share_3_bids < 0.75 and bids_per_req_dist[1] >= 100 and bids_per_req_dist[2] >= 100 and bids_per_req_dist[4] >= 100

    # Submitted ratio
    submitted_ratio = len(submitted_bid_ids) / max(1, len(bids))

    audit.record(
        "BE-SCALE-03",
        "Scale & Targets",
        "Exact 15-month UTC matrix (2025-09..2026-11), every hotel active in all 15 months (300/300 cells), 34,800 target check",
        len(outside_months) == 0
        and len(zero_hotel_months) == 0
        and actual_total_bids == 34800
        and actual_vn_bids == 17100
        and actual_kr_bids == 17700
        and exact_matrix_match,
        {
            "actual_total": actual_total_bids,
            "actual_vn": actual_vn_bids,
            "actual_kr": actual_kr_bids,
            "exact_matrix_match": exact_matrix_match,
            "zero_hotel_months": len(zero_hotel_months),
            "outside_months": outside_months,
        },
        samples=zero_hotel_months,
        owner="@be-builder",
    )
    audit.record(
        "BE-SCALE-04",
        "Scale & Targets",
        "Non-uniform distribution across hotels & days, natural bids/request (NOT forced 3/req), submitted share ~75-85%, all 6 bidStatuses",
        hotel_cv >= 0.08
        and min_day_cv >= 0.08
        and non_forced_3
        and (0.75 <= submitted_ratio <= 0.85)
        and set(bid_status_counts.keys()) == valid_bid_statuses,
        {
            "hotel_volume_cv": round(hotel_cv, 4),
            "min_monthly_day_cv": round(min_day_cv, 4),
            "bids_per_request_dist": dict(sorted(bids_per_req_dist.items())),
            "share_3_bids_among_matched": round(share_3_bids, 4),
            "submitted_ratio": round(submitted_ratio, 4),
            "submitted_count": len(submitted_bid_ids),
            "unsubmitted_count": len(unsubmitted_bid_ids),
            "bid_status_counts": dict(bid_status_counts),
        },
        owner="@be-builder",
    )
    audit.record(
        "BE-FK-01",
        "PK/FK Integrity",
        "Zero orphan FKs, zero duplicate (request, branch), zero cross-country/destination bids, valid booking & option FKs",
        len(bid_errs) == 0
        and len(cross_dest_errs) == 0
        and len(opt_errs) == 0
        and len(bkg_errs) == 0
        and len(req_bid_link_errs) == 0,
        {
            "bid_errs": len(bid_errs),
            "cross_dest_errs": len(cross_dest_errs),
            "opt_errs": len(opt_errs),
            "bkg_errs": len(bkg_errs),
            "req_bid_link_errs": len(req_bid_link_errs),
        },
        samples=(bid_errs + cross_dest_errs + opt_errs + bkg_errs + req_bid_link_errs)[:10],
        owner="@be-builder",
    )
    audit.record(
        "BE-LOGIC-01",
        "Logical Integrity",
        "Active option qty/price reconciles with parent hotel_bids, room-capacity passes, Auto-Bid guardrails hold, all 3 bookingStatuses present",
        len(reconcile_errs) == 0
        and len(capacity_errs) == 0
        and len(autobid_errs) == 0
        and set(bkg_status_counts.keys()) == valid_bkg_statuses,
        {
            "reconcile_errs": len(reconcile_errs),
            "capacity_errs": len(capacity_errs),
            "autobid_errs": len(autobid_errs),
            "booking_status_counts": dict(bkg_status_counts),
            "total_bookings": len(bookings),
        },
        samples=(reconcile_errs + capacity_errs + autobid_errs)[:10],
        owner="@be-builder",
    )
    audit.record(
        "BE-TIME-01",
        "Timeline & Cutoff",
        "All clean BE timestamps strictly in [2025-09-01T00:00:00Z, 2026-12-01T00:00:00Z) with coherent lifecycle ordering",
        len(timeline_be_errs) == 0,
        {"error_count": len(timeline_be_errs)},
        samples=timeline_be_errs,
        owner="@be-builder",
    )

    # BE-CAUSAL-01: Zero peer bids submitted (respondAt) AFTER winning_booking.createdAt on awarded requests
    be_causal_errs: List[str] = []
    be_causal_count = 0
    for rid, bk in bkg_by_req.items():
        if req_by_id[rid]["requestStatus"] != "completed":
            continue
        bk_us = parse_iso_utc(bk["createdAt"])
        if bk_us is None:
            continue
        for b in bids_by_req.get(rid, []):
            r_us = bid_respond_us_map.get(b["id"])
            if r_us is not None and r_us > bk_us:
                be_causal_count += 1
                if len(be_causal_errs) < 20:
                    be_causal_errs.append(
                        f"{rid}:{b['id']} respondAt={b['respondAt']} > booking.createdAt={bk['createdAt']}"
                    )
    audit.record(
        "BE-CAUSAL-01",
        "Causal Lifecycle",
        "Zero peer bids submitted (respondAt) after winning_booking.createdAt on awarded requests",
        be_causal_count == 0,
        {"late_peer_respond_count": be_causal_count},
        samples=be_causal_errs,
        owner="@be-builder",
    )

    # Request-level outcome mix sanity check (reference targets ~65% / ~34% / ~1%)
    completed_reqs = req_status_counts["completed"]
    ended_no_winner_reqs = (
        req_status_counts["cancelled"]
        + req_status_counts["expired"]
        + req_status_counts["cancelledNoMatchedHotel"]
    )
    open_reqs = req_status_counts["open"]
    n_reqs = max(1, len(requests))
    audit.record(
        "BE-OUTCOME-01",
        "Scale & Diversity",
        "Request scenario reference shares realistic (~65% winner, ~34% ended no-winner, ~1% still open near cutoff)",
        0.55 <= completed_reqs / n_reqs <= 0.75
        and 0.24 <= ended_no_winner_reqs / n_reqs <= 0.44
        and 0.004 <= open_reqs / n_reqs <= 0.025,
        {
            "completed_share": round(completed_reqs / n_reqs, 4),
            "ended_no_winner_share": round(ended_no_winner_reqs / n_reqs, 4),
            "open_share": round(open_reqs / n_reqs, 4),
            "counts": {
                "completed": completed_reqs,
                "ended_no_winner": ended_no_winner_reqs,
                "open": open_reqs,
            },
        },
        owner="@be-builder",
    )

    # ------------------------------------------------------------------
    # 8. Class A BE Verification + Class B BE Fault Proof
    # ------------------------------------------------------------------
    audit.record(
        "CLASSA-BE-01",
        "Class A & B Quality Cases",
        "All Class A BE special cases present & valid (resubmits>=24, 3-axis non-comparable 12/12/12 + 24 OTA, missing/conflicting award 15/10/5/5, traps 15/15 + valid sub-sec Auto-Bids)",
        len(class_a_resubmit_bids) >= 24
        and len(class_a_usd_bids) >= 12
        and len(class_a_tax_excl_bids) >= 12
        and len(class_a_scope_mismatch_bids) >= 12
        and len(class_a_non_comp_ota_bids) >= 24
        and len(class_a_completed_missing_bkg_bids) >= 15
        and len(class_a_missing_fulfillment_bkgs) >= 10
        and len(class_a_conflicting_cancelled_req_bkgs) >= 5
        and len(class_a_expired_req_accepted_bids) >= 5
        and len(class_a_trap_rt0_bids) >= 15
        and len(class_a_trap_stale_price_bids) >= 15
        and len(valid_subsec_autobid_ids) >= 30,
        {
            "historical_room_option_bids": len(class_a_resubmit_bids),
            "non_comp_usd": len(class_a_usd_bids),
            "non_comp_tax_excluded": len(class_a_tax_excl_bids),
            "non_comp_room_night_scope": len(class_a_scope_mismatch_bids),
            "non_comp_ota_bids": len(class_a_non_comp_ota_bids),
            "missing_booking_on_completed_accepted": len(class_a_completed_missing_bkg_bids),
            "missing_fulfillment_snapshot_bookings": len(class_a_missing_fulfillment_bkgs),
            "conflicting_cancelled_req_with_booking": len(class_a_conflicting_cancelled_req_bkgs),
            "conflicting_expired_req_with_accepted_bid": len(class_a_expired_req_accepted_bids),
            "trap_unsubmitted_rt0": len(class_a_trap_rt0_bids),
            "trap_unsubmitted_rejected_stale_price": len(class_a_trap_stale_price_bids),
            "valid_subsec_responseTime_0_autobids": len(valid_subsec_autobid_ids),
        },
        owner="@be-builder",
    )

    # Verify Class B BE reserved IDs (21 reserved IDs) actively trigger their exact fault class
    class_b_be_errs: List[str] = []
    class_b_registry_rows: List[Dict[str, Any]] = []

    qt_req_by_id: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in qt_reqs:
        qt_req_by_id[str(r.get("id", ""))].append(r)
    qt_bid_by_id: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for b in qt_bids:
        qt_bid_by_id[str(b.get("id", ""))].append(b)
    qt_bkg_by_id: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for bk in qt_bkgs:
        qt_bkg_by_id[str(bk.get("id", ""))].append(bk)

    class_b_specs = contract["intentional_quality_test_case_registry"]["class_b_isolated_quality_test_files"]["cases"]
    be_class_b_count = 0
    for spec in class_b_specs:
        ctype = spec["case_type"]
        if not ctype.endswith("_be") and ctype != "duplicate_bid_id":
            continue
        for rid in spec["reserved_ids"]:
            be_class_b_count += 1
            triggered = False
            reason = ""
            file_rel = ""
            if ctype == "duplicate_bid_id":
                file_rel = "quality_test_cases/qt_hotel_bids.jsonl"
                recs = qt_bid_by_id.get(rid, [])
                triggered = len(recs) == 2
                reason = f"appears {len(recs)}x in qt_hotel_bids.jsonl (expected 2x duplicate PK)"
            elif ctype == "missing_required_field_be":
                if rid.startswith("req_qt_"):
                    file_rel = "quality_test_cases/qt_customer_requests.jsonl"
                    recs = qt_req_by_id.get(rid, [])
                    req_fields = ("checkInDate", "checkOutDate", "currency", "requestStatus", "createdAt", "roomCount", "guestCount")
                    missing_f = [f for f in req_fields if recs and recs[0].get(f) is None]
                    triggered = len(recs) == 1 and len(missing_f) >= 1
                    reason = f"missing/null required fields={missing_f}"
                elif rid.startswith("bid_qt_"):
                    file_rel = "quality_test_cases/qt_hotel_bids.jsonl"
                    recs = qt_bid_by_id.get(rid, [])
                    req_fields = ("customerRequest", "hotelBranch", "bidStatus", "createdAt")
                    missing_f = [f for f in req_fields if recs and recs[0].get(f) is None]
                    triggered = len(recs) == 1 and len(missing_f) >= 1
                    reason = f"missing/null required fields={missing_f}"
                elif rid.startswith("bkg_qt_"):
                    file_rel = "quality_test_cases/qt_accommodation_bookings.jsonl"
                    recs = qt_bkg_by_id.get(rid, [])
                    req_fields = ("hotelBidId", "customerRequestId", "bookingStatus", "productType", "createdAt", "currency")
                    missing_f = [f for f in req_fields if recs and recs[0].get(f) is None]
                    triggered = len(recs) == 1 and len(missing_f) >= 1
                    reason = f"missing/null required fields={missing_f}"
            elif ctype == "orphan_bid_be":
                file_rel = "quality_test_cases/qt_hotel_bids.jsonl"
                recs = qt_bid_by_id.get(rid, [])
                if len(recs) == 1:
                    rec = recs[0]
                    orphan_req = rec.get("customerRequest") not in req_by_id
                    orphan_hb = rec.get("hotelBranch") not in branch_by_id
                    triggered = orphan_req or orphan_hb
                    reason = f"orphan_req={orphan_req} ({rec.get('customerRequest')}), orphan_branch={orphan_hb} ({rec.get('hotelBranch')})"
            elif ctype == "request_mismatch_be":
                file_rel = "quality_test_cases/qt_accommodation_bookings.jsonl"
                recs = qt_bkg_by_id.get(rid, [])
                if len(recs) == 1:
                    rec = recs[0]
                    hb_ref = rec.get("hotelBidId")
                    rq_ref = rec.get("customerRequestId")
                    if hb_ref in bid_by_id and rq_ref in req_by_id:
                        actual_req = bid_by_id[hb_ref]["customerRequest"]
                        triggered = rq_ref != actual_req
                        reason = f"booking.customerRequestId={rq_ref} != bid.customerRequest={actual_req}"
            elif ctype == "post_cutoff_event_be":
                if rid.startswith("req_qt_"):
                    file_rel = "quality_test_cases/qt_customer_requests.jsonl"
                    recs = qt_req_by_id.get(rid, [])
                    ts = parse_iso_utc(recs[0].get("createdAt")) if recs else None
                    triggered = len(recs) == 1 and ts is not None and ts >= CUTOFF_US
                    reason = f"createdAt={recs[0].get('createdAt') if recs else None} >= 2026-12-01T00:00:00Z"
                elif rid.startswith("bid_qt_"):
                    file_rel = "quality_test_cases/qt_hotel_bids.jsonl"
                    recs = qt_bid_by_id.get(rid, [])
                    c_ts = parse_iso_utc(recs[0].get("createdAt")) if recs else None
                    r_ts = parse_iso_utc(recs[0].get("respondAt")) if recs else None
                    triggered = len(recs) == 1 and (
                        (c_ts is not None and c_ts >= CUTOFF_US) or (r_ts is not None and r_ts >= CUTOFF_US)
                    )
                    reason = f"createdAt={recs[0].get('createdAt') if recs else None}, respondAt={recs[0].get('respondAt') if recs else None} >= cutoff"
                elif rid.startswith("bkg_qt_"):
                    file_rel = "quality_test_cases/qt_accommodation_bookings.jsonl"
                    recs = qt_bkg_by_id.get(rid, [])
                    ts = parse_iso_utc(recs[0].get("createdAt")) if recs else None
                    triggered = len(recs) == 1 and ts is not None and ts >= CUTOFF_US
                    reason = f"createdAt={recs[0].get('createdAt') if recs else None} >= cutoff"

            if not triggered:
                class_b_be_errs.append(f"{ctype}:{rid} did not trigger expected fault ({reason})")
            class_b_registry_rows.append(
                {
                    "quality_class": "Class_B_Isolated_Fault",
                    "case_type": ctype,
                    "classification": spec["classification"],
                    "is_error": "true",
                    "record_id": rid,
                    "source_file": file_rel,
                    "verified_trigger": "PASS" if triggered else "FAIL",
                    "reason": reason,
                }
            )

    audit.record(
        "CLASSB-BE-01",
        "Class A & B Quality Cases",
        "All 21 isolated Class B BE *_qt_* records exist and actively trigger their exact expected fault class",
        len(class_b_be_errs) == 0 and be_class_b_count == 21,
        {"verified_count": be_class_b_count - len(class_b_be_errs), "expected_count": 21},
        samples=class_b_be_errs,
        owner="@be-builder",
    )

    # ------------------------------------------------------------------
    # 9. Section 4 BE Counter-Examples (evaluated even in --be-only mode)
    # ------------------------------------------------------------------
    quotas = contract["section4_counter_example_quotas"]
    s4_counts: Dict[str, int] = defaultdict(int)
    s4_examples: Dict[str, List[Dict[str, str]]] = defaultdict(list)

    def add_ex(key: str, req_id: str, bid_id: str = "", event_uid: str = "", note: str = "") -> None:
        if len(s4_examples[key]) < 5:
            s4_examples[key].append(
                {
                    "scenario_key": key,
                    "request_id": req_id,
                    "bid_id": bid_id,
                    "event_uid": event_uid,
                    "note": note,
                }
            )

    # Evaluate request-level & bid-level BE counter-examples
    confirmed_winner_bid_ids: Set[str] = set()
    for req_id, rbids in bids_by_req.items():
        req = req_by_id[req_id]
        bkg = bkg_by_req.get(req_id)
        winner_bid = None
        if req["requestStatus"] == "completed" and bkg is not None:
            wb = bid_by_id.get(bkg["hotelBidId"])
            if wb and wb["bidStatus"] == "accepted":
                winner_bid = wb
                confirmed_winner_bid_ids.add(wb["id"])

        submitted_in_req = [b for b in rbids if b["id"] in submitted_bid_ids]
        comp_in_req = [b for b in rbids if b["id"] in comparable_submitted_bid_ids]

        # Single offer / competition BE scenarios
        if winner_bid is not None and len(submitted_in_req) == 1:
            s4_counts["single_offer_wins"] += 1
            add_ex("single_offer_wins", req_id, winner_bid["id"], note="Single submitted offer won booking")
        elif req["requestStatus"] in {"cancelled", "expired"} and bkg is None:
            if len(submitted_in_req) == 1:
                s4_counts["single_offer_no_winner"] += 1
                add_ex("single_offer_no_winner", req_id, submitted_in_req[0]["id"], note=f"Single offer ended {req['requestStatus']}")
            elif len(submitted_in_req) == 0:
                s4_counts["ended_request_zero_submitted_offers"] += 1
                add_ex("ended_request_zero_submitted_offers", req_id, rbids[0]["id"], note=f"Eligible bids={len(rbids)}, 0 submitted")

        # Price & matching comparable counter-examples
        if winner_bid is not None and winner_bid["id"] in comparable_submitted_bid_ids and len(comp_in_req) >= 2:
            prices = [b["totalPrice"] for b in comp_in_req]
            min_p = min(prices)
            w_price = winner_bid["totalPrice"]
            w_match = winner_bid.get("matchScore") or 0

            if w_price == min_p:
                s4_counts["low_price_wins"] += 1
                add_ex("low_price_wins", req_id, winner_bid["id"], note=f"Winner price={w_price} == min({prices})")
            else:
                s4_counts["high_price_wins"] += 1
                s4_counts["winner_not_cheapest_in_multi_offer"] += 1
                add_ex("high_price_wins", req_id, winner_bid["id"], note=f"Winner price={w_price} > min={min_p}")
                add_ex("winner_not_cheapest_in_multi_offer", req_id, winner_bid["id"], note=f"Winner={w_price} vs min={min_p}")

            if w_match >= 85:
                s4_counts["high_match_wins"] += 1
                add_ex("high_match_wins", req_id, winner_bid["id"], note=f"Winner matchScore={w_match}")

            for b in comp_in_req:
                if b["id"] == winner_bid["id"]:
                    continue
                if b["totalPrice"] == min_p and b["totalPrice"] < w_price:
                    s4_counts["low_price_loses"] += 1
                    add_ex("low_price_loses", req_id, b["id"], note=f"Loser price={b['totalPrice']} < winner={w_price}")
                if (b.get("matchScore") or 0) >= 85:
                    s4_counts["high_match_loses"] += 1
                    add_ex("high_match_loses", req_id, b["id"], note=f"Loser matchScore={b.get('matchScore')} vs winner={w_match}")
                if len(comp_in_req) >= 3 and b["totalPrice"] > w_price:
                    other_prices = [p["totalPrice"] for p in comp_in_req if p["id"] != b["id"]]
                    peer_med = statistics.median(other_prices)
                    if b["totalPrice"] < peer_med:
                        s4_counts["current_above_winner_below_peer_median"] += 1
                        add_ex(
                            "current_above_winner_below_peer_median",
                            req_id,
                            b["id"],
                            note=f"Current={b['totalPrice']} > winner={w_price} and < peer_median={peer_med}",
                        )

        # Response time counter-examples
        if winner_bid is not None:
            wrt = winner_bid.get("responseTime")
            if wrt is not None and wrt <= 180:
                s4_counts["fast_response_wins"] += 1
                add_ex("fast_response_wins", req_id, winner_bid["id"], note=f"responseTime={wrt}s")
            elif wrt is not None and wrt >= 721:
                s4_counts["slow_response_wins"] += 1
                add_ex("slow_response_wins", req_id, winner_bid["id"], note=f"Slow Manual winner responseTime={wrt}s")
            for b in submitted_in_req:
                if b["id"] != winner_bid["id"] and (b.get("responseTime") or 999999) <= 180:
                    s4_counts["fast_response_loses"] += 1
                    add_ex("fast_response_loses", req_id, b["id"], note=f"Fast loser responseTime={b.get('responseTime')}s")

    s4_counts["no_match_requests"] = len(nomatch_req_ids)
    for rid in sorted(nomatch_req_ids)[:5]:
        add_ex("no_match_requests", rid, note="cancelledNoMatchedHotel with 0 bids, 0 bookings")

    for b in bids:
        bid_id = b["id"]
        req_id = b["customerRequest"]
        if bid_id in unsubmitted_bid_ids and b["bidStatus"] == "rejected":
            s4_counts["unsubmitted_raw_rejected"] += 1
            add_ex("unsubmitted_raw_rejected", req_id, bid_id, note="Unsubmitted opportunity with raw bidStatus=rejected")
        if bid_id in submitted_bid_ids and b["bidStatus"] == "expired":
            s4_counts["expired_before_award"] += 1
            add_ex("expired_before_award", req_id, bid_id, note="Submitted offer expired before award")
        if b["bidStatus"] == "cancelledByHotel":
            s4_counts["cancelled_by_hotel_before_award"] += 1
            add_ex("cancelled_by_hotel_before_award", req_id, bid_id, note="Bid withdrawn cancelledByHotel before award")

    s4_counts["manual_bid_resubmit_option_replaced"] = len(class_a_resubmit_bids)
    for bid_id in class_a_resubmit_bids[:5]:
        add_ex(
            "manual_bid_resubmit_option_replaced",
            bid_by_id[bid_id]["customerRequest"],
            bid_id,
            note="Manual resubmit updating respondAt & replacing v1->v2 option on same bid id",
        )

    be_s4_floors = {
        "low_price_wins": quotas["price_and_matching"]["low_price_wins_min"],
        "low_price_loses": quotas["price_and_matching"]["low_price_loses_min"],
        "high_price_wins": quotas["price_and_matching"]["high_price_wins_min"],
        "high_match_wins": quotas["price_and_matching"]["high_match_wins_min"],
        "high_match_loses": quotas["price_and_matching"]["high_match_loses_min"],
        "current_above_winner_below_peer_median": quotas["price_and_matching"]["current_above_winner_below_peer_median_min"],
        "fast_response_wins": quotas["response_and_availability"]["fast_response_wins_min"],
        "fast_response_loses": quotas["response_and_availability"]["fast_response_loses_min"],
        "slow_response_wins": quotas["response_and_availability"]["slow_response_wins_min"],
        "unsubmitted_raw_rejected": quotas["response_and_availability"]["unsubmitted_raw_rejected_min"],
        "expired_before_award": quotas["response_and_availability"]["expired_before_award_min"],
        "cancelled_by_hotel_before_award": quotas["response_and_availability"]["cancelled_by_hotel_before_award_min"],
        "manual_bid_resubmit_option_replaced": quotas["response_and_availability"]["manual_bid_resubmit_option_replaced_min"],
        "single_offer_wins": quotas["competition_and_no_winner"]["single_offer_wins_min"],
        "single_offer_no_winner": quotas["competition_and_no_winner"]["single_offer_no_winner_min"],
        "ended_request_zero_submitted_offers": quotas["competition_and_no_winner"]["ended_request_zero_submitted_offers_min"],
        "no_match_requests": quotas["competition_and_no_winner"]["no_match_requests_min"],
        "winner_not_cheapest_in_multi_offer": quotas["competition_and_no_winner"]["winner_not_cheapest_in_multi_offer_min"],
    }
    be_s4_failures = [
        f"{k}: actual={s4_counts[k]} < floor={floor}"
        for k, floor in be_s4_floors.items()
        if s4_counts[k] < floor
    ]
    audit.record(
        "SEC4-BE-01",
        "Section 4 Counter-Examples",
        "All 18 BE Section 4 counter-example floors satisfied",
        len(be_s4_failures) == 0,
        {k: {"actual": s4_counts[k], "floor": floor} for k, floor in be_s4_floors.items()},
        samples=be_s4_failures,
        owner="@be-builder",
    )

    # Hotel trajectory & holiday direction empirical check (strictly raw count comparison, NOT STEP 04 KPI)
    holiday_months_vn = {m["month"] for m in contract["monthly_bid_targets"]["months"] if m["is_holiday_vn"]}
    holiday_months_kr = {m["month"] for m in contract["monthly_bid_targets"]["months"] if m["is_holiday_kr"]}
    early_months = months_ordered[:5]
    late_months = months_ordered[-5:]
    growing_emp = 0
    declining_emp = 0
    stable_emp = 0
    hol_up_emp = 0
    hol_down_emp = 0
    for hb_id, br in branch_by_id.items():
        cc = br["countryCode"]
        early_share = sum(
            hotel_month_bids[(hb_id, m)] / max(1, month_country_bids[(m, cc)])
            for m in early_months
        ) / len(early_months)
        late_share = sum(
            hotel_month_bids[(hb_id, m)] / max(1, month_country_bids[(m, cc)])
            for m in late_months
        ) / len(late_months)
        ratio = late_share / max(1e-9, early_share)
        if ratio >= 1.15:
            growing_emp += 1
        elif ratio <= 0.85:
            declining_emp += 1
        else:
            stable_emp += 1
        hset = holiday_months_vn if cc == "VN" else holiday_months_kr
        h_sub = sum(hotel_month_submitted[(hb_id, m)] for m in months_ordered if m in hset)
        h_acc = sum(hotel_month_accepted_booked[(hb_id, m)] for m in months_ordered if m in hset)
        n_sub = sum(hotel_month_submitted[(hb_id, m)] for m in months_ordered if m not in hset)
        n_acc = sum(hotel_month_accepted_booked[(hb_id, m)] for m in months_ordered if m not in hset)
        if (h_acc / max(1, h_sub)) > (n_acc / max(1, n_sub)):
            hol_up_emp += 1
        else:
            hol_down_emp += 1

    audit.record(
        "SEC4-BE-02",
        "Section 4 Counter-Examples",
        "Hotel volume trajectories (growing/declining/stable) AND Holiday award-rate split (both up and down cohorts present)",
        growing_emp >= 4 and declining_emp >= 4 and stable_emp >= 3 and hol_up_emp >= 5 and hol_down_emp >= 5,
        {
            "empirical_volume_growing": growing_emp,
            "empirical_volume_declining": declining_emp,
            "empirical_volume_stable": stable_emp,
            "empirical_holiday_up_hotels": hol_up_emp,
            "empirical_holiday_down_hotels": hol_down_emp,
        },
        owner="@be-builder",
    )

    if be_only:
        audit.metrics = {
            "mode": "be_only",
            "elapsed_sec": round(time.time() - t0, 2),
            "entity_counts": {
                "hotel_branches": len(branches),
                "hotel_room_configs": len(room_configs),
                "customer_requests": len(requests),
                "hotel_bids": len(bids),
                "bid_room_options": len(bid_options),
                "accommodation_bookings": len(bookings),
            },
            "month_deltas": month_deltas,
        }
        return audit, {}

    # ------------------------------------------------------------------
    # 10. Load & Audit D03 Observation Windows + GA4 Raw Events (JSONL + CSV)
    # ------------------------------------------------------------------
    obs_reqs = read_jsonl(resolve_repo_path(d03_files["observation_windows_requests"]))
    obs_bids = read_jsonl(resolve_repo_path(d03_files["observation_windows_bids"]))
    ga4_manifest_path = resolve_repo_path(d03_files["manifest"])
    ga4_manifest = json.loads(ga4_manifest_path.read_text(encoding="utf-8")) if ga4_manifest_path.exists() else {}

    obs_req_by_id: Dict[str, Dict[str, Any]] = {}
    obs_bid_by_id: Dict[str, Dict[str, Any]] = {}
    obs_errs: List[str] = []
    cov_counts_submitted = Counter()
    cov_counts_all = Counter()

    for orow in obs_reqs:
        rid = orow.get("requestId")
        if not rid or rid in obs_req_by_id:
            obs_errs.append(f"obs_req dup/missing requestId={rid}")
        else:
            obs_req_by_id[rid] = orow
        asof_us = parse_iso_utc(orow.get("asOf"))
        if asof_us is None or asof_us > CUTOFF_US:
            obs_errs.append(f"obs_req {rid}: asOf > cutoff or invalid ({orow.get('asOf')})")
        if not isinstance(orow.get("sourceComplete"), bool):
            obs_errs.append(f"obs_req {rid}: sourceComplete not bool")

    for ob in obs_bids:
        bid_id = ob.get("bidId")
        rid = ob.get("requestId")
        if not bid_id or bid_id in obs_bid_by_id:
            obs_errs.append(f"obs_bid dup/missing bidId={bid_id}")
        else:
            obs_bid_by_id[bid_id] = ob
        asof_us = parse_iso_utc(ob.get("asOf"))
        if asof_us is None or asof_us > CUTOFF_US:
            obs_errs.append(f"obs_bid {bid_id}: asOf > cutoff or invalid ({ob.get('asOf')})")
        cov = ob.get("coverage")
        mev = ob.get("measuredEvents")
        cov_counts_all[cov] += 1
        if bid_id not in bid_by_id:
            obs_errs.append(f"obs_bid orphan bidId={bid_id}")
            continue
        if rid != bid_by_id[bid_id]["customerRequest"]:
            obs_errs.append(f"obs_bid {bid_id}: requestId {rid} != bid.customerRequest")
        if bid_id in unsubmitted_bid_ids:
            if cov != "NOT_APPLICABLE" or mev != []:
                obs_errs.append(f"obs_bid {bid_id}: unsubmitted bid must be NOT_APPLICABLE with []")
        else:
            cov_counts_submitted[cov] += 1
            if cov == "FULL" and mev != ["ALL_13"]:
                obs_errs.append(f"obs_bid {bid_id}: FULL must have measuredEvents=['ALL_13']")
            elif cov == "UNKNOWN" and mev != []:
                obs_errs.append(f"obs_bid {bid_id}: UNKNOWN must have measuredEvents=[]")
            elif cov == "PARTIAL":
                if not isinstance(mev, list) or len(mev) == 0 or "ALL_13" in mev:
                    obs_errs.append(f"obs_bid {bid_id}: PARTIAL invalid measuredEvents={mev}")
            elif cov not in {"FULL", "UNKNOWN", "PARTIAL"}:
                obs_errs.append(f"obs_bid {bid_id}: submitted bid invalid coverage={cov}")

    # Exact 1:1 coverage & sourceComplete check
    if set(obs_req_by_id.keys()) != set(req_by_id.keys()):
        obs_errs.append(f"obs_req set size {len(obs_req_by_id)} != requests {len(req_by_id)}")
    if set(obs_bid_by_id.keys()) != set(bid_by_id.keys()):
        obs_errs.append(f"obs_bid set size {len(obs_bid_by_id)} != bids {len(bid_by_id)}")

    for rid, r in req_by_id.items():
        orow = obs_req_by_id.get(rid)
        if not orow:
            continue
        rbids = bids_by_req.get(rid, [])
        has_incomplete_sub = any(
            b["id"] in submitted_bid_ids
            and obs_bid_by_id.get(b["id"], {}).get("coverage") in {"UNKNOWN", "PARTIAL"}
            for b in rbids
        )
        expected_sc = not (r["requestStatus"] == "open" or has_incomplete_sub)
        if orow.get("sourceComplete") != expected_sc:
            if len(obs_errs) < 30:
                obs_errs.append(
                    f"obs_req {rid}: sourceComplete={orow.get('sourceComplete')} != expected {expected_sc}"
                )

    sub_unknown_partial_share = (
        cov_counts_submitted["UNKNOWN"] + cov_counts_submitted["PARTIAL"]
    ) / max(1, len(submitted_bid_ids))

    audit.record(
        "GA4-OBS-01",
        "Coverage & Missingness",
        "observation_windows 1:1 with requests/bids, asOf <= cutoff, exact sourceComplete & 3-way missingness, 10-15% UNKNOWN/PARTIAL on submitted offers",
        len(obs_errs) == 0 and (0.10 <= sub_unknown_partial_share <= 0.15),
        {
            "obs_requests": len(obs_reqs),
            "obs_bids": len(obs_bids),
            "coverage_all": dict(cov_counts_all),
            "coverage_submitted": dict(cov_counts_submitted),
            "submitted_unknown_plus_partial_share": round(sub_unknown_partial_share, 4),
            "error_count": len(obs_errs),
        },
        samples=obs_errs,
        owner="@ga4-builder",
    )

    # ------------------------------------------------------------------
    # 11. Stream-Validate GA4 JSONL + Exact 1:1 CSV Bijection Parity
    # ------------------------------------------------------------------
    jsonl_path = resolve_repo_path(d03_files["ga4_raw_events_jsonl"])
    csv_path = resolve_repo_path(d03_files["ga4_raw_events_csv"])
    locked_csv_cols: List[str] = contract["ga4_generation_rules"]["dual_output_parity"]["locked_csv_columns"]
    enum_lock: Dict[str, Any] = contract["ga4_generation_rules"]["event_parameter_enum_lock"]
    forbidden_ga4_prefixes = tuple(contract["catalogs"]["forbidden_raw_be_fields_and_values"]["forbidden_ga4_event_prefixes"])

    # Load GA4 tracking dictionary allowed parameter names per event
    ga4_dict_params: Dict[str, Set[str]] = defaultdict(set)
    with (d01_dir / "GA4_tracking_dictionary.csv").open("r", encoding="utf-8", newline="") as _gf:
        for _gr in csv.DictReader(_gf):
            if _gr["group_id"] not in ("ENV", "META"):
                ga4_dict_params[_gr["event_name"]].add(_gr["param_name"])
    for _ev in list(ga4_dict_params.keys()):
        if _ev != "offer_listing_view":
            ga4_dict_params[_ev].add("hotel_branch_id")

    obs_req_asof_us = {rid: parse_iso_utc(r["asOf"]) for rid, r in obs_req_by_id.items()}
    obs_bid_asof_us = {bid_id: parse_iso_utc(r["asOf"]) for bid_id, r in obs_bid_by_id.items()}
    bkg_created_us_by_bid = {bid_id: parse_iso_utc(bk["createdAt"]) for bid_id, bk in bkg_by_bid.items()}
    bkg_created_us_by_req = {
        rid: parse_iso_utc(bk["createdAt"])
        for rid, bk in bkg_by_req.items()
        if req_by_id[rid]["requestStatus"] == "completed"
    }

    # Build per-request submitted offer visibility windows (using initial_respond_at_v1 for resubmits)
    resubmit_v1_init_us: Dict[str, int] = {}
    for _item in (be_manifest.get("class_a_registry") or {}).get("historical_room_option") or []:
        _bid_id = _item.get("bid_id")
        _v1_ts = parse_iso_utc(_item.get("initial_respond_at_v1"))
        if _bid_id and _v1_ts is not None:
            resubmit_v1_init_us[_bid_id] = _v1_ts

    req_offer_windows: Dict[str, List[Tuple[int, Optional[int], Optional[int], str]]] = defaultdict(list)
    for _bid_id in submitted_bid_ids:
        _b = bid_by_id[_bid_id]
        _init_us = resubmit_v1_init_us.get(_bid_id, bid_respond_us_map[_bid_id])
        if _init_us is None:
            continue
        _exp_us = parse_iso_utc(_b.get("expiredAt")) if _b.get("expiredAt") is not None else None
        _can_us = parse_iso_utc(_b.get("cancelledAt")) if _b.get("cancelledAt") is not None else None
        req_offer_windows[_b["customerRequest"]].append((_init_us, _exp_us, _can_us, _bid_id))

    def causal_offer_counts_at(rid: str, ts_us: int) -> Tuple[int, int]:
        avail = 0
        active = 0
        for init_us, exp_us, can_us, _ in req_offer_windows.get(rid, ()):
            if init_us <= ts_us:
                avail += 1
                if (exp_us is None or ts_us < exp_us) and (can_us is None or ts_us < can_us):
                    active += 1
        return avail, active

    ga4_event_count = 0
    ga4_event_names = Counter()
    ga4_uid_seen: Set[str] = set()
    ga4_dup_uids: List[str] = []
    ga4_qt_leaks: List[str] = []
    ga4_leak_events: List[str] = []
    ga4_schema_errs: List[str] = []
    ga4_fk_errs: List[str] = []
    ga4_time_errs: List[str] = []
    ga4_asof_errs: List[str] = []
    ga4_causal_award_count = 0
    ga4_causal_award_errs: List[str] = []
    ga4_pos_count = 0
    ga4_pos_errs: List[str] = []
    ga4_undoc_param_errs: List[str] = []
    ga4_xbe_errs: List[str] = []
    ga4_enum_errs: List[str] = []
    ga4_cov_errs: List[str] = []
    ga4_parity_errs: List[str] = []
    ga4_switch_errs: List[str] = []
    ga4_slide_errs: List[str] = []
    ga4_vs_errs: List[str] = []

    # Per-bid / per-view-session accumulators for journey diversity & Section 4 checks
    bid_event_counts = Counter()
    bid_event_name_counts: Dict[str, Counter] = defaultdict(Counter)
    bid_sessions: Dict[str, Set[int]] = defaultdict(set)
    bid_imp_positions: Dict[str, Set[int]] = defaultdict(set)
    bid_photo_slides: Dict[str, List[Tuple[int, str]]] = defaultdict(list)
    bid_room_switches: Dict[str, List[int]] = defaultdict(list)
    bid_select_count = Counter()
    bid_direct_select_no_detail: Set[str] = set()
    bid_has_ota: Set[str] = set()
    bid_has_map: Set[str] = set()
    bid_has_review: Set[str] = set()
    bid_max_dwell_ms: Dict[str, int] = defaultdict(int)
    bid_sample_evt: Dict[Tuple[str, str], str] = {}

    vs_browse_clicked: Dict[str, str] = {}  # vs -> bid_id
    vs_modal_viewed: Dict[str, Tuple[str, int]] = {}  # vs -> (bid_id, first_ts)
    vs_gallery_opened: Set[str] = set()
    vs_media_clicked: Dict[str, str] = {}
    vs_explore_events: Dict[str, List[Tuple[str, str, int]]] = defaultdict(list)
    vs_active_summaries: Dict[str, List[Tuple[int, int, int, int, int, int, str, str, str]]] = defaultdict(list)
    # tuple: (ts, seq, is_cum, active_ms, inter_cnt, scroll_pct, flush_reason, bid_id, event_uid)

    # Pre-resubmit / post-resubmit tracking for historical_room_option
    resubmit_pre_evts: Dict[str, List[str]] = defaultdict(list)
    resubmit_post_evts: Dict[str, List[str]] = defaultdict(list)

    unqualified_imp_count = 0
    video_media_click_count = 0
    unqualified_imp_samples: List[Tuple[str, str, str]] = []
    video_media_samples: List[Tuple[str, str, str]] = []
    ga4_forbidden_field_hits: List[str] = []
    ga4_pii_hits: List[str] = []
    hotel_month_ga4_events: Dict[Tuple[str, str], int] = Counter()
    month_country_ga4_events: Dict[Tuple[str, str], int] = Counter()

    def audit_ga4_pair(jsonl_f: Path, csv_f: Path, is_class_b: bool = False) -> Tuple[int, List[str], List[Dict[str, Any]]]:
        """Validate 1:1 JSONL<->CSV parity; returns (count, parity_errs, parsed_rows_if_class_b)."""
        nonlocal ga4_event_count, unqualified_imp_count, video_media_click_count, ga4_causal_award_count, ga4_pos_count
        p_errs: List[str] = []
        class_b_rows: List[Dict[str, Any]] = []
        row_cnt = 0

        with jsonl_f.open("r", encoding="utf-8") as jfh, csv_f.open("r", encoding="utf-8", newline="") as cfh:
            reader = csv.reader(cfh)
            try:
                header = next(reader)
            except StopIteration:
                return 0, ["CSV file is empty"], []
            if header != locked_csv_cols:
                p_errs.append(f"CSV header mismatch: {header} != {locked_csv_cols}")

            for line_no, jline in enumerate(jfh, start=1):
                jline = jline.strip()
                if not jline:
                    continue
                row_cnt += 1
                try:
                    jrec = json.loads(jline)
                except json.JSONDecodeError as exc:
                    p_errs.append(f"JSONL line {line_no} invalid JSON: {exc}")
                    continue

                try:
                    crow = next(reader)
                except StopIteration:
                    p_errs.append(f"CSV ended early at row {row_cnt} (fewer rows than JSONL)")
                    break

                if len(crow) != len(locked_csv_cols):
                    if len(p_errs) < 20:
                        p_errs.append(f"CSV row {row_cnt} col count {len(crow)} != {len(locked_csv_cols)}")
                    continue
                cdict = dict(zip(locked_csv_cols, crow))

                # Extract JSONL event_params
                jparams, param_errs = extract_ga4_params(jrec.get("event_params"))
                if not is_class_b and param_errs and len(ga4_schema_errs) < 20:
                    ga4_schema_errs.append(f"{jrec.get('event_uid')}: {param_errs[0]}")

                # Verify exact JSONL <-> CSV bijection
                euid = jrec.get("event_uid")
                if cdict["event_uid"] != ("" if euid is None else str(euid)):
                    if len(p_errs) < 20:
                        p_errs.append(f"row {row_cnt}: event_uid mismatch {euid} vs {cdict['event_uid']}")
                if cdict["event_date"] != ("" if jrec.get("event_date") is None else str(jrec.get("event_date"))):
                    if len(p_errs) < 20:
                        p_errs.append(f"row {row_cnt}: event_date mismatch")
                jts = jrec.get("event_timestamp")
                if cdict["event_timestamp"] != ("" if jts is None else str(jts)):
                    if len(p_errs) < 20:
                        p_errs.append(f"row {row_cnt}: event_timestamp mismatch {jts} vs {cdict['event_timestamp']}")
                if jts is not None and isinstance(jts, int):
                    parsed_csv_utc = parse_iso_utc(cdict["event_timestamp_utc"])
                    if parsed_csv_utc != jts:
                        if len(p_errs) < 20:
                            p_errs.append(
                                f"row {row_cnt}: event_timestamp_utc {cdict['event_timestamp_utc']} ({parsed_csv_utc}) != {jts}"
                            )
                if cdict["event_name"] != ("" if jrec.get("event_name") is None else str(jrec.get("event_name"))):
                    if len(p_errs) < 20:
                        p_errs.append(f"row {row_cnt}: event_name mismatch")
                if cdict["user_pseudo_id"] != ("" if jrec.get("user_pseudo_id") is None else str(jrec.get("user_pseudo_id"))):
                    if len(p_errs) < 20:
                        p_errs.append(f"row {row_cnt}: user_pseudo_id mismatch")
                if cdict["platform"] != ("" if jrec.get("platform") is None else str(jrec.get("platform"))):
                    if len(p_errs) < 20:
                        p_errs.append(f"row {row_cnt}: platform mismatch")
                dev = jrec.get("device") or {}
                if cdict["device_category"] != ("" if dev.get("category") is None else str(dev.get("category"))):
                    if len(p_errs) < 20:
                        p_errs.append(f"row {row_cnt}: device_category mismatch")
                if cdict["device_os"] != ("" if dev.get("operating_system") is None else str(dev.get("operating_system"))):
                    if len(p_errs) < 20:
                        p_errs.append(f"row {row_cnt}: device_os mismatch")

                # parameters_json exact bijection
                try:
                    cparams = json.loads(cdict["parameters_json"])
                except json.JSONDecodeError:
                    cparams = None
                    if len(p_errs) < 20:
                        p_errs.append(f"row {row_cnt}: invalid parameters_json")
                if cparams != jparams:
                    if len(p_errs) < 20:
                        p_errs.append(f"row {row_cnt} ({euid}): parameters_json != JSONL event_params")

                # 5 promoted flat columns exact 1:1 projection
                for pk_col in ("ga_session_id", "view_session_id", "customer_request_id", "hotel_bid_id", "room_option_id"):
                    pval = jparams.get(pk_col)
                    expected_str = "" if pval is None else str(pval)
                    if cdict[pk_col] != expected_str:
                        if len(p_errs) < 20:
                            p_errs.append(f"row {row_cnt} ({euid}): flat col {pk_col}={cdict[pk_col]!r} != {expected_str!r}")

                if is_class_b:
                    class_b_rows.append({"jsonl": jrec, "params": jparams, "csv": cdict})
                    continue

                # --- Clean main GA4 record validation ---
                ga4_event_count += 1
                ename = jrec.get("event_name")
                ga4_event_names[ename] += 1

                if not isinstance(euid, str) or not euid:
                    if len(ga4_schema_errs) < 20:
                        ga4_schema_errs.append(f"row {row_cnt}: missing event_uid")
                else:
                    if euid in ga4_uid_seen:
                        if len(ga4_dup_uids) < 20:
                            ga4_dup_uids.append(euid)
                    ga4_uid_seen.add(euid)
                    if "_qt_" in euid and len(ga4_qt_leaks) < 20:
                        ga4_qt_leaks.append(euid)

                # Anti-leakage / forbidden events / PII
                if not isinstance(ename, str) or ename.startswith(forbidden_ga4_prefixes) or ename not in IN_SCOPE_GA4_EVENTS:
                    if len(ga4_leak_events) < 20:
                        ga4_leak_events.append(f"{euid}:{ename}")

                scan_object_anti_leakage(
                    jrec,
                    "ga4_raw_events",
                    str(euid),
                    False,
                    seen_strings,
                    ga4_forbidden_field_hits,
                    [],
                    ga4_pii_hits,
                )

                # Platform / device enums
                if jrec.get("platform") not in {"WEB", "IOS", "ANDROID"}:
                    if len(ga4_enum_errs) < 20:
                        ga4_enum_errs.append(f"{euid}: bad platform {jrec.get('platform')}")
                if dev.get("category") not in {"desktop", "mobile", "tablet"}:
                    if len(ga4_enum_errs) < 20:
                        ga4_enum_errs.append(f"{euid}: bad device.category {dev.get('category')}")
                if dev.get("operating_system") not in {"iOS", "Android", "Windows", "macOS", "Web"}:
                    if len(ga4_enum_errs) < 20:
                        ga4_enum_errs.append(f"{euid}: bad device.operating_system {dev.get('operating_system')}")

                # Timestamp & cutoff
                if not isinstance(jts, int) or not (WINDOW_START_US <= jts < CUTOFF_US):
                    if len(ga4_time_errs) < 20:
                        ga4_time_errs.append(f"{euid}: event_timestamp out of [window, cutoff): {jts}")
                    continue
                if jrec.get("event_date") != us_to_utc_date_yyyymmdd(jts):
                    if len(ga4_time_errs) < 20:
                        ga4_time_errs.append(f"{euid}: event_date {jrec.get('event_date')} != UTC date of {jts}")

                req_id = jparams.get("customer_request_id")
                bid_id = jparams.get("hotel_bid_id")
                opt_id = jparams.get("room_option_id")
                hb_id_param = jparams.get("hotel_branch_id")
                gsid = jparams.get("ga_session_id")
                vsid = jparams.get("view_session_id")

                if not isinstance(gsid, int):
                    if len(ga4_schema_errs) < 20:
                        ga4_schema_errs.append(f"{euid}: missing/non-int ga_session_id")
                if req_id not in req_by_id:
                    if len(ga4_fk_errs) < 20:
                        ga4_fk_errs.append(f"{euid}: orphan customer_request_id={req_id}")
                    continue

                if ename == "offer_listing_view":
                    if bid_id is not None:
                        if len(ga4_schema_errs) < 20:
                            ga4_schema_errs.append(f"{euid}: offer_listing_view should not carry hotel_bid_id")
                    if hb_id_param is not None:
                        if len(ga4_schema_errs) < 20:
                            ga4_schema_errs.append(f"{euid}: offer_listing_view should omit hotel_branch_id")
                    if jts < req_ts_map[req_id]:
                        if len(ga4_time_errs) < 20:
                            ga4_time_errs.append(f"{euid}: offer_listing_view ts < request.createdAt")
                    req_bkg_us = bkg_created_us_by_req.get(req_id)
                    if req_bkg_us is not None and jts > req_bkg_us:
                        ga4_causal_award_count += 1
                        if len(ga4_causal_award_errs) < 20:
                            ga4_causal_award_errs.append(f"{euid}: offer_listing_view ts > winning_booking.createdAt on {req_id}")
                    avail_ts, active_ts = causal_offer_counts_at(req_id, jts)
                    toc_l = jparams.get("total_offers_count")
                    aoc_l = jparams.get("active_offers_count")
                    if toc_l != avail_ts or not isinstance(aoc_l, int) or aoc_l != active_ts:
                        ga4_pos_count += 1
                        if len(ga4_pos_errs) < 20:
                            ga4_pos_errs.append(
                                f"{euid}: offer_listing_view total/active={toc_l}/{aoc_l} != causal {avail_ts}/{active_ts} on {req_id}"
                            )
                    req_asof = obs_req_asof_us.get(req_id)
                    if req_asof is not None and jts > req_asof:
                        if len(ga4_asof_errs) < 20:
                            ga4_asof_errs.append(f"{euid}: ts > observation_windows_requests.asOf")
                    allowed_p = ga4_dict_params.get(ename, set())
                    for pk in jparams:
                        if pk not in allowed_p and len(ga4_undoc_param_errs) < 20:
                            ga4_undoc_param_errs.append(f"{euid}: undocumented param {ename}.{pk}")
                    req_cc = req_by_id[req_id]["locationCodes"]["stayingCountry"]
                    month_country_ga4_events[(us_to_utc_month(jts), req_cc)] += 1
                    continue

                # GA4-CAUSAL-01: Zero bid-level events (winner OR losing peers) after winning_booking.createdAt
                req_bkg_us = bkg_created_us_by_req.get(req_id)
                if req_bkg_us is not None and jts > req_bkg_us:
                    ga4_causal_award_count += 1
                    if len(ga4_causal_award_errs) < 20:
                        ga4_causal_award_errs.append(
                            f"{euid}: {ename} on {bid_id} ts > winning_booking.createdAt ({req_id})"
                        )

                # Undocumented GA4 param check + per-request/per-bid asOf check
                allowed_p = ga4_dict_params.get(ename, set())
                for pk in jparams:
                    if pk not in allowed_p and len(ga4_undoc_param_errs) < 20:
                        ga4_undoc_param_errs.append(f"{euid}: undocumented param {ename}.{pk}")
                req_asof = obs_req_asof_us.get(req_id)
                if req_asof is not None and jts > req_asof:
                    if len(ga4_asof_errs) < 20:
                        ga4_asof_errs.append(f"{euid}: ts > obs_req.asOf for {req_id}")
                bid_asof = obs_bid_asof_us.get(bid_id)
                if bid_asof is not None and jts > bid_asof:
                    if len(ga4_asof_errs) < 20:
                        ga4_asof_errs.append(f"{euid}: ts > obs_bid.asOf for {bid_id}")

                # Bid-level events
                if bid_id not in bid_by_id:
                    if len(ga4_fk_errs) < 20:
                        ga4_fk_errs.append(f"{euid}: orphan hotel_bid_id={bid_id}")
                    continue
                bid_obj = bid_by_id[bid_id]
                if bid_obj["customerRequest"] != req_id:
                    if len(ga4_fk_errs) < 20:
                        ga4_fk_errs.append(f"{euid}: customer_request_id {req_id} != bid.customerRequest {bid_obj['customerRequest']}")
                if hb_id_param != bid_obj["hotelBranch"]:
                    if len(ga4_fk_errs) < 20:
                        ga4_fk_errs.append(f"{euid}: hotel_branch_id {hb_id_param} != bid.hotelBranch {bid_obj['hotelBranch']}")
                if bid_id in unsubmitted_bid_ids:
                    if len(ga4_cov_errs) < 20:
                        ga4_cov_errs.append(f"{euid}: GA4 event on unsubmitted bid {bid_id}")

                # Coverage check
                ob_win = obs_bid_by_id.get(bid_id)
                if ob_win:
                    cov = ob_win["coverage"]
                    if cov in {"UNKNOWN", "NOT_APPLICABLE"}:
                        if len(ga4_cov_errs) < 20:
                            ga4_cov_errs.append(f"{euid}: event emitted on {cov} bid {bid_id}")
                    elif cov == "PARTIAL":
                        if ename not in ob_win["measuredEvents"]:
                            if len(ga4_cov_errs) < 20:
                                ga4_cov_errs.append(f"{euid}: {ename} not in PARTIAL measuredEvents for {bid_id}")

                # Temporal window (handles normal/post-resubmit AND valid historical pre-resubmit v1!)
                b_c_us = bid_created_us_map[bid_id]
                b_r_us = bid_respond_us_map[bid_id]
                sup_us = bid_superseded_us_map.get(bid_id)

                is_pre_resubmit = sup_us is not None and jts < sup_us
                if is_pre_resubmit:
                    if jts < b_c_us:
                        if len(ga4_time_errs) < 20:
                            ga4_time_errs.append(f"{euid}: pre-resubmit event ts < bid.createdAt")
                else:
                    if b_r_us is None or jts < b_r_us:
                        if len(ga4_time_errs) < 20:
                            ga4_time_errs.append(f"{euid}: event ts {jts} < bid.respondAt {b_r_us} on non-resubmitted bid {bid_id}")

                # room_option_id validation at event timestamp
                if ename in ROOM_OPTION_REQUIRED_EVENTS and not opt_id:
                    if len(ga4_schema_errs) < 20:
                        ga4_schema_errs.append(f"{euid}: {ename} missing required room_option_id")
                if opt_id is not None:
                    if opt_id not in opt_by_id:
                        if len(ga4_fk_errs) < 20:
                            ga4_fk_errs.append(f"{euid}: orphan room_option_id={opt_id}")
                    else:
                        opt_obj = opt_by_id[opt_id]
                        if opt_obj["hotelBid"] != bid_id:
                            if len(ga4_fk_errs) < 20:
                                ga4_fk_errs.append(f"{euid}: room_option_id {opt_id} belongs to {opt_obj['hotelBid']} != {bid_id}")
                        elif is_pre_resubmit:
                            if opt_obj["isSuperseded"] is not True:
                                if len(ga4_time_errs) < 20:
                                    ga4_time_errs.append(f"{euid}: pre-resubmit event references active v2 option {opt_id}")
                            else:
                                resubmit_pre_evts[bid_id].append(euid)
                        else:
                            if opt_obj["isSuperseded"] is True:
                                if len(ga4_time_errs) < 20:
                                    ga4_time_errs.append(f"{euid}: post-resubmit event references superseded v1 option {opt_id}")
                            elif sup_us is not None:
                                resubmit_post_evts[bid_id].append(euid)

                # Monthly/hotel GA4 counters
                hb_obj = branch_by_id[bid_obj["hotelBranch"]]
                bid_month = us_to_utc_month(b_c_us)
                hotel_month_ga4_events[(bid_obj["hotelBranch"], bid_month)] += 1
                month_country_ga4_events[(us_to_utc_month(jts), hb_obj["countryCode"])] += 1

                # Cross-BE consistency checks (displayed price/currency/autoBid/star, reject/select vs booking)
                if ename == "offer_reject_confirm" and bid_id in bkg_by_bid:
                    if len(ga4_xbe_errs) < 20:
                        ga4_xbe_errs.append(f"{euid}: offer_reject_confirm on booked winning bid {bid_id}")
                if ename in ("offer_card_select_click", "explore_stay_select_click") and bid_id in bkg_created_us_by_bid:
                    bk_us = bkg_created_us_by_bid[bid_id]
                    if bk_us is not None and jts > bk_us:
                        if len(ga4_xbe_errs) < 20:
                            ga4_xbe_errs.append(f"{euid}: select click ts > booking.createdAt on {bid_id}")
                if "offer_total_price" in jparams and bid_obj.get("totalPrice") is not None and not is_pre_resubmit:
                    if abs(float(jparams["offer_total_price"]) - float(bid_obj["totalPrice"])) > 1e-3:
                        if len(ga4_xbe_errs) < 20:
                            ga4_xbe_errs.append(f"{euid}: offer_total_price mismatch vs BE bid {bid_id}")
                if "currency" in jparams and jparams["currency"] != bid_obj.get("currency"):
                    if len(ga4_xbe_errs) < 20:
                        ga4_xbe_errs.append(f"{euid}: currency mismatch vs BE bid {bid_id}")
                if "is_auto_bid" in jparams and bool(jparams["is_auto_bid"]) != bool(bid_obj.get("isAutoBid")):
                    if len(ga4_xbe_errs) < 20:
                        ga4_xbe_errs.append(f"{euid}: is_auto_bid mismatch vs BE bid {bid_id}")
                if "star_rating" in jparams and jparams["star_rating"] != hb_obj.get("starRating"):
                    if len(ga4_xbe_errs) < 20:
                        ga4_xbe_errs.append(f"{euid}: star_rating mismatch vs BE branch {hb_obj['id']}")

                # Per-bid accumulators
                bid_event_counts[bid_id] += 1
                bid_event_name_counts[bid_id][ename] += 1
                if isinstance(gsid, int):
                    bid_sessions[bid_id].add(gsid)
                if (bid_id, ename) not in bid_sample_evt:
                    bid_sample_evt[(bid_id, ename)] = euid

                # Event-specific enum & domain checks
                if ename == "offer_card_impression":
                    cp = jparams.get("card_position")
                    toc = jparams.get("total_offers_count")
                    avail_ts, _ = causal_offer_counts_at(req_id, jts)
                    if not (isinstance(cp, int) and isinstance(toc, int) and 1 <= cp <= toc):
                        if len(ga4_enum_errs) < 20:
                            ga4_enum_errs.append(f"{euid}: invalid card_position={cp}/total_offers_count={toc}")
                    else:
                        bid_imp_positions[bid_id].add(cp)
                    if toc != avail_ts or not isinstance(cp, int) or cp > avail_ts:
                        ga4_pos_count += 1
                        if len(ga4_pos_errs) < 20:
                            ga4_pos_errs.append(
                                f"{euid}: impression card_pos={cp}/total={toc} vs causal avail_at_ts={avail_ts} ({req_id})"
                            )
                    vp = jparams.get("visible_pct")
                    vd = jparams.get("visible_duration_ms")
                    iq = jparams.get("is_qualified_impression")
                    if isinstance(vp, int) and isinstance(vd, int):
                        exp_iq = 1 if (vp >= 50 and vd >= 1000) else 0
                        if iq != exp_iq:
                            if len(ga4_enum_errs) < 20:
                                ga4_enum_errs.append(f"{euid}: is_qualified_impression={iq} != {exp_iq}")
                        if iq == 0:
                            unqualified_imp_count += 1
                            if len(unqualified_imp_samples) < 3:
                                unqualified_imp_samples.append((req_id, bid_id, euid))
                elif ename == "offer_card_photo_slide":
                    si = jparams.get("slide_index")
                    if not isinstance(si, int) or si < 1:
                        if len(ga4_slide_errs) < 20:
                            ga4_slide_errs.append(f"{euid}: offer_card_photo_slide slide_index={si} (must be 1-based >= 1)")
                    else:
                        bid_photo_slides[bid_id].append((si, str(jparams.get("direction", ""))))
                elif ename == "offer_room_option_switch":
                    # Must ONLY fire on bids with >= 2 active options (or resubmitted multi-option bids)
                    n_active = len(active_opts_by_bid.get(bid_id, []))
                    n_sup = len(superseded_opts_by_bid.get(bid_id, []))
                    if is_pre_resubmit:
                        if n_sup < 2:
                            if len(ga4_switch_errs) < 20:
                                ga4_switch_errs.append(f"{euid}: pre-resubmit offer_room_option_switch on 1-option v1 bid {bid_id}")
                    else:
                        if n_active < 2:
                            if len(ga4_switch_errs) < 20:
                                ga4_switch_errs.append(f"{euid}: offer_room_option_switch on bid {bid_id} with {n_active} active options")
                    roi = jparams.get("room_option_index")
                    if isinstance(roi, int):
                        bid_room_switches[bid_id].append(roi)
                elif ename == "offer_browse_click":
                    if jparams.get("trigger_element") not in enum_lock["offer_browse_click_trigger_element"]:
                        if len(ga4_enum_errs) < 20:
                            ga4_enum_errs.append(f"{euid}: bad offer_browse_click.trigger_element={jparams.get('trigger_element')}")
                    cp_b = jparams.get("card_position")
                    avail_ts, _ = causal_offer_counts_at(req_id, jts)
                    if not isinstance(cp_b, int) or cp_b < 1 or cp_b > avail_ts:
                        ga4_pos_count += 1
                        if len(ga4_pos_errs) < 20:
                            ga4_pos_errs.append(
                                f"{euid}: offer_browse_click card_position={cp_b} > avail_at_ts={avail_ts} ({req_id})"
                            )
                    if vsid:
                        vs_browse_clicked[vsid] = bid_id
                elif ename == "explore_stay_modal_view":
                    if jparams.get("trigger_element") not in enum_lock["explore_stay_modal_view_trigger_element"]:
                        if len(ga4_enum_errs) < 20:
                            ga4_enum_errs.append(f"{euid}: bad explore_stay_modal_view.trigger_element={jparams.get('trigger_element')}")
                    if vsid and vsid not in vs_modal_viewed:
                        vs_modal_viewed[vsid] = (bid_id, jts)
                elif ename == "explore_stay_description_engage":
                    if jparams.get("action_type") not in enum_lock["explore_stay_description_engage_action_type"]:
                        if len(ga4_enum_errs) < 20:
                            ga4_enum_errs.append(f"{euid}: bad description action_type={jparams.get('action_type')}")
                elif ename == "explore_stay_gallery_open":
                    if jparams.get("trigger_element") not in enum_lock["explore_stay_gallery_open_trigger_element"]:
                        if len(ga4_enum_errs) < 20:
                            ga4_enum_errs.append(f"{euid}: bad gallery_open trigger_element={jparams.get('trigger_element')}")
                    if vsid:
                        vs_gallery_opened.add(vsid)
                elif ename == "explore_stay_media_click":
                    if jparams.get("action_type") not in enum_lock["explore_stay_media_click_action_type"]:
                        if len(ga4_enum_errs) < 20:
                            ga4_enum_errs.append(f"{euid}: bad media_click action_type={jparams.get('action_type')}")
                    if jparams.get("media_type") == "video":
                        video_media_click_count += 1
                        if len(video_media_samples) < 3:
                            video_media_samples.append((req_id, bid_id, euid))
                    if vsid:
                        vs_media_clicked[vsid] = bid_id
                elif ename == "explore_stay_map_interact":
                    if jparams.get("map_action") not in enum_lock["explore_stay_map_interact_map_action"]:
                        if len(ga4_enum_errs) < 20:
                            ga4_enum_errs.append(f"{euid}: bad map_action={jparams.get('map_action')}")
                    bid_has_map.add(bid_id)
                elif ename == "explore_stay_review_inspect":
                    if (hb_obj.get("reviewCount") or 0) <= 0:
                        if len(ga4_enum_errs) < 20:
                            ga4_enum_errs.append(f"{euid}: review_inspect on unrated hotel {hb_obj['id']}")
                    bid_has_review.add(bid_id)
                elif ename == "explore_stay_ota_compare_click":
                    oc = jparams.get("ota_code")
                    if oc not in enum_lock["explore_stay_ota_compare_click_ota_code"]:
                        if len(ga4_enum_errs) < 20:
                            ga4_enum_errs.append(f"{euid}: bad ota_code={oc}")
                    else:
                        b_ota = bid_obj.get("pricingCompareOTAs") or {}
                        if b_ota.get(oc) is None:
                            if len(ga4_enum_errs) < 20:
                                ga4_enum_errs.append(f"{euid}: ota_compare_click ota_code={oc} null on parent bid {bid_id}")
                    bid_has_ota.add(bid_id)
                elif ename == "offer_card_ota_expand":
                    if jparams.get("action_type") not in enum_lock["offer_card_ota_expand_action_type"]:
                        if len(ga4_enum_errs) < 20:
                            ga4_enum_errs.append(f"{euid}: bad ota_expand action_type={jparams.get('action_type')}")
                elif ename == "explore_stay_room_carousel_interact":
                    si = jparams.get("slide_index")
                    if not isinstance(si, int) or si < 1:
                        if len(ga4_slide_errs) < 20:
                            ga4_slide_errs.append(f"{euid}: room_carousel slide_index={si} (must be 1-based >= 1)")
                    if jparams.get("action_type") not in enum_lock["explore_stay_room_carousel_interact_action_type"]:
                        if len(ga4_enum_errs) < 20:
                            ga4_enum_errs.append(f"{euid}: bad room_carousel action_type={jparams.get('action_type')}")
                elif ename == "explore_stay_modal_close":
                    if jparams.get("close_method") not in enum_lock["explore_stay_modal_close_close_method"]:
                        if len(ga4_enum_errs) < 20:
                            ga4_enum_errs.append(f"{euid}: bad close_method={jparams.get('close_method')}")
                    td = jparams.get("total_dwell_ms")
                    if isinstance(td, int) and td > bid_max_dwell_ms[bid_id]:
                        bid_max_dwell_ms[bid_id] = td
                elif ename == "offer_rejection_feedback_submit":
                    rc_code = jparams.get("reason_code")
                    if rc_code not in contract["catalogs"]["rejection_feedback_reason_codes_mock_only"]["allowed_values"]:
                        if len(ga4_enum_errs) < 20:
                            ga4_enum_errs.append(f"{euid}: bad reason_code={rc_code}")
                elif ename == "offer_card_select_click":
                    bid_select_count[bid_id] += 1
                    if jparams.get("was_detail_viewed") == 0:
                        bid_direct_select_no_detail.add(bid_id)
                elif ename == "explore_stay_select_click":
                    bid_select_count[bid_id] += 1
                    td = jparams.get("total_dwell_ms")
                    if isinstance(td, int) and td > bid_max_dwell_ms[bid_id]:
                        bid_max_dwell_ms[bid_id] = td
                elif ename == "explore_stay_active_time_summary":
                    ams = jparams.get("active_time_ms") or 0
                    if isinstance(ams, int) and ams > bid_max_dwell_ms[bid_id]:
                        bid_max_dwell_ms[bid_id] = ams
                    if vsid:
                        vs_active_summaries[vsid].append(
                            (
                                jts,
                                int(jparams.get("checkpoint_seq") or 0),
                                int(jparams.get("is_cumulative") or 0),
                                int(ams),
                                int(jparams.get("interaction_count") or 0),
                                int(jparams.get("max_scroll_depth_pct") or 0),
                                str(jparams.get("flush_reason") or ""),
                                bid_id,
                                euid,
                            )
                        )

                if ename in EXPLORE_STAY_EVENTS:
                    if not vsid:
                        if len(ga4_vs_errs) < 20:
                            ga4_vs_errs.append(f"{euid}: {ename} missing view_session_id")
                    elif ename != "explore_stay_modal_view":
                        vs_explore_events[vsid].append((euid, bid_id, jts))

            # Check CSV has no trailing rows
            extra_csv = 0
            for _ in reader:
                extra_csv += 1
            if extra_csv > 0:
                p_errs.append(f"CSV has {extra_csv} extra trailing rows beyond JSONL ({row_cnt})")

        return row_cnt, p_errs, class_b_rows

    main_ga4_rows, main_parity_errs, _ = audit_ga4_pair(jsonl_path, csv_path, is_class_b=False)
    ga4_parity_errs.extend(main_parity_errs)

    # Validate view_session_id -> explore_stay_modal_view rule (respecting PARTIAL coverage exception!)
    for vsid, evts in vs_explore_events.items():
        mv = vs_modal_viewed.get(vsid)
        for euid, bid_id, ts in evts:
            ob_win = obs_bid_by_id.get(bid_id, {})
            cov = ob_win.get("coverage")
            mev = ob_win.get("measuredEvents") or []
            modal_measured = (cov == "FULL") or ("explore_stay_modal_view" in mev)
            if modal_measured:
                if mv is None:
                    if len(ga4_vs_errs) < 20:
                        ga4_vs_errs.append(f"{euid}: view_session_id {vsid} has no explore_stay_modal_view under measured coverage")
                elif mv[0] != bid_id or ts < mv[1]:
                    if len(ga4_vs_errs) < 20:
                        ga4_vs_errs.append(f"{euid}: view_session_id {vsid} mismatch or precedes modal_view")

    # Audit GA4 core checks
    audit.record(
        "GA4-SCALE-01",
        "Scale & Targets",
        "Clean GA4 raw events in 100k-250k range (contract target 140k-220k), 100% unique event_uid, zero *_qt_* leaks",
        (100000 <= main_ga4_rows <= 250000) and len(ga4_dup_uids) == 0 and len(ga4_qt_leaks) == 0,
        {
            "total_clean_ga4_events": main_ga4_rows,
            "duplicate_event_uids": len(ga4_dup_uids),
            "qt_leaks": len(ga4_qt_leaks),
        },
        samples=ga4_dup_uids + ga4_qt_leaks,
        owner="@ga4-builder",
    )
    audit.record(
        "GA4-PARITY-01",
        "Dual-Format Parity",
        "Exact 1:1 row count, event_uid order, 15-col header, and lossless parameters_json<->event_params bijection (clean main)",
        len(ga4_parity_errs) == 0,
        {"checked_rows": main_ga4_rows, "parity_errors": len(ga4_parity_errs)},
        samples=ga4_parity_errs,
        owner="@ga4-builder",
    )
    audit.record(
        "GA4-LEAK-01",
        "Schema & Anti-Leakage",
        "ZERO payment_*/post_booking_*/checkout_* events, ZERO forbidden fields, ZERO real brands/PII in GA4",
        len(ga4_leak_events) == 0 and len(ga4_forbidden_field_hits) == 0 and len(ga4_pii_hits) == 0,
        {
            "forbidden_events": len(ga4_leak_events),
            "forbidden_fields": len(ga4_forbidden_field_hits),
            "pii_hits": len(ga4_pii_hits),
        },
        samples=(ga4_leak_events + ga4_forbidden_field_hits + ga4_pii_hits)[:10],
        owner="@ga4-builder",
    )
    audit.record(
        "GA4-FK-01",
        "PK/FK Integrity",
        "Zero orphan GA4 FKs (customer_request_id, hotel_bid_id, room_option_id, hotel_branch_id), schema & view_session_id valid",
        len(ga4_fk_errs) == 0 and len(ga4_schema_errs) == 0 and len(ga4_vs_errs) == 0,
        {
            "fk_errors": len(ga4_fk_errs),
            "schema_errors": len(ga4_schema_errs),
            "view_session_errors": len(ga4_vs_errs),
        },
        samples=(ga4_fk_errs + ga4_schema_errs + ga4_vs_errs)[:10],
        owner="@ga4-builder",
    )
    audit.record(
        "GA4-TIME-01",
        "Timeline & Cutoff",
        "All clean GA4 timestamps strictly < 2026-12-01T00:00:00Z, valid lifecycle ordering + valid pre-resubmit v1 window [bid.createdAt, supersededAt)",
        len(ga4_time_errs) == 0,
        {"error_count": len(ga4_time_errs)},
        samples=ga4_time_errs,
        owner="@ga4-builder",
    )
    audit.record(
        "GA4-ASOF-01",
        "Timeline & Cutoff",
        "Zero GA4 events occur after their per-request or per-bid observation_windows.asOf cutoff",
        len(ga4_asof_errs) == 0,
        {"error_count": len(ga4_asof_errs)},
        samples=ga4_asof_errs,
        owner="@ga4-builder",
    )
    audit.record(
        "GA4-CAUSAL-01",
        "Causal Lifecycle",
        "Zero clean GA4 events (winner, losing peers, or listing view) occur after winning_booking.createdAt on awarded requests",
        ga4_causal_award_count == 0,
        {"post_award_event_count": ga4_causal_award_count},
        samples=ga4_causal_award_errs,
        owner="@ga4-builder",
    )
    audit.record(
        "GA4-POS-01",
        "Causal Lifecycle",
        "Zero causal offer-count or card-position violations (total_offers_count==avail_at_ts, active_offers_count==active_at_ts, 1<=card_position<=avail_at_ts)",
        ga4_pos_count == 0,
        {"causal_pos_or_count_violations": ga4_pos_count},
        samples=ga4_pos_errs,
        owner="@ga4-builder",
    )
    audit.record(
        "GA4-DICT-01",
        "Schema & Anti-Leakage",
        "100% of emitted GA4 event_params keys match D01 GA4_tracking_dictionary.csv (zero undocumented params)",
        len(ga4_undoc_param_errs) == 0,
        {"error_count": len(ga4_undoc_param_errs)},
        samples=ga4_undoc_param_errs,
        owner="@ga4-builder",
    )
    audit.record(
        "GA4-XBE-01",
        "Logical Integrity",
        "Cross-BE/GA4 consistency: 0 reject_confirm on winners, 0 select after booking.createdAt, 0 displayed price/currency/isAutoBid/star mismatches",
        len(ga4_xbe_errs) == 0,
        {"error_count": len(ga4_xbe_errs)},
        samples=ga4_xbe_errs,
        owner="@ga4-builder",
    )
    partial_presets_seen = {
        tuple(ob["measuredEvents"])
        for ob in obs_bid_by_id.values()
        if ob.get("coverage") == "PARTIAL"
    }
    cohort_of_branch = {
        h["be_record"]["id"]: h["generator_profile"]["cohort_pattern"]
        for h in contract["hotels"]
    }
    cohort_sub_tot = Counter()
    cohort_sub_unk = Counter()
    for _bid_id in submitted_bid_ids:
        _co = cohort_of_branch[bid_by_id[_bid_id]["hotelBranch"]]
        cohort_sub_tot[_co] += 1
        if obs_bid_by_id[_bid_id]["coverage"] in ("UNKNOWN", "PARTIAL"):
            cohort_sub_unk[_co] += 1
    cohort_rates = {
        co: round(cohort_sub_unk[co] / max(1, cohort_sub_tot[co]), 4)
        for co in sorted(cohort_sub_tot)
    }
    audit.record(
        "GA4-COHORT-01",
        "Coverage & Missingness",
        "All 6 PARTIAL presets present AND insufficient_evidence_high_unknown cohort shows elevated missingness (>=25%) vs positive_price_match (<=15%)",
        len(partial_presets_seen) == 6
        and cohort_rates.get("insufficient_evidence_high_unknown", 0) >= 0.25
        and cohort_rates.get("positive_price_match", 1) <= 0.15,
        {
            "partial_presets_active": len(partial_presets_seen),
            "cohort_unknown_plus_partial_rates": cohort_rates,
        },
        owner="@ga4-builder",
    )
    audit.record(
        "GA4-ENUM-01",
        "Logical Integrity",
        "All locked GA4 enums valid, slide_index 1-based (>=1), offer_room_option_switch ONLY on >=2-option bids, coverage enforcement 100%",
        len(ga4_enum_errs) == 0 and len(ga4_slide_errs) == 0 and len(ga4_switch_errs) == 0 and len(ga4_cov_errs) == 0,
        {
            "enum_errors": len(ga4_enum_errs),
            "slide_index_errors": len(ga4_slide_errs),
            "room_switch_errors": len(ga4_switch_errs),
            "coverage_errors": len(ga4_cov_errs),
        },
        samples=(ga4_enum_errs + ga4_slide_errs + ga4_switch_errs + ga4_cov_errs)[:10],
        owner="@ga4-builder",
    )

    # All 13 tracking groups + 8 supporting events present
    group_counts = {
        g: sum(ga4_event_names[e] for e in evts) for g, evts in PRIMARY_GROUP_EVENTS.items()
    }
    sup_counts = {e: ga4_event_names[e] for e in SUPPORTING_EVENTS}
    missing_groups = [g for g, c in group_counts.items() if c == 0]
    missing_sup = [e for e, c in sup_counts.items() if c == 0]
    full_zero_event_bids = [
        bid_id
        for bid_id in submitted_bid_ids
        if obs_bid_by_id.get(bid_id, {}).get("coverage") == "FULL" and bid_event_counts[bid_id] == 0
    ]

    audit.record(
        "GA4-GROUPS-01",
        "Coverage & Missingness",
        "All 13 tracking groups (G01-G13) + all 8 supporting events present, AND full-coverage zero-event submitted offers present",
        len(missing_groups) == 0 and len(missing_sup) == 0 and len(full_zero_event_bids) >= 200,
        {
            "group_counts": group_counts,
            "supporting_event_counts": sup_counts,
            "full_coverage_zero_event_bids": len(full_zero_event_bids),
        },
        samples=missing_groups + missing_sup,
        owner="@ga4-builder",
    )

    # ------------------------------------------------------------------
    # 12. GA4 Class A (Historical v1 & Cumulative Checkpoints) + 15 Diversity Floors
    # ------------------------------------------------------------------
    resubmit_with_both_v1_v2 = [
        bid_id
        for bid_id in class_a_resubmit_bids
        if len(resubmit_pre_evts.get(bid_id, [])) >= 1 and len(resubmit_post_evts.get(bid_id, [])) >= 1
    ]

    valid_cumulative_sessions: List[Tuple[str, str, str, int]] = []
    cum_order_errs: List[str] = []
    for vsid, entries in vs_active_summaries.items():
        if len(entries) < 2:
            continue
        entries_sorted = sorted(entries, key=lambda x: x[0])
        seqs = [x[1] for x in entries_sorted]
        cums = [x[2] for x in entries_sorted]
        acts = [x[3] for x in entries_sorted]
        ints = [x[4] for x in entries_sorted]
        scrs = [x[5] for x in entries_sorted]
        last_flush = entries_sorted[-1][6]
        expected_seqs = list(range(1, len(entries_sorted) + 1))
        strictly_inc_act = all(acts[i] < acts[i + 1] for i in range(len(acts) - 1))
        mono_int = all(ints[i] <= ints[i + 1] for i in range(len(ints) - 1))
        mono_scr = all(scrs[i] <= scrs[i + 1] for i in range(len(scrs) - 1))
        if (
            seqs == expected_seqs
            and all(c == 1 for c in cums)
            and strictly_inc_act
            and mono_int
            and mono_scr
            and last_flush in {"modal_close", "select", "pagehide"}
        ):
            valid_cumulative_sessions.append((vsid, entries_sorted[0][7], entries_sorted[-1][8], len(entries_sorted)))
        else:
            if len(cum_order_errs) < 20:
                cum_order_errs.append(f"{vsid}: non-monotonic checkpoint sequence seqs={seqs} acts={acts} flush={last_flush}")

    audit.record(
        "CLASSA-GA4-01",
        "Class A & B Quality Cases",
        "Class A GA4 valid historical v1 pre-resubmit events (>=24 bids with v1+v2) AND valid monotonic cumulative checkpoints (>=60 sessions)",
        len(resubmit_with_both_v1_v2) >= 24 and len(valid_cumulative_sessions) >= 60 and len(cum_order_errs) == 0,
        {
            "resubmit_bids_with_pre_v1_and_post_v2_ga4": len(resubmit_with_both_v1_v2),
            "valid_cumulative_checkpoint_sessions": len(valid_cumulative_sessions),
            "cumulative_order_errors": len(cum_order_errs),
        },
        samples=cum_order_errs,
        owner="@ga4-builder",
    )

    # 15 GA4 Diversity Floors
    div_floors = contract["ga4_generation_rules"]["diversity_floors"]
    pos_shift_bids = [b for b, pos_set in bid_imp_positions.items() if len(pos_set) >= 2]
    photo_return_bids = []
    for bid_id, slides in bid_photo_slides.items():
        seen_s: Set[int] = set()
        returned = False
        for idx, direction in slides:
            if idx in seen_s or direction == "prev":
                returned = True
                break
            seen_s.add(idx)
        if returned:
            photo_return_bids.append(bid_id)
    room_switch_return_bids = []
    for bid_id, indices in bid_room_switches.items():
        seen_r: Set[int] = set()
        returned = False
        for idx in indices:
            if idx in seen_r:
                returned = True
                break
            seen_r.add(idx)
        if returned:
            room_switch_return_bids.append(bid_id)
    browse_no_modal = [
        (vs, bid_id)
        for vs, bid_id in vs_browse_clicked.items()
        if vs not in vs_modal_viewed
        and (
            obs_bid_by_id.get(bid_id, {}).get("coverage") == "FULL"
            or "explore_stay_modal_view" in (obs_bid_by_id.get(bid_id, {}).get("measuredEvents") or [])
        )
    ]
    direct_select_no_imp = [
        bid_id
        for bid_id in bid_direct_select_no_detail
        if bid_event_name_counts[bid_id]["offer_card_impression"] == 0
        and (
            obs_bid_by_id.get(bid_id, {}).get("coverage") == "FULL"
            or "offer_card_impression" in (obs_bid_by_id.get(bid_id, {}).get("measuredEvents") or [])
        )
    ]
    media_no_gallery = [
        (vs, bid_id)
        for vs, bid_id in vs_media_clicked.items()
        if vs not in vs_gallery_opened
    ]
    select_retry_bids = [bid_id for bid_id, cnt in bid_select_count.items() if cnt >= 2]
    selected_no_award_bids = [
        bid_id for bid_id, cnt in bid_select_count.items() if cnt >= 1 and bid_id not in confirmed_winner_bid_ids
    ]
    reject_attempt_no_confirm = [
        bid_id
        for bid_id, cnts in bid_event_name_counts.items()
        if cnts["offer_reject_attempt"] >= 1 and cnts["offer_reject_confirm"] == 0
    ]
    reject_confirm_with_fb = [
        bid_id
        for bid_id, cnts in bid_event_name_counts.items()
        if cnts["offer_reject_confirm"] >= 1 and cnts["offer_rejection_feedback_submit"] >= 1
    ]
    multi_session_bids = [bid_id for bid_id, sset in bid_sessions.items() if len(sset) >= 2]
    missing_summary_sessions = [
        (vs, bid_id)
        for vs, (bid_id, _) in vs_modal_viewed.items()
        if vs not in vs_active_summaries
        and obs_bid_by_id.get(bid_id, {}).get("coverage") == "FULL"
    ]

    div_actuals = {
        "unqualified_impressions_min": unqualified_imp_count,
        "position_shift_across_impressions_min": len(pos_shift_bids),
        "photo_slide_return_to_previous_min": len(photo_return_bids),
        "room_switch_return_to_prior_min": len(room_switch_return_bids),
        "browse_click_without_modal_view_min": len(browse_no_modal),
        "direct_select_without_impression_min": len(direct_select_no_imp),
        "media_click_without_gallery_open_min": len(media_no_gallery),
        "video_media_clicks_min": video_media_click_count,
        "select_retry_valid_min": len(select_retry_bids),
        "selected_without_award_min": len(selected_no_award_bids),
        "reject_attempt_without_confirm_min": len(reject_attempt_no_confirm),
        "reject_confirm_with_feedback_min": len(reject_confirm_with_fb),
        "multi_session_revisit_bids_min": len(multi_session_bids),
        "missing_active_time_summary_sessions_min": len(missing_summary_sessions),
        "cumulative_checkpoint_sessions_min": len(valid_cumulative_sessions),
    }
    div_failures = [
        f"{k}: actual={div_actuals[k]} < floor={floor}"
        for k, floor in div_floors.items()
        if div_actuals.get(k, 0) < floor
    ]
    audit.record(
        "GA4-DIVERSITY-01",
        "Coverage & Diversity",
        "All 15 GA4 journey diversity floors satisfied",
        len(div_failures) == 0,
        {k: {"actual": div_actuals[k], "floor": floor} for k, floor in div_floors.items()},
        samples=div_failures,
        owner="@ga4-builder",
    )

    # ------------------------------------------------------------------
    # 13. Section 4 Behavioral + Combined Competition Counter-Examples
    # ------------------------------------------------------------------
    for bid_id in submitted_bid_ids:
        req_id = bid_by_id[bid_id]["customerRequest"]
        is_win = bid_id in confirmed_winner_bid_ids
        imp_cnt = bid_event_name_counts[bid_id]["offer_card_impression"]
        tot_evts = bid_event_counts[bid_id]
        dwell_ms = bid_max_dwell_ms.get(bid_id, 0)

        if not is_win:
            if imp_cnt >= 2:
                s4_counts["high_impression_loses"] += 1
                add_ex("high_impression_loses", req_id, bid_id, bid_sample_evt.get((bid_id, "offer_card_impression"), ""), f"impressions={imp_cnt}, non-winning")
            if dwell_ms >= 30000:
                s4_counts["long_dwell_loses"] += 1
                add_ex("long_dwell_loses", req_id, bid_id, bid_sample_evt.get((bid_id, "explore_stay_active_time_summary"), ""), f"dwell_ms={dwell_ms}, non-winning")
            if bid_id in bid_has_ota:
                s4_counts["ota_compare_click_on_losers"] += 1
                add_ex("ota_compare_click_on_losers", req_id, bid_id, bid_sample_evt.get((bid_id, "explore_stay_ota_compare_click"), ""), "OTA compare on loser")
            if bid_id in bid_has_map:
                s4_counts["map_interact_on_losers"] += 1
                add_ex("map_interact_on_losers", req_id, bid_id, bid_sample_evt.get((bid_id, "explore_stay_map_interact"), ""), "Map interact on loser")
            if bid_id in bid_has_review:
                s4_counts["review_inspect_on_losers"] += 1
                add_ex("review_inspect_on_losers", req_id, bid_id, bid_sample_evt.get((bid_id, "explore_stay_review_inspect"), ""), "Review inspect on loser")
        else:
            if 1 <= tot_evts <= 2 and bid_event_name_counts[bid_id]["explore_stay_modal_view"] == 0:
                s4_counts["low_interaction_wins"] += 1
                add_ex("low_interaction_wins", req_id, bid_id, bid_sample_evt.get((bid_id, "offer_card_select_click"), ""), f"Winner with {tot_evts} events, no detail view")
            if bid_id in bid_direct_select_no_detail:
                s4_counts["direct_select_wins"] += 1
                add_ex("direct_select_wins", req_id, bid_id, bid_sample_evt.get((bid_id, "offer_card_select_click"), ""), "Direct card select winner")
            if bid_id in bid_has_ota:
                s4_counts["ota_compare_click_on_winners"] += 1
                add_ex("ota_compare_click_on_winners", req_id, bid_id, bid_sample_evt.get((bid_id, "explore_stay_ota_compare_click"), ""), "OTA compare on winner (proves not loss determinant)")
            if bid_id in bid_has_map:
                s4_counts["map_interact_on_winners"] += 1
                add_ex("map_interact_on_winners", req_id, bid_id, bid_sample_evt.get((bid_id, "explore_stay_map_interact"), ""), "Map interact on winner")
            if bid_id in bid_has_review:
                s4_counts["review_inspect_on_winners"] += 1
                add_ex("review_inspect_on_winners", req_id, bid_id, bid_sample_evt.get((bid_id, "explore_stay_review_inspect"), ""), "Review inspect on winner")

    s4_counts["selected_without_award"] = len(selected_no_award_bids)
    for bid_id in selected_no_award_bids[:5]:
        euid = bid_sample_evt.get((bid_id, "offer_card_select_click")) or bid_sample_evt.get((bid_id, "explore_stay_select_click"), "")
        add_ex("selected_without_award", bid_by_id[bid_id]["customerRequest"], bid_id, euid, "Select click without confirmed booking")

    # Multi-offer no-winner with high vs low/zero interaction
    for req_id, rbids in bids_by_req.items():
        req = req_by_id[req_id]
        if req["requestStatus"] not in {"cancelled", "expired"} or req_id in bkg_by_req:
            continue
        sub_bids = [b for b in rbids if b["id"] in submitted_bid_ids]
        if len(sub_bids) < 2:
            continue
        tot_req_bid_evts = sum(bid_event_counts[b["id"]] for b in sub_bids)
        has_detail = any(bid_event_name_counts[b["id"]]["explore_stay_modal_view"] > 0 for b in sub_bids)
        if tot_req_bid_evts >= 5 and has_detail:
            s4_counts["multi_offer_no_winner_high_interaction"] += 1
            b0 = sub_bids[0]["id"]
            add_ex("multi_offer_no_winner_high_interaction", req_id, b0, bid_sample_evt.get((b0, "explore_stay_modal_view"), ""), f"offers={len(sub_bids)}, events={tot_req_bid_evts}")
        elif tot_req_bid_evts <= 2:
            s4_counts["multi_offer_no_winner_zero_or_low_interaction"] += 1
            b0 = sub_bids[0]["id"]
            add_ex("multi_offer_no_winner_zero_or_low_interaction", req_id, b0, bid_sample_evt.get((b0, "offer_card_impression"), ""), f"offers={len(sub_bids)}, events={tot_req_bid_evts}")

    ga4_s4_floors = {
        "high_impression_loses": quotas["behavior_ga4"]["high_impression_loses_min"],
        "long_dwell_loses": quotas["behavior_ga4"]["long_dwell_loses_min"],
        "low_interaction_wins": quotas["behavior_ga4"]["low_interaction_wins_min"],
        "direct_select_wins": quotas["behavior_ga4"]["direct_select_wins_min"],
        "ota_compare_click_on_winners": quotas["behavior_ga4"]["ota_compare_click_on_winners_min"],
        "ota_compare_click_on_losers": quotas["behavior_ga4"]["ota_compare_click_on_losers_min"],
        "map_interact_on_winners": quotas["behavior_ga4"]["map_interact_on_winners_min"],
        "map_interact_on_losers": quotas["behavior_ga4"]["map_interact_on_losers_min"],
        "review_inspect_on_winners": quotas["behavior_ga4"]["review_inspect_on_winners_min"],
        "review_inspect_on_losers": quotas["behavior_ga4"]["review_inspect_on_losers_min"],
        "selected_without_award": quotas["behavior_ga4"]["selected_without_award_min"],
        "multi_offer_no_winner_high_interaction": quotas["competition_and_no_winner"]["multi_offer_no_winner_high_interaction_min"],
        "multi_offer_no_winner_zero_or_low_interaction": quotas["competition_and_no_winner"]["multi_offer_no_winner_zero_or_low_interaction_min"],
    }
    ga4_s4_failures = [
        f"{k}: actual={s4_counts[k]} < floor={floor}"
        for k, floor in ga4_s4_floors.items()
        if s4_counts[k] < floor
    ]
    audit.record(
        "SEC4-GA4-01",
        "Section 4 Counter-Examples",
        "All 13 GA4 & combined BE+GA4 Section 4 counter-example floors satisfied",
        len(ga4_s4_failures) == 0,
        {k: {"actual": s4_counts[k], "floor": floor} for k, floor in ga4_s4_floors.items()},
        samples=ga4_s4_failures,
        owner="@ga4-builder",
    )

    # Extra journey archetype examples for scenario_examples_index.csv
    for bid_id in full_zero_event_bids[:3]:
        add_ex("full_coverage_zero_event", bid_by_id[bid_id]["customerRequest"], bid_id, "", "Submitted offer, coverage=FULL, 0 observed events")
    for bid_id in direct_select_no_imp[:3]:
        add_ex("direct_select_without_impression", bid_by_id[bid_id]["customerRequest"], bid_id, bid_sample_evt.get((bid_id, "offer_card_select_click"), ""), "Direct select without prior impression")
    for vs, bid_id in browse_no_modal[:3]:
        add_ex("browse_click_without_modal_render", bid_by_id[bid_id]["customerRequest"], bid_id, bid_sample_evt.get((bid_id, "offer_browse_click"), ""), f"view_session_id={vs} clicked without modal render")
    for bid_id in pos_shift_bids[:3]:
        add_ex("position_shift_across_impressions", bid_by_id[bid_id]["customerRequest"], bid_id, bid_sample_evt.get((bid_id, "offer_card_impression"), ""), f"positions={sorted(bid_imp_positions[bid_id])}")
    for bid_id in photo_return_bids[:3]:
        add_ex("photo_slide_return_to_previous", bid_by_id[bid_id]["customerRequest"], bid_id, bid_sample_evt.get((bid_id, "offer_card_photo_slide"), ""), "Photo slide returned to previous slide")
    for bid_id in room_switch_return_bids[:3]:
        add_ex("room_switch_return_to_prior", bid_by_id[bid_id]["customerRequest"], bid_id, bid_sample_evt.get((bid_id, "offer_room_option_switch"), ""), "Room option switched and returned to prior option")
    for vs, bid_id in media_no_gallery[:3]:
        add_ex("media_click_without_gallery_open", bid_by_id[bid_id]["customerRequest"], bid_id, bid_sample_evt.get((bid_id, "explore_stay_media_click"), ""), f"Inline media click without gallery open ({vs})")
    for bid_id in reject_attempt_no_confirm[:3]:
        add_ex("reject_attempt_without_confirm", bid_by_id[bid_id]["customerRequest"], bid_id, bid_sample_evt.get((bid_id, "offer_reject_attempt"), ""), "Opened reject confirm without confirming")
    for bid_id in reject_confirm_with_fb[:3]:
        add_ex("reject_confirm_with_feedback", bid_by_id[bid_id]["customerRequest"], bid_id, bid_sample_evt.get((bid_id, "offer_rejection_feedback_submit"), ""), "Confirmed reject + structured feedback code")
    for bid_id in multi_session_bids[:3]:
        add_ex("multi_session_revisit", bid_by_id[bid_id]["customerRequest"], bid_id, bid_sample_evt.get((bid_id, "offer_card_impression"), ""), f"distinct_ga_sessions={len(bid_sessions[bid_id])}")
    for vs, bid_id, euid, n_cp in valid_cumulative_sessions[:3]:
        add_ex("cumulative_checkpoint_valid", bid_by_id[bid_id]["customerRequest"], bid_id, euid, f"VALID cumulative {n_cp} checkpoints ({vs})")
    for bid_id in resubmit_with_both_v1_v2[:3]:
        add_ex("historical_room_option_v1_valid", bid_by_id[bid_id]["customerRequest"], bid_id, resubmit_pre_evts[bid_id][0], "VALID pre-resubmit v1 option event before supersededAt")
    for rid in sorted(open_req_ids)[:3]:
        b0 = bids_by_req[rid][0]["id"] if bids_by_req[rid] else ""
        add_ex("open_request_near_cutoff", rid, b0, "", "Still open near 2026-12-01T00:00:00Z cutoff")
    for rq, bd, eu in unqualified_imp_samples:
        add_ex("unqualified_impression", rq, bd, eu, "offer_card_impression with is_qualified_impression=0")
    for rq, bd, eu in video_media_samples:
        add_ex("video_media_click", rq, bd, eu, "explore_stay_media_click with media_type=video")
    for vs, bid_id in missing_summary_sessions[:3]:
        add_ex("missing_active_time_summary", bid_by_id[bid_id]["customerRequest"], bid_id, bid_sample_evt.get((bid_id, "explore_stay_modal_view"), ""), f"FULL coverage modal view {vs} without active_time_summary")
    for bid_id in select_retry_bids[:3]:
        euid = bid_sample_evt.get((bid_id, "explore_stay_select_click")) or bid_sample_evt.get((bid_id, "offer_card_select_click"), "")
        add_ex("select_retry_valid", bid_by_id[bid_id]["customerRequest"], bid_id, euid, f"Valid repeat select clicks ({bid_select_count[bid_id]}x)")

    # ------------------------------------------------------------------
    # 14. Raw Sample Adequacy (>= 30 eligible submitted offers in key slices — NO KPIs!)
    # ------------------------------------------------------------------
    sample_slices: Dict[str, int] = Counter()
    for bid_id in submitted_bid_ids:
        b = bid_by_id[bid_id]
        br = branch_by_id[b["hotelBranch"]]
        m = us_to_utc_month(bid_created_us_map[bid_id])
        hset = holiday_months_vn if br["countryCode"] == "VN" else holiday_months_kr
        sample_slices[f"country:{br['countryCode']}"] += 1
        sample_slices[f"destination:{br['provinceCode']}"] += 1
        sample_slices[f"auto_bid:{b['isAutoBid']}"] += 1
        sample_slices[f"star:{br['starRating']}"] += 1
        sample_slices[f"season:{'holiday_month' if m in hset else 'normal_month'}"] += 1
        sample_slices[f"coverage:{obs_bid_by_id[bid_id]['coverage']}"] += 1

    under_30_slices = [f"{k}={v}" for k, v in sorted(sample_slices.items()) if v < 30]
    audit.record(
        "SAMPLE-ADEQ-01",
        "Sample Adequacy",
        "Raw eligible submitted-offer counts >= 30 in all key test slices (country, city, Auto/Manual, star 2-5, holiday/normal, coverage) — raw counts only, zero STEP 04 KPIs",
        len(under_30_slices) == 0,
        dict(sorted(sample_slices.items())),
        samples=under_30_slices,
        owner="@be-builder",
    )

    # ------------------------------------------------------------------
    # 15. Class B GA4 + Observation Windows Fault Proof (29 Reserved IDs) + Parity
    # ------------------------------------------------------------------
    qt_ga4_jsonl = resolve_repo_path(d03_files["quality_test_files"]["ga4_events_jsonl"])
    qt_ga4_csv = resolve_repo_path(d03_files["quality_test_files"]["ga4_events_csv"])
    qt_obs_path = resolve_repo_path(d03_files["quality_test_files"]["observation_windows"])

    qt_ga4_cnt, qt_ga4_parity_errs, qt_ga4_rows = audit_ga4_pair(qt_ga4_jsonl, qt_ga4_csv, is_class_b=True)
    qt_obs_rows = read_jsonl(qt_obs_path)

    audit.record(
        "GA4-PARITY-02",
        "Dual-Format Parity",
        "Exact 1:1 JSONL<->CSV parity on Class B ga4_quality_test_events",
        len(qt_ga4_parity_errs) == 0,
        {"checked_rows": qt_ga4_cnt, "parity_errors": len(qt_ga4_parity_errs)},
        samples=qt_ga4_parity_errs,
        owner="@ga4-builder",
    )

    qt_ga4_by_uid: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for row in qt_ga4_rows:
        qt_ga4_by_uid[str(row["jsonl"].get("event_uid", ""))].append(row)

    class_b_ga4_errs: List[str] = []
    ga4_class_b_count = 0

    for spec in class_b_specs:
        ctype = spec["case_type"]
        if ctype.endswith("_be") or ctype == "duplicate_bid_id":
            continue
        for rid in spec["reserved_ids"]:
            ga4_class_b_count += 1
            triggered = False
            reason = ""
            file_rel = "quality_test_cases/ga4_quality_test_events.jsonl|.csv"

            if ctype == "duplicate_event_uid":
                recs = qt_ga4_by_uid.get(rid, [])
                triggered = len(recs) == 2
                reason = f"appears {len(recs)}x in JSONL & CSV (expected 2x duplicate event_uid)"
            elif ctype == "missing_required_field_ga4":
                recs = qt_ga4_by_uid.get(rid, [])
                if len(recs) == 1:
                    jr = recs[0]["jsonl"]
                    pr = recs[0]["params"]
                    ename = jr.get("event_name")
                    missing_f = []
                    if jr.get("event_timestamp") is None:
                        missing_f.append("event_timestamp")
                    if pr.get("customer_request_id") is None:
                        missing_f.append("customer_request_id")
                    if ename != "offer_listing_view" and pr.get("hotel_bid_id") is None:
                        missing_f.append("hotel_bid_id")
                    if pr.get("ga_session_id") is None:
                        missing_f.append("ga_session_id")
                    if ename in ROOM_OPTION_REQUIRED_EVENTS and pr.get("room_option_id") is None:
                        missing_f.append("room_option_id")
                    triggered = len(missing_f) >= 1
                    reason = f"missing/null required GA4 fields={missing_f}"
            elif ctype == "orphan_bid_ga4":
                recs = qt_ga4_by_uid.get(rid, [])
                if len(recs) == 1:
                    pr = recs[0]["params"]
                    obid = pr.get("hotel_bid_id")
                    oopt = pr.get("room_option_id")
                    bad_bid = obid is not None and obid not in bid_by_id
                    bad_opt = oopt is not None and oopt not in opt_by_id
                    triggered = bad_bid or bad_opt
                    reason = f"orphan_bid={bad_bid} ({obid}), orphan_room_option={bad_opt} ({oopt})"
            elif ctype == "request_mismatch_ga4":
                recs = qt_ga4_by_uid.get(rid, [])
                if len(recs) == 1:
                    pr = recs[0]["params"]
                    rq = pr.get("customer_request_id")
                    bd = pr.get("hotel_bid_id")
                    if bd in bid_by_id and rq in req_by_id:
                        actual_rq = bid_by_id[bd]["customerRequest"]
                        triggered = rq != actual_rq
                        reason = f"customer_request_id={rq} != bid.customerRequest={actual_rq}"
            elif ctype == "post_cutoff_event_ga4":
                recs = qt_ga4_by_uid.get(rid, [])
                if len(recs) == 1:
                    ts = recs[0]["jsonl"].get("event_timestamp")
                    triggered = isinstance(ts, int) and ts >= CUTOFF_US
                    reason = f"event_timestamp={ts} >= {CUTOFF_US} (2026-12-01T00:00:00Z)"
            elif ctype == "post_cutoff_observation_window":
                file_rel = "quality_test_cases/observation_windows_quality_test.jsonl"
                matches = [
                    r
                    for r in qt_obs_rows
                    if rid in {r.get("id"), r.get("requestId"), r.get("bidId"), r.get("caseId")}
                ]
                if len(matches) >= 1:
                    asof_us = parse_iso_utc(matches[0].get("asOf"))
                    triggered = asof_us is not None and asof_us > CUTOFF_US
                    reason = f"asOf={matches[0].get('asOf')} strictly > 2026-12-01T00:00:00Z"

            if not triggered:
                class_b_ga4_errs.append(f"{ctype}:{rid} did not trigger expected fault ({reason})")
            class_b_registry_rows.append(
                {
                    "quality_class": "Class_B_Isolated_Fault",
                    "case_type": ctype,
                    "classification": spec["classification"],
                    "is_error": "true",
                    "record_id": rid,
                    "source_file": file_rel,
                    "verified_trigger": "PASS" if triggered else "FAIL",
                    "reason": reason,
                }
            )

    audit.record(
        "CLASSB-GA4-01",
        "Class A & B Quality Cases",
        "All 29 isolated Class B GA4 & observation_windows *_qt_* records exist and actively trigger their exact expected fault class (total 50/50 Class B)",
        len(class_b_ga4_errs) == 0 and ga4_class_b_count == 29 and (be_class_b_count + ga4_class_b_count) == 50,
        {
            "ga4_verified_count": ga4_class_b_count - len(class_b_ga4_errs),
            "ga4_expected_count": 29,
            "total_class_b_expected": 50,
        },
        samples=class_b_ga4_errs,
        owner="@ga4-builder",
    )

    # ------------------------------------------------------------------
    # 16. Assemble Metrics & Write D04 Artifacts (if requested)
    # ------------------------------------------------------------------
    # Build complete Class A + Class B registry rows
    quality_registry_rows: List[Dict[str, Any]] = []
    for bid_id in sorted(class_a_resubmit_bids):
        quality_registry_rows.append(
            {
                "quality_class": "Class_A_Main_Registered",
                "case_type": "historical_room_option",
                "classification": "VALID_HISTORICAL_DATA",
                "is_error": "false",
                "record_id": bid_id,
                "source_file": "d02_be_dataset/hotel_bids.jsonl + bid_room_options.jsonl + d03_ga4_dataset/ga4_raw_events.jsonl",
                "verified_trigger": "PASS" if bid_id in resubmit_with_both_v1_v2 else "WARN",
                "reason": f"Manual resubmit v1->v2 on same bid id; pre-v1 GA4 events={len(resubmit_pre_evts.get(bid_id, []))}, post-v2 GA4 events={len(resubmit_post_evts.get(bid_id, []))}",
            }
        )
    for vsid, bid_id, last_euid, n_cp in sorted(valid_cumulative_sessions):
        quality_registry_rows.append(
            {
                "quality_class": "Class_A_Main_Registered",
                "case_type": "cumulative_checkpoint",
                "classification": "VALID_CUMULATIVE_DATA",
                "is_error": "false",
                "record_id": vsid,
                "source_file": "d03_ga4_dataset/ga4_raw_events.jsonl|.csv",
                "verified_trigger": "PASS",
                "reason": f"bid={bid_id}; {n_cp} strictly monotonic cumulative active_time_summary checkpoints (last={last_euid})",
            }
        )
    for bid_id in sorted(class_a_usd_bids):
        quality_registry_rows.append(
            {
                "quality_class": "Class_A_Main_Registered",
                "case_type": "non_comparable_currency_usd",
                "classification": "COMPARABILITY_EXCLUSION",
                "is_error": "false",
                "record_id": bid_id,
                "source_file": "d02_be_dataset/hotel_bids.jsonl",
                "verified_trigger": "PASS",
                "reason": f"Non-winning USD bid in {req_by_id[bid_by_id[bid_id]['customerRequest']]['currency']} request (axis 1: currency)",
            }
        )
    for bid_id in sorted(class_a_tax_excl_bids):
        quality_registry_rows.append(
            {
                "quality_class": "Class_A_Main_Registered",
                "case_type": "non_comparable_tax_excluded",
                "classification": "COMPARABILITY_EXCLUSION",
                "is_error": "false",
                "record_id": bid_id,
                "source_file": "d02_be_dataset/hotel_bids.jsonl",
                "verified_trigger": "PASS",
                "reason": "Non-winning TAX_EXCLUDED bid (vat=0; axis 2: fee/tax basis)",
            }
        )
    for bid_id in sorted(class_a_scope_mismatch_bids):
        quality_registry_rows.append(
            {
                "quality_class": "Class_A_Main_Registered",
                "case_type": "non_comparable_room_night_scope",
                "classification": "COMPARABILITY_EXCLUSION",
                "is_error": "false",
                "record_id": bid_id,
                "source_file": "d02_be_dataset/hotel_bids.jsonl + bid_room_options.jsonl",
                "verified_trigger": "PASS",
                "reason": "Non-winning ROOM_NIGHT_SCOPE_MISMATCH bid quoting partial rooms/nights (axis 3: room/night scope)",
            }
        )
    for bid_id in sorted(class_a_non_comp_ota_bids):
        quality_registry_rows.append(
            {
                "quality_class": "Class_A_Main_Registered",
                "case_type": "non_comparable_ota_basis",
                "classification": "COMPARABILITY_EXCLUSION",
                "is_error": "false",
                "record_id": bid_id,
                "source_file": "d02_be_dataset/hotel_bids.jsonl",
                "verified_trigger": "PASS",
                "reason": "pricingCompareOTAs.comparable=false (mixed per-night/tax basis)",
            }
        )
    for bid_id in sorted(class_a_completed_missing_bkg_bids):
        quality_registry_rows.append(
            {
                "quality_class": "Class_A_Main_Registered",
                "case_type": "missing_award_booking_row",
                "classification": "INDEPENDENT_MISSING_OR_CONFLICTING_EVIDENCE",
                "is_error": "false",
                "record_id": bid_id,
                "source_file": "d02_be_dataset/hotel_bids.jsonl + customer_requests.jsonl",
                "verified_trigger": "PASS",
                "reason": f"requestStatus=completed & bidStatus=accepted on {bid_by_id[bid_id]['customerRequest']} without accommodation_bookings row",
            }
        )
    for bkid in sorted(class_a_missing_fulfillment_bkgs):
        quality_registry_rows.append(
            {
                "quality_class": "Class_A_Main_Registered",
                "case_type": "missing_booking_fulfillment_snapshot",
                "classification": "INDEPENDENT_MISSING_OR_CONFLICTING_EVIDENCE",
                "is_error": "false",
                "record_id": bkid,
                "source_file": "d02_be_dataset/accommodation_bookings.jsonl",
                "verified_trigger": "PASS",
                "reason": "accommodation_bookings.fulfillmentSnapshot is null",
            }
        )
    for bkid in sorted(class_a_conflicting_cancelled_req_bkgs):
        quality_registry_rows.append(
            {
                "quality_class": "Class_A_Main_Registered",
                "case_type": "conflicting_cancelled_request_with_booking",
                "classification": "INDEPENDENT_MISSING_OR_CONFLICTING_EVIDENCE",
                "is_error": "false",
                "record_id": bkid,
                "source_file": "d02_be_dataset/accommodation_bookings.jsonl + customer_requests.jsonl",
                "verified_trigger": "PASS",
                "reason": f"Booking exists on requestStatus=cancelled ({bkg_by_id[bkid]['customerRequestId']})",
            }
        )
    for bid_id in sorted(class_a_expired_req_accepted_bids):
        quality_registry_rows.append(
            {
                "quality_class": "Class_A_Main_Registered",
                "case_type": "conflicting_expired_request_with_accepted_bid",
                "classification": "INDEPENDENT_MISSING_OR_CONFLICTING_EVIDENCE",
                "is_error": "false",
                "record_id": bid_id,
                "source_file": "d02_be_dataset/hotel_bids.jsonl + customer_requests.jsonl",
                "verified_trigger": "PASS",
                "reason": f"bidStatus=accepted without booking on requestStatus=expired ({bid_by_id[bid_id]['customerRequest']})",
            }
        )
    for bid_id in sorted(class_a_trap_rt0_bids):
        quality_registry_rows.append(
            {
                "quality_class": "Class_A_Main_Registered",
                "case_type": "ambiguous_trap_unsubmitted_response_time_0",
                "classification": "CONFLICTING_SUBMISSION_EVIDENCE",
                "is_error": "false",
                "record_id": bid_id,
                "source_file": "d02_be_dataset/hotel_bids.jsonl",
                "verified_trigger": "PASS",
                "reason": "Unsubmitted opportunity (respondAt=null, bidRoomOptions=[], coverage=NOT_APPLICABLE) with responseTime=0",
            }
        )
    for bid_id in sorted(class_a_trap_stale_price_bids):
        quality_registry_rows.append(
            {
                "quality_class": "Class_A_Main_Registered",
                "case_type": "ambiguous_trap_unsubmitted_rejected_stale_price",
                "classification": "CONFLICTING_SUBMISSION_EVIDENCE",
                "is_error": "false",
                "record_id": bid_id,
                "source_file": "d02_be_dataset/hotel_bids.jsonl",
                "verified_trigger": "PASS",
                "reason": "Unsubmitted raw rejected opportunity carrying stale totalPrice without respondAt/bidRoomOptions",
            }
        )
    quality_registry_rows.extend(class_b_registry_rows)

    audit.metrics = {
        "mode": "full",
        "elapsed_sec": round(time.time() - t0, 2),
        "determinism_seeds": contract["determinism"],
        "entity_counts": {
            "hotel_branches": len(branches),
            "hotel_room_configs": len(room_configs),
            "customer_requests": len(requests),
            "hotel_bids": len(bids),
            "bid_room_options": len(bid_options),
            "accommodation_bookings": len(bookings),
            "ga4_raw_events_unique_stream": main_ga4_rows,
            "observation_windows_requests": len(obs_reqs),
            "observation_windows_bids": len(obs_bids),
            "class_b_be_rows": len(qt_reqs) + len(qt_bids) + len(qt_bkgs),
            "class_b_ga4_rows": qt_ga4_cnt,
            "class_b_obs_rows": len(qt_obs_rows),
        },
        "raw_status_distributions": {
            "customer_requests.requestStatus": dict(req_status_counts),
            "hotel_bids.bidStatus": dict(bid_status_counts),
            "accommodation_bookings.bookingStatus": dict(bkg_status_counts),
            "observation_windows_bids.coverage_all": dict(cov_counts_all),
            "observation_windows_bids.coverage_submitted": dict(cov_counts_submitted),
        },
        "ga4_event_counts": dict(sorted(ga4_event_names.items())),
        "ga4_group_counts": group_counts,
        "month_deltas": month_deltas,
        "bids_per_request_distribution": dict(sorted(bids_per_req_dist.items())),
        "sample_adequacy_raw_slices": dict(sorted(sample_slices.items())),
        "class_a_summary": {
            "historical_room_option_bids": len(class_a_resubmit_bids),
            "historical_room_option_with_v1_v2_ga4": len(resubmit_with_both_v1_v2),
            "cumulative_checkpoint_sessions": len(valid_cumulative_sessions),
            "non_comparable_currency_usd": len(class_a_usd_bids),
            "non_comparable_tax_excluded": len(class_a_tax_excl_bids),
            "non_comparable_room_night_scope": len(class_a_scope_mismatch_bids),
            "non_comparable_ota_bids": len(class_a_non_comp_ota_bids),
            "missing_booking_on_completed_accepted": len(class_a_completed_missing_bkg_bids),
            "missing_fulfillment_snapshot_bookings": len(class_a_missing_fulfillment_bkgs),
            "conflicting_cancelled_req_with_booking": len(class_a_conflicting_cancelled_req_bkgs),
            "conflicting_expired_req_with_accepted_bid": len(class_a_expired_req_accepted_bids),
            "trap_unsubmitted_rt0": len(class_a_trap_rt0_bids),
            "trap_unsubmitted_rejected_stale_price": len(class_a_trap_stale_price_bids),
            "valid_subsec_responseTime_0_autobids": len(valid_subsec_autobid_ids),
        },
        "class_b_total_reserved_ids": len(class_b_registry_rows),
        "manifests_meta": {
            "be_manifest_present": bool(be_manifest),
            "ga4_manifest_present": bool(ga4_manifest),
        },
    }

    extra_tables = {
        "hotel_month_rows": [],
        "country_month_rows": [],
        "scenario_examples_rows": [],
        "quality_registry_rows": quality_registry_rows,
    }

    # Build summary_by_hotel_month.csv rows
    for hb_id in sorted(branch_by_id.keys()):
        br = branch_by_id[hb_id]
        for m in months_ordered:
            total_b = hotel_month_bids[(hb_id, m)]
            sub_b = hotel_month_submitted[(hb_id, m)]
            unsub_b = total_b - sub_b
            ab_b = hotel_month_autobid[(hb_id, m)]
            acc_bk = hotel_month_accepted_booked[(hb_id, m)]
            ga4_c = hotel_month_ga4_events[(hb_id, m)]
            extra_tables["hotel_month_rows"].append(
                {
                    "hotel_branch_id": hb_id,
                    "hotel_name": br["hotelName"],
                    "country_code": br["countryCode"],
                    "province_code": br["provinceCode"],
                    "star_rating": br["starRating"],
                    "enable_auto_bid": br["enableAutoBid"],
                    "utc_month": m,
                    "total_bids": total_b,
                    "submitted_offers": sub_b,
                    "unsubmitted_opportunities": unsub_b,
                    "auto_bids": ab_b,
                    "manual_bids": total_b - ab_b,
                    "accepted_with_booking": acc_bk,
                    "ga4_bid_events": ga4_c,
                }
            )

    # Build summary_by_country_month.csv rows
    for m in months_ordered:
        tgt = target_by_month[m]
        for cc, t_key in (("VN", "vn"), ("KR", "kr")):
            act = month_country_bids[(m, cc)]
            sub_c = sum(
                hotel_month_submitted[(hb_id, m)]
                for hb_id, br in branch_by_id.items()
                if br["countryCode"] == cc
            )
            acc_c = sum(
                hotel_month_accepted_booked[(hb_id, m)]
                for hb_id, br in branch_by_id.items()
                if br["countryCode"] == cc
            )
            extra_tables["country_month_rows"].append(
                {
                    "utc_month": m,
                    "country_code": cc,
                    "mock_seasonality_scenario": tgt["scenario"],
                    "target_bids": tgt[t_key],
                    "actual_bids": act,
                    "delta_bids": act - tgt[t_key],
                    "submitted_offers": sub_c,
                    "unsubmitted_opportunities": act - sub_c,
                    "accepted_with_booking": acc_c,
                    "ga4_events_in_month": month_country_ga4_events[(m, cc)],
                }
            )

    # Build scenario_examples_index.csv rows
    for key in sorted(s4_examples.keys()):
        for ex in s4_examples[key]:
            extra_tables["scenario_examples_rows"].append(ex)

    if write_d04:
        d04_dir = resolve_repo_path(out_paths["d04_dir"])
        d04_dir.mkdir(parents=True, exist_ok=True)
        d04_files = out_paths["d04_files"]

        # 1. validation_results.json
        val_json_out = {
            "summary": audit.summary(),
            "metrics": audit.metrics,
            "checks": audit.checks,
        }
        resolve_repo_path(d04_files["validation_results_json"]).write_text(
            json.dumps(val_json_out, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

        # 2. summary_by_hotel_month.csv
        def write_csv_rows(path: Path, rows: List[Dict[str, Any]]) -> None:
            if not rows:
                return
            fieldnames = list(rows[0].keys())
            with path.open("w", encoding="utf-8", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\n")
                w.writeheader()
                w.writerows(rows)

        write_csv_rows(resolve_repo_path(d04_files["summary_by_hotel_month_csv"]), extra_tables["hotel_month_rows"])
        write_csv_rows(resolve_repo_path(d04_files["summary_by_country_month_csv"]), extra_tables["country_month_rows"])
        write_csv_rows(resolve_repo_path(d04_files["scenario_examples_index_csv"]), extra_tables["scenario_examples_rows"])
        write_csv_rows(resolve_repo_path(d04_files["quality_cases_registry_csv"]), extra_tables["quality_registry_rows"])

    return audit, extra_tables


def generate_sha256sums() -> Path:
    """Compute SHA256SUMS.txt over all deliverables (excluding SHA256SUMS.txt itself)."""
    sha_path = PKG_ROOT / "d04_validation_report" / "SHA256SUMS.txt"
    entries: List[str] = []
    for p in sorted(PKG_ROOT.rglob("*")):
        if not p.is_file():
            continue
        if p.resolve() == sha_path.resolve():
            continue
        if "__pycache__" in p.parts or p.name == ".DS_Store":
            continue
        h = hashlib.sha256()
        with p.open("rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
        rel = p.relative_to(PKG_ROOT).as_posix()
        entries.append(f"{h.hexdigest()}  {rel}")
    sha_path.write_text("\n".join(entries) + "\n", encoding="utf-8")
    return sha_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Independent QA Validator for goodNstay STEP 02-03 MVP Synthetic Data")
    parser.add_argument("--be-only", action="store_true", help="Validate D01 + D02 BE dataset only (before D03 exists)")
    parser.add_argument("--write-d04", action="store_true", help="Write D04 JSON/CSV validation tables under d04_validation_report/")
    parser.add_argument("--write-sha256", action="store_true", help="Generate/refresh d04_validation_report/SHA256SUMS.txt")
    parser.add_argument("--strict", action="store_true", help="Exit with code 1 if any check fails")
    args = parser.parse_args()

    audit, _ = run_validation(be_only=args.be_only, write_d04=args.write_d04)
    summary = audit.summary()

    print("=" * 72)
    print(f"goodNstay STEP 02-03 QA Validation ({'BE-ONLY' if args.be_only else 'FULL D01-D03'})")
    print("=" * 72)
    for chk in audit.checks:
        tag = "[PASS]" if chk["status"] == "PASS" else "[FAIL]"
        owner = f" (owner: {chk['suspected_owner']})" if chk.get("suspected_owner") else ""
        print(f"{tag} {chk['check_id']:14s} | {chk['category']:24s} | {chk['description']}{owner}")
        if chk["status"] == "FAIL":
            if chk.get("failure_samples"):
                for s in chk["failure_samples"][:5]:
                    print(f"       -> {s}")
            elif chk.get("details"):
                print(f"       -> details: {json.dumps(chk['details'], ensure_ascii=False)[:300]}")
    print("-" * 72)
    print(
        f"RESULT: {summary['overall_status']} "
        f"({summary['passed_checks']}/{summary['total_checks']} passed, {summary['failed_checks']} failed) "
        f"in {audit.metrics.get('elapsed_sec', 0)}s"
    )

    if args.write_sha256:
        sha_path = generate_sha256sums()
        print(f"Wrote SHA-256 manifest: {sha_path}")

    if args.strict and summary["failed_checks"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
