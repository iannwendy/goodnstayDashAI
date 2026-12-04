#!/usr/bin/env python3
"""
D03 GA4 Synthetic Raw Dataset Generator (STEP 03 ONLY)
======================================================
goodNstay STEP 02-03 MVP Synthetic Input Data (20 Hotels, 15 Months).
Reads D02 BE JSONL outputs and `config/generation_contract.json`, and
deterministically generates:
  1. `d03_ga4_dataset/ga4_raw_events.jsonl` (typed GA4 event_params)
  2. `d03_ga4_dataset/ga4_raw_events.csv` (exact 15-column 1:1 bijection)
  3. `d03_ga4_dataset/observation_windows_requests.jsonl` (mock metadata)
  4. `d03_ga4_dataset/observation_windows_bids.jsonl` (mock metadata)
  5. `d03_ga4_dataset/quality_test_cases/ga4_quality_test_events.jsonl`
  6. `d03_ga4_dataset/quality_test_cases/ga4_quality_test_events.csv`
  7. `d03_ga4_dataset/quality_test_cases/observation_windows_quality_test.jsonl`
  8. `d03_ga4_dataset/ga4_generation_manifest.json`

100% local offline files only. Zero network calls. Zero STEP 04-10 analytics.
Zero payment_* or post-booking events.
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import os
import random
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

# ---------------------------------------------------------------------------
# Constants & Canonical Mappings
# ---------------------------------------------------------------------------

REPO_ROOT = Path(__file__).resolve().parents[2]
CONTRACT_PATH = REPO_ROOT / "mvp-step02-03-input-data" / "config" / "generation_contract.json"

WINDOW_START_UTC = "2025-09-01T00:00:00Z"
GLOBAL_CUTOFF_UTC = "2026-12-01T00:00:00Z"
WINDOW_START_US = 1756684800_000_000
GLOBAL_CUTOFF_US = 1796083200_000_000
US_PER_SEC = 1_000_000

CSV_COLUMNS = [
    "event_uid",
    "event_date",
    "event_timestamp",
    "event_timestamp_utc",
    "event_name",
    "user_pseudo_id",
    "ga_session_id",
    "view_session_id",
    "customer_request_id",
    "hotel_bid_id",
    "room_option_id",
    "platform",
    "device_category",
    "device_os",
    "parameters_json",
]

EVENT_TO_GROUP = {
    "offer_card_impression": "G01_G02",  # Shared across G01 Exposure & G02 Position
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
    # Supporting events (8)
    "offer_listing_view": "SUP",
    "offer_card_ota_expand": "SUP",
    "offer_reject_attempt": "SUP",
    "offer_rejection_feedback_submit": "SUP",
    "explore_stay_room_carousel_interact": "SUP",
    "explore_stay_gallery_tab_switch": "SUP",
    "explore_stay_scroll_summary": "SUP",
    "explore_stay_modal_close": "SUP",
}

FORBIDDEN_EVENT_PREFIXES = ("payment_", "post_booking_", "checkout_")
OTA_KEYS = ("agoda", "booking", "trip", "expedia")
TARGET_LANGS = ("en-US", "vi-VN", "ko-KR")
MEDIA_IMAGE_CATEGORIES = ("rooms", "property_views", "facilities", "dining", "nearby_attractions")
GALLERY_TAB_CATEGORIES = ("all", "videos", "property_views", "facilities", "dining", "rooms", "nearby_attractions")


# ---------------------------------------------------------------------------
# Timestamp Utilities (Strict UTC, lossless ISO <-> int64 us)
# ---------------------------------------------------------------------------

def parse_iso_to_us(iso_str: Optional[str]) -> Optional[int]:
    if not iso_str:
        return None
    s = iso_str.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    parsed = dt.datetime.fromisoformat(s)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    else:
        parsed = parsed.astimezone(dt.timezone.utc)
    epoch = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)
    delta = parsed - epoch
    return (delta.days * 86400 + delta.seconds) * US_PER_SEC + delta.microseconds


def us_to_iso(ts_us: int) -> str:
    sec, rem_us = divmod(ts_us, US_PER_SEC)
    d = dt.datetime.fromtimestamp(sec, tz=dt.timezone.utc)
    if rem_us == 0:
        return d.strftime("%Y-%m-%dT%H:%M:%SZ")
    return d.strftime("%Y-%m-%dT%H:%M:%S") + f".{rem_us:06d}Z"


def us_to_event_date(ts_us: int) -> str:
    sec = ts_us // US_PER_SEC
    return dt.datetime.fromtimestamp(sec, tz=dt.timezone.utc).strftime("%Y%m%d")


def us_to_yyyymm(ts_us: int) -> str:
    sec = ts_us // US_PER_SEC
    return dt.datetime.fromtimestamp(sec, tz=dt.timezone.utc).strftime("%Y%m")


# ---------------------------------------------------------------------------
# IO Helpers
# ---------------------------------------------------------------------------

def load_jsonl(path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def write_jsonl(path: Path, rows: Iterable[Dict[str, Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        for obj in rows:
            fh.write(json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n")
            count += 1
    return count


def encode_event_params(params: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Encode native Python param map into GA4 typed event_params array."""
    encoded: List[Dict[str, Any]] = []
    for k in sorted(params.keys()):
        v = params[k]
        if v is None:
            continue
        if isinstance(v, bool):
            encoded.append({"key": k, "value": {"int_value": 1 if v else 0}})
        elif isinstance(v, int):
            encoded.append({"key": k, "value": {"int_value": v}})
        elif isinstance(v, float):
            encoded.append({"key": k, "value": {"double_value": v}})
        else:
            encoded.append({"key": k, "value": {"string_value": str(v)}})
    return encoded


def decode_event_params(event_params: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Decode GA4 typed event_params array back into native dict."""
    out: Dict[str, Any] = {}
    for item in event_params:
        k = item["key"]
        val_obj = item["value"]
        if val_obj.get("string_value") is not None:
            out[k] = val_obj["string_value"]
        elif val_obj.get("int_value") is not None:
            out[k] = int(val_obj["int_value"])
        elif val_obj.get("double_value") is not None:
            out[k] = float(val_obj["double_value"])
        elif val_obj.get("float_value") is not None:
            out[k] = float(val_obj["float_value"])
    return out


def build_event_record(
    event_uid: str,
    event_ts_us: Optional[int],
    event_name: str,
    user_pseudo_id: str,
    platform: str,
    device_category: str,
    device_os: str,
    params: Dict[str, Any],
    override_event_date: Optional[str] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Build paired (jsonl_obj, clean_params_dict) preserving exact native types.
    All int 0/1 flags are cast to plain Python int (never bool).
    """
    clean_params: Dict[str, Any] = {}
    for k in sorted(params.keys()):
        v = params[k]
        if v is None:
            continue
        if isinstance(v, bool):
            clean_params[k] = 1 if v else 0
        elif isinstance(v, int):
            clean_params[k] = int(v)
        elif isinstance(v, float):
            clean_params[k] = float(v)
        else:
            clean_params[k] = str(v)

    event_date = override_event_date if override_event_date is not None else (
        us_to_event_date(event_ts_us) if event_ts_us is not None else ""
    )
    jsonl_obj = {
        "event_uid": event_uid,
        "event_date": event_date,
        "event_timestamp": event_ts_us,
        "event_name": event_name,
        "user_pseudo_id": user_pseudo_id,
        "platform": platform,
        "device": {
            "category": device_category,
            "operating_system": device_os,
        },
        "event_params": encode_event_params(clean_params),
    }
    return jsonl_obj, clean_params


def event_to_csv_row(jsonl_obj: Dict[str, Any], clean_params: Dict[str, Any]) -> List[Any]:
    ts_us = jsonl_obj["event_timestamp"]
    ts_str = "" if ts_us is None else str(ts_us)
    ts_utc = "" if ts_us is None else us_to_iso(ts_us)
    params_json = json.dumps(clean_params, ensure_ascii=False, separators=(",", ":"), sort_keys=True)

    def flat(key: str) -> str:
        if key not in clean_params or clean_params[key] is None:
            return ""
        return str(clean_params[key])

    return [
        jsonl_obj["event_uid"],
        jsonl_obj["event_date"],
        ts_str,
        ts_utc,
        jsonl_obj["event_name"],
        jsonl_obj["user_pseudo_id"],
        flat("ga_session_id"),
        flat("view_session_id"),
        flat("customer_request_id"),
        flat("hotel_bid_id"),
        flat("room_option_id"),
        jsonl_obj["platform"],
        jsonl_obj["device"]["category"],
        jsonl_obj["device"]["operating_system"],
        params_json,
    ]


def write_dual_ga4_files(
    jsonl_path: Path,
    csv_path: Path,
    event_pairs: Sequence[Tuple[Dict[str, Any], Dict[str, Any]]],
) -> int:
    jsonl_path.parent.mkdir(parents=True, exist_ok=True)
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with (
        jsonl_path.open("w", encoding="utf-8", newline="\n") as jfh,
        csv_path.open("w", encoding="utf-8", newline="") as cfh,
    ):
        writer = csv.writer(cfh)
        writer.writerow(CSV_COLUMNS)
        for jsonl_obj, clean_params in event_pairs:
            jfh.write(json.dumps(jsonl_obj, ensure_ascii=False, separators=(",", ":")) + "\n")
            writer.writerow(event_to_csv_row(jsonl_obj, clean_params))
    return len(event_pairs)


# ---------------------------------------------------------------------------
# Helpers for BE Entities & Parameter Derivation
# ---------------------------------------------------------------------------

def is_submitted_bid(bid: Dict[str, Any], active_opts: List[Dict[str, Any]]) -> bool:
    return (
        bid.get("respondAt") is not None
        and isinstance(bid.get("bidRoomOptions"), list)
        and len(bid["bidRoomOptions"]) > 0
        and len(active_opts) > 0
        and bid.get("totalPrice") is not None
    )


def extract_unmatched_keys_str(unmatched_items: Any) -> str:
    if not isinstance(unmatched_items, dict):
        return ""
    keys: List[str] = []
    for group_k in sorted(unmatched_items.keys()):
        vals = unmatched_items[group_k]
        if isinstance(vals, list):
            for item in vals:
                if item:
                    keys.append(str(item))
    return ",".join(keys)


def get_available_otas(bid: Dict[str, Any]) -> List[Tuple[str, float]]:
    otas = bid.get("pricingCompareOTAs")
    if not isinstance(otas, dict):
        return []
    avail: List[Tuple[str, float]] = []
    for k in OTA_KEYS:
        v = otas.get(k)
        if isinstance(v, (int, float)) and v > 0:
            avail.append((k, float(v)))
    return avail


def compute_saving_pct(offer_total: float, ota_price: float) -> float:
    if ota_price <= 0:
        return 0.0
    return round((ota_price - offer_total) / ota_price * 100.0, 2)


def bid_suffix_from_id(bid_id: str) -> str:
    return bid_id[4:] if bid_id.startswith("bid_") else bid_id


def weighted_choice(rng: random.Random, items: Sequence[Any], weights: Sequence[float]) -> Any:
    return rng.choices(items, weights=weights, k=1)[0]


def clamp_us(val: int, lo: int, hi: int) -> int:
    if hi < lo:
        return lo
    return max(lo, min(hi, val))


def schedule_monotone_timestamps(
    rng: random.Random,
    start_us: int,
    end_us: int,
    count: int,
    step_sec_range: Tuple[int, int] = (2, 18),
) -> List[int]:
    """
    Generate `count` strictly increasing UTC microsecond timestamps inside
    [start_us, end_us]. Uses whole-second offsets when space permits,
    and smoothly compresses to sub-second microsecond offsets in tight windows.
    """
    if count <= 0:
        return []
    if end_us < start_us:
        end_us = start_us
    span_us = end_us - start_us
    if count == 1:
        max_jitter = min(span_us, step_sec_range[1] * US_PER_SEC)
        if max_jitter >= US_PER_SEC:
            offset_sec = rng.randint(0, max_jitter // US_PER_SEC)
            return [start_us + offset_sec * US_PER_SEC]
        return [start_us]

    # Try whole-second spacing first
    min_needed_sec = count  # >= 1 sec between consecutive events
    span_sec = span_us // US_PER_SEC
    if span_sec >= min_needed_sec:
        gaps: List[int] = []
        for _ in range(count - 1):
            gaps.append(rng.randint(step_sec_range[0], step_sec_range[1]))
        total_gap = sum(gaps)
        if total_gap > span_sec:
            scale = (span_sec - 1) / max(1, total_gap)
            gaps = [max(1, int(g * scale)) for g in gaps]
            while sum(gaps) > span_sec:
                # Shrink largest gap > 1
                idx = max(range(len(gaps)), key=lambda i: gaps[i])
                if gaps[idx] <= 1:
                    break
                gaps[idx] -= 1
        # If still slightly over (edge case), compress directly
        if sum(gaps) <= span_sec:
            slack_sec = span_sec - sum(gaps)
            lead_sec = rng.randint(0, min(slack_sec, step_sec_range[1])) if slack_sec > 0 else 0
            cur = start_us + lead_sec * US_PER_SEC
            out = [cur]
            for g in gaps:
                cur += g * US_PER_SEC
                out.append(cur)
            return out

    # Sub-second fallback for ultra-tight windows (< count seconds)
    if span_us >= count:
        step = max(1, span_us // (count + 1))
        return [start_us + i * step for i in range(count)]
    return [min(end_us, start_us + i) for i in range(count)]


# ---------------------------------------------------------------------------
# Event Buffer & Counter Tracker
# ---------------------------------------------------------------------------

class RawEventEmitter:
    """Collects raw GA4 events chronologically; assigns deterministic event_uids later."""

    def __init__(self) -> None:
        self.raw_items: List[Tuple[int, int, str, str, str, str, str, Dict[str, Any]]] = []
        self._seq = 0

    def emit(
        self,
        ts_us: int,
        event_name: str,
        user_pseudo_id: str,
        platform: str,
        device_category: str,
        device_os: str,
        params: Dict[str, Any],
    ) -> None:
        if ts_us < WINDOW_START_US or ts_us >= GLOBAL_CUTOFF_US:
            raise ValueError(
                f"Clean GA4 event timestamp out of bounds: {ts_us} ({us_to_iso(ts_us)}) for {event_name}"
            )
        for prefix in FORBIDDEN_EVENT_PREFIXES:
            if event_name.startswith(prefix):
                raise ValueError(f"Forbidden GA4 event name: {event_name}")
        self._seq += 1
        self.raw_items.append(
            (ts_us, self._seq, event_name, user_pseudo_id, platform, device_category, device_os, params)
        )

    def finalize_sorted_events(self) -> List[Tuple[Dict[str, Any], Dict[str, Any]]]:
        """Sort deterministically by (event_timestamp, seq) and assign evt_YYYYMM_NNNNNNN."""
        self.raw_items.sort(key=lambda x: (x[0], x[1]))
        month_counters: Counter[str] = Counter()
        pairs: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
        for ts_us, _seq, ename, uid, plat, dcat, dos, params in self.raw_items:
            ym = us_to_yyyymm(ts_us)
            month_counters[ym] += 1
            event_uid = f"evt_{ym}_{month_counters[ym]:07d}"
            pairs.append(build_event_record(event_uid, ts_us, ename, uid, plat, dcat, dos, params))
        return pairs


# ---------------------------------------------------------------------------
# Detail Modal Journey Builder
# ---------------------------------------------------------------------------

def simulate_detail_modal_session(
    rng: random.Random,
    bid: Dict[str, Any],
    branch: Dict[str, Any],
    active_opts: List[Dict[str, Any]],
    view_session_id: str,
    ga_session_id: int,
    start_us: int,
    end_us: int,
    respond_us: int,
    expired_us: int,
    card_position: int,
    enums: Dict[str, Any],
    *,
    is_winner: bool,
    outcome_mode: str,  # "select" | "close" | "retry_select"
    depth_profile: str,  # "shallow" | "medium" | "deep" | "long_dwell"
    force_cumulative: bool = False,
    omit_active_summary: bool = False,
    inline_media_no_gallery: bool = False,
    want_ota_click: bool = False,
    want_map_interact: bool = False,
    want_review_inspect: bool = False,
    first_seen_us: int = 0,
    selected_opt_id: Optional[str] = None,
    causal_pos_fn: Optional[Any] = None,
) -> List[Tuple[int, str, Dict[str, Any]]]:
    """
    Simulate one complete detail modal session starting from `offer_browse_click`
    and `explore_stay_modal_view` through engagement actions and ending in either
    `explore_stay_select_click` or `explore_stay_modal_close` + summaries.
    Returns list of (ts_us, event_name, params_dict).
    """
    req_id = bid["customerRequest"]
    bid_id = bid["id"]
    branch_id = bid["hotelBranch"]
    offer_total = float(bid["totalPrice"])
    currency = str(bid["currency"])
    match_pct = float(bid["matchScore"]) if bid.get("matchScore") is not None else 85.0
    chosen_opt = active_opts[0]
    if selected_opt_id is not None:
        for o in active_opts:
            if o["id"] == selected_opt_id:
                chosen_opt = o
                break
    opt_id = chosen_opt["id"]

    trigger_el = rng.choice(enums["offer_browse_click_trigger_element"])
    base_common = {
        "customer_request_id": req_id,
        "hotel_bid_id": bid_id,
        "hotel_branch_id": branch_id,
        "ga_session_id": ga_session_id,
        "view_session_id": view_session_id,
    }

    # Build ordered event templates before timestamping
    planned: List[Tuple[str, Dict[str, Any]]] = []

    # 1. offer_browse_click
    planned.append(
        (
            "offer_browse_click",
            {
                **base_common,
                "trigger_element": trigger_el,
                "card_position": card_position,
                "match_rate_pct": match_pct,
                "offer_total_price": offer_total,
            },
        )
    )
    # 2. explore_stay_modal_view
    modal_view_params: Dict[str, Any] = {
        **base_common,
        "trigger_element": trigger_el,
        "star_rating": int(branch["starRating"]),
        "review_count": int(branch["reviewCount"]),
        "offer_total_price": offer_total,
        "currency": currency,
    }
    if branch.get("rating") is not None:
        modal_view_params["review_score"] = float(branch["rating"])
    planned.append(("explore_stay_modal_view", modal_view_params))

    media_clicked_count = 0
    interaction_count = 1  # modal open

    # 3. Description engagement (G06)
    desc_prob = {"shallow": 0.25, "medium": 0.55, "deep": 0.78, "long_dwell": 0.85}[depth_profile]
    if rng.random() < desc_prob:
        n_desc = 2 if (depth_profile in ("deep", "long_dwell") and rng.random() < 0.28) else 1
        for _ in range(n_desc):
            act = rng.choice(enums["explore_stay_description_engage_action_type"])
            dp: Dict[str, Any] = {
                **base_common,
                "action_type": act,
                "description_dwell_ms": rng.randint(2200, 18500),
            }
            if rng.random() < 0.72:
                dp["room_option_id"] = opt_id
            if act == "ai_translate":
                dp["target_lang"] = rng.choice(TARGET_LANGS)
            planned.append(("explore_stay_description_engage", dp))
            interaction_count += 1

    # 4. Room carousel interact inside detail modal (SUP)
    carousel_prob = {"shallow": 0.15, "medium": 0.35, "deep": 0.55, "long_dwell": 0.65}[depth_profile]
    if rng.random() < carousel_prob:
        n_car = rng.randint(1, 2)
        for ci in range(n_car):
            slide_idx = rng.randint(1, max(2, min(6, int(branch.get("mediaCount") or 5))))
            c_act = "open_gallery_from_room" if (ci == n_car - 1 and not inline_media_no_gallery and rng.random() < 0.30) else "slide_switch"
            planned.append(
                (
                    "explore_stay_room_carousel_interact",
                    {
                        **base_common,
                        "room_option_id": opt_id,
                        "slide_index": slide_idx,
                        "action_type": c_act,
                    },
                )
            )
            interaction_count += 1

    # 5. Gallery & Media clicks (G07 + SUP gallery tab switch)
    total_media = max(4, int(branch.get("mediaCount") or 10))
    if inline_media_no_gallery:
        # Media click directly without explore_stay_gallery_open
        n_clicks = rng.randint(1, 2)
        for _ in range(n_clicks):
            is_vid = rng.random() < 0.18
            m_type = "video" if is_vid else "image"
            cat = "videos" if is_vid else rng.choice(MEDIA_IMAGE_CATEGORIES)
            act = rng.choice(("video_play", "video_complete")) if is_vid else "photo_open"
            mp: Dict[str, Any] = {
                **base_common,
                "media_id": f"med_{branch_id}_{rng.randint(1, total_media):02d}",
                "media_type": m_type,
                "content_category": cat,
                "action_type": act,
                "view_duration_sec": rng.randint(3, 28) if is_vid else rng.randint(2, 12),
            }
            if cat == "rooms":
                mp["room_option_id"] = opt_id
            planned.append(("explore_stay_media_click", mp))
            media_clicked_count += 1
            interaction_count += 1
    else:
        gal_prob = {"shallow": 0.12, "medium": 0.42, "deep": 0.72, "long_dwell": 0.80}[depth_profile]
        if rng.random() < gal_prob:
            planned.append(
                (
                    "explore_stay_gallery_open",
                    {
                        **base_common,
                        "media_count": total_media,
                        "trigger_element": rng.choice(enums["explore_stay_gallery_open_trigger_element"]),
                    },
                )
            )
            interaction_count += 1
            if rng.random() < 0.52:
                tab_cat = rng.choice(GALLERY_TAB_CATEGORIES)
                planned.append(
                    (
                        "explore_stay_gallery_tab_switch",
                        {
                            **base_common,
                            "content_category": tab_cat,
                            "media_count": rng.randint(2, max(2, total_media)),
                        },
                    )
                )
                interaction_count += 1
            n_clicks = rng.randint(1, 3 if depth_profile in ("deep", "long_dwell") else 2)
            for _ in range(n_clicks):
                is_vid = rng.random() < 0.16
                m_type = "video" if is_vid else "image"
                cat = "videos" if is_vid else rng.choice(MEDIA_IMAGE_CATEGORIES)
                act = rng.choice(("video_play", "video_complete")) if is_vid else "photo_open"
                mp = {
                    **base_common,
                    "media_id": f"med_{branch_id}_{rng.randint(1, total_media):02d}",
                    "media_type": m_type,
                    "content_category": cat,
                    "action_type": act,
                    "view_duration_sec": rng.randint(4, 35) if is_vid else rng.randint(2, 11),
                }
                if cat == "rooms":
                    mp["room_option_id"] = opt_id
                planned.append(("explore_stay_media_click", mp))
                media_clicked_count += 1
                interaction_count += 1

    # 6. Map interact (G08)
    if want_map_interact:
        n_map = 2 if (depth_profile in ("deep", "long_dwell") and rng.random() < 0.30) else 1
        for _ in range(n_map):
            planned.append(
                (
                    "explore_stay_map_interact",
                    {
                        **base_common,
                        "map_action": rng.choice(enums["explore_stay_map_interact_map_action"]),
                    },
                )
            )
            interaction_count += 1

    # 7. Review inspect (G09 — ONLY when reviewCount > 0!)
    review_count = int(branch.get("reviewCount") or 0)
    if want_review_inspect and review_count > 0:
        n_rev = 2 if (depth_profile in ("deep", "long_dwell") and rng.random() < 0.25) else 1
        for _ in range(n_rev):
            planned.append(
                (
                    "explore_stay_review_inspect",
                    {
                        **base_common,
                        "review_id": f"rev_{branch_id}_{rng.randint(1, max(1, review_count)):03d}",
                        "review_count": review_count,
                    },
                )
            )
            interaction_count += 1

    # 8. OTA compare click (G10 — ONLY when pricingCompareOTAs has non-null OTAs!)
    avail_otas = get_available_otas(bid)
    if want_ota_click and avail_otas:
        n_ota = min(len(avail_otas), 2 if (depth_profile in ("deep", "long_dwell") and rng.random() < 0.35) else 1)
        chosen_otas = rng.sample(avail_otas, k=n_ota)
        for ota_code, ota_price in chosen_otas:
            planned.append(
                (
                    "explore_stay_ota_compare_click",
                    {
                        **base_common,
                        "ota_code": ota_code,
                        "ota_price": ota_price,
                        "offer_total_price": offer_total,
                        "saving_pct": compute_saving_pct(offer_total, ota_price),
                    },
                )
            )
            interaction_count += 1

    # Dwell / Scroll metrics consistent with depth_profile
    if depth_profile == "shallow":
        active_ms = rng.randint(4500, 16000)
        max_scroll = rng.randint(18, 52)
        scroll_down = rng.randint(1, 3)
        scroll_up = rng.randint(0, 1)
    elif depth_profile == "medium":
        active_ms = rng.randint(18000, 52000)
        max_scroll = rng.randint(50, 86)
        scroll_down = rng.randint(3, 7)
        scroll_up = rng.randint(1, 3)
    elif depth_profile == "deep":
        active_ms = rng.randint(45000, 98000)
        max_scroll = rng.randint(75, 100)
        scroll_down = rng.randint(5, 11)
        scroll_up = rng.randint(2, 5)
    else:  # long_dwell
        active_ms = rng.randint(68000, 175000)
        max_scroll = rng.randint(82, 100)
        scroll_down = rng.randint(7, 14)
        scroll_up = rng.randint(2, 6)

    hidden_ms = rng.randint(0, 9000) if rng.random() < 0.45 else 0
    idle_ms = rng.randint(0, 7500) if rng.random() < 0.55 else 0
    total_dwell_ms = active_ms + hidden_ms + idle_ms

    # 9. Scroll summary (SUP)
    if rng.random() < 0.88:
        planned.append(
            (
                "explore_stay_scroll_summary",
                {
                    **base_common,
                    "scroll_down_count": scroll_down,
                    "scroll_up_count": scroll_up,
                    "max_scroll_depth_pct": max_scroll,
                    "total_dwell_ms": total_dwell_ms,
                },
            )
        )

    # 10. Cumulative checkpoints / Engagement Time summary (G13)
    if not omit_active_summary:
        final_flush = "select" if outcome_mode in ("select", "retry_select") else (
            "pagehide" if rng.random() < 0.14 else "modal_close"
        )
        if force_cumulative:
            k_ckpts = rng.randint(2, 4)
            # Ensure strictly monotonically increasing active_time_ms, interaction_count, max_scroll_depth_pct
            final_active = max(active_ms, 28000)
            final_inter = max(interaction_count, k_ckpts + 3)
            final_scroll = max(max_scroll, 65)
            prev_act = 0
            prev_hid = 0
            prev_idl = 0
            prev_int = 0
            prev_scr = 0
            for seq_i in range(1, k_ckpts + 1):
                frac = seq_i / k_ckpts
                if seq_i < k_ckpts:
                    c_act = max(prev_act + 3500, int(final_active * frac))
                    c_act = min(c_act, final_active - (k_ckpts - seq_i) * 3000)
                    c_hid = prev_hid + rng.randint(0, max(1, hidden_ms // k_ckpts))
                    c_idl = prev_idl + rng.randint(0, max(1, idle_ms // k_ckpts))
                    c_int = max(prev_int + 1, int(final_inter * frac))
                    c_int = min(c_int, final_inter - (k_ckpts - seq_i))
                    c_scr = max(prev_scr + 8, int(final_scroll * frac))
                    c_scr = min(c_scr, final_scroll - (k_ckpts - seq_i) * 5)
                    f_reason = "checkpoint"
                else:
                    c_act = max(prev_act + 3000, final_active)
                    c_hid = max(prev_hid, hidden_ms)
                    c_idl = max(prev_idl, idle_ms)
                    c_int = max(prev_int + 1, final_inter)
                    c_scr = min(100, max(prev_scr + 5, final_scroll))
                    f_reason = final_flush
                prev_act, prev_hid, prev_idl, prev_int, prev_scr = c_act, c_hid, c_idl, c_int, c_scr
                planned.append(
                    (
                        "explore_stay_active_time_summary",
                        {
                            **base_common,
                            "active_time_ms": c_act,
                            "hidden_time_ms": c_hid,
                            "idle_time_ms": c_idl,
                            "interaction_count": c_int,
                            "max_scroll_depth_pct": c_scr,
                            "checkpoint_seq": seq_i,
                            "is_cumulative": 1,
                            "flush_reason": f_reason,
                        },
                    )
                )
        else:
            planned.append(
                (
                    "explore_stay_active_time_summary",
                    {
                        **base_common,
                        "active_time_ms": active_ms,
                        "hidden_time_ms": hidden_ms,
                        "idle_time_ms": idle_ms,
                        "interaction_count": interaction_count,
                        "max_scroll_depth_pct": max_scroll,
                        "checkpoint_seq": 1,
                        "is_cumulative": 1,
                        "flush_reason": final_flush,
                    },
                )
            )

    # 11. Closing or Selection event
    if outcome_mode in ("select", "retry_select"):
        n_sel = 2 if outcome_mode == "retry_select" else 1
        for s_idx in range(n_sel):
            planned.append(
                (
                    "explore_stay_select_click",
                    {
                        **base_common,
                        "room_option_id": opt_id,
                        "offer_total_price": offer_total,
                        "currency": currency,
                        "match_rate_pct": match_pct,
                        "total_dwell_ms": total_dwell_ms + s_idx * 4500,
                        "media_clicked_count": media_clicked_count,
                    },
                )
            )
    else:
        planned.append(
            (
                "explore_stay_modal_close",
                {
                    **base_common,
                    "close_method": rng.choice(enums["explore_stay_modal_close_close_method"]),
                    "total_dwell_ms": total_dwell_ms,
                    "max_scroll_depth_pct": max_scroll,
                    "media_clicked_count": media_clicked_count,
                },
            )
        )

    # Assign strictly increasing timestamps within [start_us, end_us]
    ts_list = schedule_monotone_timestamps(rng, start_us, end_us, len(planned), step_sec_range=(2, 12))
    out: List[Tuple[int, str, Dict[str, Any]]] = []
    for ts_us, (ename, p) in zip(ts_list, planned):
        if ename == "offer_browse_click":
            if causal_pos_fn is not None:
                p["card_position"] = causal_pos_fn(ts_us)[0]
            p["elapsed_since_bid_sec"] = max(0, (ts_us - respond_us) // US_PER_SEC)
            p["remaining_ttl_sec"] = max(0, (expired_us - ts_us) // US_PER_SEC)
        elif ename == "explore_stay_modal_view":
            p["elapsed_since_bid_sec"] = max(0, (ts_us - respond_us) // US_PER_SEC)
            p["remaining_ttl_sec"] = max(0, (expired_us - ts_us) // US_PER_SEC)
        elif ename == "explore_stay_select_click":
            ref_start = first_seen_us if first_seen_us > 0 else start_us
            p["decision_duration_sec"] = max(1, (ts_us - ref_start) // US_PER_SEC)
        out.append((ts_us, ename, p))
    return out


# ---------------------------------------------------------------------------
# Coverage Assignment (3-Way Missingness)
# ---------------------------------------------------------------------------

def assign_bid_coverages(
    rng: random.Random,
    bids: List[Dict[str, Any]],
    active_opts_by_bid: Dict[str, List[Dict[str, Any]]],
    superseded_opts_by_bid: Dict[str, List[Dict[str, Any]]],
    hotel_profiles: Dict[str, Dict[str, Any]],
    partial_presets: List[List[str]],
    target_range: Tuple[float, float],
) -> Dict[str, Tuple[str, List[str]]]:
    """
    Assign (coverage, measuredEvents) for every hotel_bid:
      - Unsubmitted -> ("NOT_APPLICABLE", [])
      - Resubmitted historical_room_option -> ("FULL", ["ALL_13"])
      - Submitted -> sampled from hotel's ga4_unknown_rate / ga4_partial_rate,
        then calibrated lightly if needed so overall (UNKNOWN+PARTIAL)/submitted
        lands strictly inside [target_range[0] + 0.008, target_range[1] - 0.008].
    """
    cov_map: Dict[str, Tuple[str, List[str]]] = {}
    submitted_normal_ids: List[str] = []
    unknown_ids: List[str] = []
    partial_ids: List[str] = []

    for bid in sorted(bids, key=lambda b: b["id"]):
        bid_id = bid["id"]
        active_opts = active_opts_by_bid.get(bid_id, [])
        if not is_submitted_bid(bid, active_opts):
            cov_map[bid_id] = ("NOT_APPLICABLE", [])
            continue
        # Resubmitted bids always FULL so v1/v2 historical events always emit cleanly
        if superseded_opts_by_bid.get(bid_id):
            cov_map[bid_id] = ("FULL", ["ALL_13"])
            continue
        submitted_normal_ids.append(bid_id)
        prof = hotel_profiles[bid["hotelBranch"]]
        u_rate = float(prof.get("ga4_unknown_rate", 0.05))
        p_rate = float(prof.get("ga4_partial_rate", 0.05))
        r = rng.random()
        if r < u_rate:
            cov_map[bid_id] = ("UNKNOWN", [])
            unknown_ids.append(bid_id)
        elif r < u_rate + p_rate:
            preset = list(rng.choice(partial_presets))
            cov_map[bid_id] = ("PARTIAL", preset)
            partial_ids.append(bid_id)
        else:
            cov_map[bid_id] = ("FULL", ["ALL_13"])

    total_sub = len(submitted_normal_ids) + sum(
        1 for b in bids if is_submitted_bid(b, active_opts_by_bid.get(b["id"], [])) and superseded_opts_by_bid.get(b["id"])
    )
    lo_target = target_range[0] + 0.008  # e.g. 0.108
    hi_target = target_range[1] - 0.008  # e.g. 0.142
    cur_missing = len(unknown_ids) + len(partial_ids)
    cur_rate = cur_missing / max(1, total_sub)

    if cur_rate < lo_target:
        need = int(lo_target * total_sub) - cur_missing + 10
        full_candidates = [bid_id for bid_id in submitted_normal_ids if cov_map[bid_id][0] == "FULL"]
        rng.shuffle(full_candidates)
        for idx, bid_id in enumerate(full_candidates[:need]):
            if idx % 2 == 0:
                cov_map[bid_id] = ("UNKNOWN", [])
            else:
                cov_map[bid_id] = ("PARTIAL", list(rng.choice(partial_presets)))
    elif cur_rate > hi_target:
        excess = cur_missing - int(hi_target * total_sub) + 10
        miss_candidates = unknown_ids + partial_ids
        rng.shuffle(miss_candidates)
        for bid_id in miss_candidates[:excess]:
            cov_map[bid_id] = ("FULL", ["ALL_13"])

    return cov_map


# ---------------------------------------------------------------------------
# Main Clean GA4 Generation Engine
# ---------------------------------------------------------------------------

def generate_clean_ga4(
    contract: Dict[str, Any],
    branches: Dict[str, Dict[str, Any]],
    room_configs: Dict[str, Dict[str, Any]],
    requests: List[Dict[str, Any]],
    bids: List[Dict[str, Any]],
    bid_room_options: List[Dict[str, Any]],
    bookings: List[Dict[str, Any]],
    be_manifest: Optional[Dict[str, Any]] = None,
) -> Tuple[
    List[Tuple[Dict[str, Any], Dict[str, Any]]],
    List[Dict[str, Any]],
    List[Dict[str, Any]],
    Dict[str, Any],
]:
    ga4_seed = int(contract["determinism"]["ga4_seed"])
    rng = random.Random(ga4_seed)

    ga4_rules = contract["ga4_generation_rules"]
    enums = ga4_rules["event_parameter_enum_lock"]
    cov_rules = ga4_rules["coverage_rules"]
    partial_presets = cov_rules["partial_measured_event_presets"]
    reason_codes = contract["catalogs"]["rejection_feedback_reason_codes_mock_only"]["allowed_values"]
    platform_mix = ga4_rules["platform_device_mix"]
    platform_weights = [float(x["weight"]) for x in platform_mix]

    hotel_profiles = {h["be_record"]["id"]: h["generator_profile"] for h in contract["hotels"]}

    # Optional initial_respond_at_v1 lookup from BE manifest for tighter pre-resubmit windows
    hist_v1_start_by_bid: Dict[str, int] = {}
    if isinstance(be_manifest, dict):
        for item in be_manifest.get("class_a_registry", {}).get("historical_room_option", []):
            b_id = item.get("bid_id")
            v1_ts = parse_iso_to_us(item.get("initial_respond_at_v1"))
            if b_id and v1_ts is not None:
                hist_v1_start_by_bid[b_id] = v1_ts

    # Index options & bookings
    active_opts_by_bid: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    superseded_opts_by_bid: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for opt in sorted(bid_room_options, key=lambda o: o["id"]):
        if opt.get("isSuperseded"):
            superseded_opts_by_bid[opt["hotelBid"]].append(opt)
        else:
            active_opts_by_bid[opt["hotelBid"]].append(opt)

    bids_by_req: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for b in sorted(bids, key=lambda x: (x["createdAt"], x["id"])):
        bids_by_req[b["customerRequest"]].append(b)

    booking_by_bid: Dict[str, Dict[str, Any]] = {}
    booking_by_req: Dict[str, Dict[str, Any]] = {}
    booking_us_by_req: Dict[str, int] = {}
    for bkg in sorted(bookings, key=lambda x: x["id"]):
        booking_by_bid[bkg["hotelBidId"]] = bkg
        booking_by_req[bkg["customerRequestId"]] = bkg
        bkg_ts = parse_iso_to_us(bkg["createdAt"])
        if bkg_ts is not None:
            booking_us_by_req[bkg["customerRequestId"]] = bkg_ts

    # Assign 3-way coverage
    cov_map = assign_bid_coverages(
        rng=rng,
        bids=bids,
        active_opts_by_bid=active_opts_by_bid,
        superseded_opts_by_bid=superseded_opts_by_bid,
        hotel_profiles=hotel_profiles,
        partial_presets=partial_presets,
        target_range=(
            float(cov_rules["submitted_unknown_plus_partial_target_range"][0]),
            float(cov_rules["submitted_unknown_plus_partial_target_range"][1]),
        ),
    )

    # Assign deterministic pseudonymous user_pseudo_id pool (~8,500 users across ~13k requests)
    requests_sorted = sorted(requests, key=lambda r: (r["createdAt"], r["id"]))
    user_pool_size = max(5000, int(len(requests_sorted) * 0.68))

    emitter = RawEventEmitter()
    latest_event_us_by_req: Dict[str, int] = {}
    latest_event_us_by_bid: Dict[str, int] = {}

    # Trackers for manifest / Class A registry / exact quota self-audit
    historical_registry: List[Dict[str, Any]] = []
    cumulative_sessions_meta: Dict[str, Dict[str, Any]] = {}
    multi_session_bids: Set[str] = set()

    def record_emit(
        ts_us: int,
        ename: str,
        user_id: str,
        plat: str,
        dcat: str,
        dos: str,
        params: Dict[str, Any],
        req_id: str,
        bid_id: Optional[str] = None,
    ) -> None:
        req_bkg_cap = booking_us_by_req.get(req_id)
        if req_bkg_cap is not None and ts_us > req_bkg_cap:
            raise ValueError(
                f"GA4-CAUSAL-01 violation on {req_id}/{bid_id} {ename}: "
                f"event {us_to_iso(ts_us)} > booking {us_to_iso(req_bkg_cap)}"
            )
        emitter.emit(ts_us, ename, user_id, plat, dcat, dos, params)
        if ts_us > latest_event_us_by_req.get(req_id, 0):
            latest_event_us_by_req[req_id] = ts_us
        if bid_id is not None and ts_us > latest_event_us_by_bid.get(bid_id, 0):
            latest_event_us_by_bid[bid_id] = ts_us

    def emit_if_measured(
        bid_id: str,
        req_id: str,
        ts_us: int,
        ename: str,
        user_id: str,
        plat: str,
        dcat: str,
        dos: str,
        params: Dict[str, Any],
        allowed_events: Optional[Set[str]],
    ) -> bool:
        if allowed_events is not None and ename not in allowed_events:
            return False
        record_emit(ts_us, ename, user_id, plat, dcat, dos, params, req_id, bid_id)
        return True

    # Counters to guarantee generous satisfaction of rarer floors (e.g. cumulative checkpoints,
    # browse without modal, direct select without impression, room switch return, etc.)
    cum_ckpt_assigned = 0
    multi_no_win_req_counter = 0

    for req_idx, req in enumerate(requests_sorted):
        req_id = req["id"]
        req_status = req["requestStatus"]
        req_created_us = parse_iso_to_us(req["createdAt"])
        assert req_created_us is not None
        req_expired_us = parse_iso_to_us(req.get("expiredAt")) or (req_created_us + 7200 * US_PER_SEC)

        req_bids = bids_by_req.get(req_id, [])
        submitted_bids = [b for b in req_bids if is_submitted_bid(b, active_opts_by_bid.get(b["id"], []))]

        if not submitted_bids:
            continue

        # Consistent pseudonymous user + platform/device for this request
        user_num = (rng.randint(1, user_pool_size) if req_idx % 3 == 0 else (req_idx % user_pool_size) + 1)
        user_id = f"usr_{user_num:06d}"
        pdev = weighted_choice(rng, platform_mix, platform_weights)
        plat, dcat, dos = pdev["platform"], pdev["device_category"], pdev["device_os"]

        # Sort submitted bids by respondAt (earliest arrival first)
        submitted_bids.sort(key=lambda b: (parse_iso_to_us(b["respondAt"]) or 0, b["id"]))

        # Precompute exact causal metadata per submitted bid on this request
        sub_meta: List[Tuple[Dict[str, Any], int, int, int, Optional[int]]] = []
        resub_v2_max_us = 0
        req_has_resub = False
        for sb in submitted_bids:
            sb_r = parse_iso_to_us(sb["respondAt"]) or req_created_us
            sb_init_r = hist_v1_start_by_bid.get(sb["id"], sb_r)
            sb_e = parse_iso_to_us(sb.get("expiredAt")) or (sb_r + 3600 * US_PER_SEC)
            sb_c = parse_iso_to_us(sb.get("cancelledAt")) if sb.get("bidStatus") == "cancelledByHotel" else None
            sub_meta.append((sb, sb_r, sb_init_r, sb_e, sb_c))
            if superseded_opts_by_bid.get(sb["id"]):
                req_has_resub = True
                if sb_r > resub_v2_max_us:
                    resub_v2_max_us = sb_r

        def compute_causal_pos_and_total(ts_us: int, target_bid_id: str, use_rerank: bool) -> Tuple[int, int]:
            avail_bids = [sb for sb, sb_r, _, _, _ in sub_meta if sb_r <= ts_us]
            tot = len(avail_bids)
            if tot == 0:
                raise ValueError(f"GA4-POS-01: 0 available bids at {us_to_iso(ts_us)} for {target_bid_id}")
            arrival_ids = [sb["id"] for sb in avail_bids]
            if target_bid_id not in arrival_ids:
                raise ValueError(f"GA4-POS-01: bid {target_bid_id} not yet available at {us_to_iso(ts_us)}")
            if not use_rerank or tot == 1:
                pos = arrival_ids.index(target_bid_id) + 1
            else:
                rerank_ids = [
                    sb["id"]
                    for sb in sorted(
                        avail_bids,
                        key=lambda x: (-(float(x.get("matchScore") or 0.0)), float(x.get("totalPrice") or 0.0), x["id"]),
                    )
                ]
                if rerank_ids == arrival_ids:
                    rerank_ids = list(reversed(arrival_ids))
                pos = rerank_ids.index(target_bid_id) + 1
            return pos, tot

        # Identify winner & request-level booking cap ([G2-B02])
        winner_bid_id: Optional[str] = None
        req_booking = booking_by_req.get(req_id)
        req_booking_us = booking_us_by_req.get(req_id)
        if req_booking is not None and req_booking["hotelBidId"] in {b["id"] for b in submitted_bids}:
            winner_bid_id = req_booking["hotelBidId"]
        else:
            for b in submitted_bids:
                if b["bidStatus"] == "accepted":
                    winner_bid_id = b["id"]
                    break

        is_no_winner_req = (winner_bid_id is None) and (req_status != "open")
        is_multi_offer_no_winner = is_no_winner_req and (len(submitted_bids) >= 2)
        no_winner_high_interaction_mode = False
        if is_multi_offer_no_winner:
            multi_no_win_req_counter += 1
            # Deterministic ~55% high-interaction vs ~45% zero/low-interaction split
            no_winner_high_interaction_mode = (multi_no_win_req_counter % 20) < 11

        # Determine request-level session 1 start
        earliest_resp_us = sub_meta[0][1]
        if earliest_resp_us >= GLOBAL_CUTOFF_US - 2 * US_PER_SEC:
            continue

        ga_session_1 = max(req_created_us // US_PER_SEC, (earliest_resp_us // US_PER_SEC) - rng.randint(5, 45))

        # Request-level offer_listing_view (Session 1) — strictly capped at req_booking_us & exact causal counts!
        has_measurable_bid = any(cov_map[b["id"]][0] != "UNKNOWN" for b in submitted_bids)
        lv_upper_us = GLOBAL_CUTOFF_US - US_PER_SEC
        if req_booking_us is not None:
            lv_upper_us = min(lv_upper_us, req_booking_us)
        lv_min_us = resub_v2_max_us if (req_has_resub and resub_v2_max_us <= lv_upper_us) else earliest_resp_us
        if (
            has_measurable_bid
            and lv_min_us <= lv_upper_us
            and not (is_multi_offer_no_winner and not no_winner_high_interaction_mode and rng.random() < 0.35)
        ):
            # Vary listing view time across arrival spread (so listing views see 1..N offers realistically)
            lv_ts_us = clamp_us(
                lv_min_us + rng.randint(1, 12) * US_PER_SEC,
                lv_min_us,
                lv_upper_us,
            )
            arrived_at_lv = [sb for sb, sb_r, _, _, _ in sub_meta if sb_r <= lv_ts_us]
            if arrived_at_lv:
                active_at_lv = [
                    sb for sb, sb_r, _, sb_e, sb_c in sub_meta
                    if sb_r <= lv_ts_us and sb_e > lv_ts_us and (sb_c is None or sb_c > lv_ts_us)
                ]
                avg_m = round(
                    sum(float(sb.get("matchScore") or 80.0) for sb in arrived_at_lv) / len(arrived_at_lv),
                    2,
                )
                record_emit(
                    lv_ts_us,
                    "offer_listing_view",
                    user_id,
                    plat,
                    dcat,
                    dos,
                    {
                        "customer_request_id": req_id,
                        "ga_session_id": ga_session_1,
                        "request_tab_index": rng.choices([1, 2, 3], weights=[0.78, 0.16, 0.06], k=1)[0],
                        "total_offers_count": len(arrived_at_lv),
                        "active_offers_count": len(active_at_lv),
                        "avg_match_rate_pct": avg_m,
                    },
                    req_id,
                    None,
                )

        # Process each submitted bid
        for b_idx, bid in enumerate(submitted_bids):
            bid_id = bid["id"]
            branch_id = bid["hotelBranch"]
            branch = branches[branch_id]
            active_opts = active_opts_by_bid[bid_id]
            superseded_opts = superseded_opts_by_bid.get(bid_id, [])

            cov, measured_list = cov_map[bid_id]
            if cov == "UNKNOWN" or cov == "NOT_APPLICABLE":
                continue
            allowed_events: Optional[Set[str]] = None if cov == "FULL" else set(measured_list)

            bid_created_us = parse_iso_to_us(bid["createdAt"]) or req_created_us
            respond_us = parse_iso_to_us(bid["respondAt"])
            assert respond_us is not None
            expired_us = parse_iso_to_us(bid.get("expiredAt")) or (respond_us + 3600 * US_PER_SEC)
            cancelled_us = parse_iso_to_us(bid.get("cancelledAt"))

            # Determine safe upper bound for normal (non-expired) bid events ([G2-B02]: cap ALL peers at req_booking_us!)
            upper_us = min(expired_us - US_PER_SEC, GLOBAL_CUTOFF_US - US_PER_SEC)
            if req_booking_us is not None:
                upper_us = min(upper_us, req_booking_us)
            if cancelled_us is not None and bid["bidStatus"] == "cancelledByHotel":
                upper_us = min(upper_us, cancelled_us - US_PER_SEC)

            # ---------------------------------------------------------------
            # A. Class A: Valid Historical Pre-Resubmit v1 Events ([B-01])
            # Strictly within [initial_respond_at_v1, v1.supersededAt), ONLY events
            # carrying v1 room_option_id (offer_card_photo_slide, plus
            # offer_room_option_switch iff len(v1_opts) >= 2).
            # ---------------------------------------------------------------
            if superseded_opts:
                sup_at_us = parse_iso_to_us(superseded_opts[0].get("supersededAt")) or respond_us
                v1_init_us = hist_v1_start_by_bid.get(bid_id, bid_created_us)
                v1_lo = max(bid_created_us + US_PER_SEC, v1_init_us + US_PER_SEC)
                v1_hi = min(sup_at_us - US_PER_SEC, GLOBAL_CUTOFF_US - US_PER_SEC)
                if req_booking_us is not None:
                    v1_hi = min(v1_hi, req_booking_us)
                if v1_hi < v1_lo:
                    v1_lo = bid_created_us + US_PER_SEC
                if v1_hi >= v1_lo:
                    v1_plan: List[Tuple[str, Dict[str, Any]]] = []
                    v1_opt0 = superseded_opts[0]
                    v1_ga_sess = max(req_created_us // US_PER_SEC, (v1_lo // US_PER_SEC) - 5)
                    v1_plan.append(
                        (
                            "offer_card_photo_slide",
                            {
                                "customer_request_id": req_id,
                                "hotel_bid_id": bid_id,
                                "hotel_branch_id": branch_id,
                                "room_option_id": v1_opt0["id"],
                                "ga_session_id": v1_ga_sess,
                                "slide_index": 1,
                                "direction": "next",
                            },
                        )
                    )
                    v1_plan.append(
                        (
                            "offer_card_photo_slide",
                            {
                                "customer_request_id": req_id,
                                "hotel_bid_id": bid_id,
                                "hotel_branch_id": branch_id,
                                "room_option_id": v1_opt0["id"],
                                "ga_session_id": v1_ga_sess,
                                "slide_index": 2,
                                "direction": "next",
                            },
                        )
                    )
                    if len(superseded_opts) >= 2:
                        v1_opt1 = superseded_opts[1]
                        rc1 = room_configs.get(v1_opt1["roomOptions"][0], {})
                        v1_plan.append(
                            (
                                "offer_room_option_switch",
                                {
                                    "customer_request_id": req_id,
                                    "hotel_bid_id": bid_id,
                                    "hotel_branch_id": branch_id,
                                    "room_option_id": v1_opt1["id"],
                                    "ga_session_id": v1_ga_sess,
                                    "room_option_index": 2,
                                    "room_type_key": rc1.get("roomType", "deluxe"),
                                },
                            )
                        )
                    v1_ts_list = schedule_monotone_timestamps(rng, v1_lo, v1_hi, len(v1_plan), (2, 15))
                    for ts_u, (en, prm) in zip(v1_ts_list, v1_plan):
                        record_emit(ts_u, en, user_id, plat, dcat, dos, prm, req_id, bid_id)

                    historical_registry.append(
                        {
                            "bid_id": bid_id,
                            "request_id": req_id,
                            "superseded_at": superseded_opts[0].get("supersededAt"),
                            "v1_room_option_ids": [o["id"] for o in superseded_opts],
                            "v2_room_option_ids": [o["id"] for o in active_opts],
                            "v1_event_count": len(v1_plan),
                        }
                    )

            # On the 24 requests with a manual-resubmitted bid, keep normal peer impressions/browse
            # strictly outside [v1_init, v2_respondAt) so BE-only and manifest avail_at_ts match 100%
            effective_start_us = respond_us
            if req_has_resub and not superseded_opts and respond_us < resub_v2_max_us:
                if resub_v2_max_us <= upper_us - 2 * US_PER_SEC:
                    effective_start_us = resub_v2_max_us
                else:
                    # Skip peer normal events on this rare resubmitted request if window ends before v2
                    continue

            # Skip normal events if window is invalid or already at cap/cutoff
            if upper_us <= effective_start_us + US_PER_SEC:
                # Emit post-expiry impression (is_expired=1) ONLY on non-awarded expired bids!
                if (
                    req_booking_us is None
                    and bid["bidStatus"] == "expired"
                    and expired_us < GLOBAL_CUTOFF_US - 15 * US_PER_SEC
                    and (not req_has_resub or expired_us >= resub_v2_max_us)
                    and rng.random() < 0.25
                ):
                    exp_ts = min(expired_us + rng.randint(5, 300) * US_PER_SEC, GLOBAL_CUTOFF_US - US_PER_SEC)
                    c_pos, c_tot = compute_causal_pos_and_total(exp_ts, bid_id, use_rerank=False)
                    emit_if_measured(
                        bid_id,
                        req_id,
                        exp_ts,
                        "offer_card_impression",
                        user_id,
                        plat,
                        dcat,
                        dos,
                        {
                            "customer_request_id": req_id,
                            "hotel_bid_id": bid_id,
                            "hotel_branch_id": branch_id,
                            "ga_session_id": ga_session_1,
                            "card_position": c_pos,
                            "total_offers_count": c_tot,
                            "is_auto_bid": 1 if bid.get("isAutoBid") else 0,
                            "match_rate_pct": float(bid.get("matchScore") or 80.0),
                            "offer_total_price": float(bid["totalPrice"]),
                            "currency": str(bid["currency"]),
                            "is_expired": 1,
                            "visible_pct": rng.randint(60, 100),
                            "visible_duration_ms": rng.randint(1200, 4000),
                            "is_qualified_impression": 1,
                        },
                        allowed_events,
                    )
                continue

            is_winner = (bid_id == winner_bid_id)
            offer_total = float(bid["totalPrice"])
            currency = str(bid["currency"])
            match_pct = float(bid.get("matchScore") or 85.0)
            is_auto_int = 1 if bid.get("isAutoBid") else 0
            avail_otas = get_available_otas(bid)
            has_multi_opts = len(active_opts) >= 2
            is_rated = int(branch.get("reviewCount") or 0) > 0
            bid_suffix = bid_suffix_from_id(bid_id)

            # ---------------------------------------------------------------
            # B. Choose Behavioral Archetype per Bid (Rich & Non-Cookie-Cutter)
            # ---------------------------------------------------------------
            if superseded_opts:
                # Guarantee every manual-resubmitted bid also emits post-resubmit v2 room-option events!
                archetype = "card_interact_then_direct_select" if is_winner else "card_interact_no_detail"
            elif req_status == "open":
                # Open near cutoff: mix of 0 events, impression-only, or active browse
                r_open = rng.random()
                if r_open < 0.30:
                    archetype = "zero_event"
                elif r_open < 0.78:
                    archetype = "impression_only"
                else:
                    archetype = "detail_close_shallow"
            elif is_winner:
                r_w = rng.random()
                if r_w < 0.055:
                    archetype = "direct_select_no_impression"
                elif r_w < 0.175:
                    archetype = "low_interaction_direct_select"
                elif r_w < 0.285:
                    archetype = "card_interact_then_direct_select"
                elif r_w < 0.775:
                    archetype = "detail_then_select"
                elif r_w < 0.905:
                    archetype = "detail_close_then_card_select"
                else:
                    archetype = "multi_session_revisit_win"
            elif is_multi_offer_no_winner and not no_winner_high_interaction_mode:
                # Zero or impression-only low interaction cohort on multi-offer no-winner requests
                r_lo = rng.random()
                if r_lo < 0.42:
                    archetype = "zero_event"
                else:
                    archetype = "impression_only_low"
            else:
                # Non-winning submitted offers (losing to another winner OR active no-winner)
                r_l = rng.random()
                # Never emit zero_event on resubmitted bids so v2 events always exist
                if not superseded_opts and r_l < 0.115:
                    archetype = "zero_event"
                elif r_l < 0.315:
                    archetype = "impression_only"
                elif r_l < 0.425:
                    archetype = "card_interact_no_detail"
                elif r_l < 0.460:
                    archetype = "browse_click_no_modal"
                elif r_l < 0.725:
                    archetype = "detail_explore_close"
                elif r_l < 0.805:
                    archetype = "reject_attempt_only"
                elif r_l < 0.910 and bid["bidStatus"] in ("rejected", "expired"):
                    archetype = "reject_confirm"
                elif r_l < 0.960 and not is_winner:
                    archetype = "selected_without_award"
                else:
                    archetype = "multi_session_revisit_loss"

            if archetype == "zero_event":
                continue

            # Helper to emit offer_card_impression with exact causal total_offers_count & card_position at ts_us
            def make_imp_params(
                ts_us: int,
                ga_sess: int,
                use_rerank: bool = False,
                unqualified: bool = False,
            ) -> Dict[str, Any]:
                pos, tot_cnt = compute_causal_pos_and_total(ts_us, bid_id, use_rerank=use_rerank)
                expired_flag = 1 if ts_us >= expired_us else 0
                if unqualified:
                    if rng.random() < 0.5:
                        vp = rng.randint(15, 48)
                        vd = rng.randint(600, 2200)
                    else:
                        vp = rng.randint(50, 95)
                        vd = rng.randint(180, 920)
                    qual = 0
                else:
                    vp = rng.randint(55, 100)
                    vd = rng.randint(1050, 5800)
                    qual = 1
                return {
                    "customer_request_id": req_id,
                    "hotel_bid_id": bid_id,
                    "hotel_branch_id": branch_id,
                    "ga_session_id": ga_sess,
                    "card_position": pos,
                    "total_offers_count": tot_cnt,
                    "is_auto_bid": is_auto_int,
                    "match_rate_pct": match_pct,
                    "offer_total_price": offer_total,
                    "currency": currency,
                    "is_expired": expired_flag,
                    "visible_pct": vp,
                    "visible_duration_ms": vd,
                    "is_qualified_impression": qual,
                }

            # Helper to emit card-level interactions (photo slides, room switch, OTA expand)
            def build_card_interactions(
                ga_sess: int,
                do_photo_slide: bool,
                do_room_switch: bool,
                do_ota_expand: bool,
            ) -> Tuple[List[Tuple[str, Dict[str, Any]]], str]:
                evts: List[Tuple[str, Dict[str, Any]]] = []
                cur_opt = active_opts[0]
                max_slide = max(3, min(7, int(branch.get("mediaCount") or 5)))

                if do_photo_slide:
                    # Include sliding forward AND sliding back to a previously viewed slide_index (1-based)
                    if rng.random() < 0.36:
                        seq_slides = [(1, "next"), (2, "next"), (3, "next"), (2, "prev")]
                    elif rng.random() < 0.5:
                        seq_slides = [(1, "next"), (2, "next")]
                    else:
                        seq_slides = [(rng.randint(1, max_slide), rng.choice(("next", "dot")))]
                    for s_idx, s_dir in seq_slides:
                        evts.append(
                            (
                                "offer_card_photo_slide",
                                {
                                    "customer_request_id": req_id,
                                    "hotel_bid_id": bid_id,
                                    "hotel_branch_id": branch_id,
                                    "room_option_id": cur_opt["id"],
                                    "ga_session_id": ga_sess,
                                    "slide_index": min(s_idx, max_slide),  # strictly 1-based >= 1
                                    "direction": s_dir,
                                },
                            )
                        )

                if do_room_switch and has_multi_opts:
                    # Strictly ONLY when len(active_opts) >= 2!
                    # Include return-to-prior patterns ([2, 1, 2] or [2, 3, 2]) so BOTH
                    # default-1-assumed and explicit-event-stream-repeat validators count returns.
                    if rng.random() < 0.52:
                        if len(active_opts) >= 3 and rng.random() < 0.50:
                            opt_indices = [2, 3, 2]
                        else:
                            opt_indices = [2, 1, 2]
                    elif len(active_opts) >= 3 and rng.random() < 0.45:
                        opt_indices = [2, 3]
                    else:
                        opt_indices = [2, 1] if rng.random() < 0.50 else [2]
                    for oi in opt_indices:
                        target_opt = active_opts[oi - 1]
                        cur_opt = target_opt
                        rc_id = target_opt["roomOptions"][0]
                        rt_key = room_configs.get(rc_id, {}).get("roomType", "deluxe")
                        evts.append(
                            (
                                "offer_room_option_switch",
                                {
                                    "customer_request_id": req_id,
                                    "hotel_bid_id": bid_id,
                                    "hotel_branch_id": branch_id,
                                    "room_option_id": target_opt["id"],
                                    "ga_session_id": ga_sess,
                                    "room_option_index": oi,  # 1-based
                                    "room_type_key": rt_key,
                                },
                            )
                        )

                if do_ota_expand and avail_otas:
                    first_ota_price = avail_otas[0][1]
                    sav = compute_saving_pct(offer_total, first_ota_price)
                    evts.append(
                        (
                            "offer_card_ota_expand",
                            {
                                "customer_request_id": req_id,
                                "hotel_bid_id": bid_id,
                                "hotel_branch_id": branch_id,
                                "ga_session_id": ga_sess,
                                "action_type": "expand_badges",
                                "saving_pct": sav,
                            },
                        )
                    )
                    if rng.random() < 0.30:
                        evts.append(
                            (
                                "offer_card_ota_expand",
                                {
                                    "customer_request_id": req_id,
                                    "hotel_bid_id": bid_id,
                                    "hotel_branch_id": branch_id,
                                    "ga_session_id": ga_sess,
                                    "action_type": "collapse_badges",
                                    "saving_pct": sav,
                                },
                            )
                        )
                return evts, cur_opt["id"]

            # Available duration for this bid
            avail_us = upper_us - effective_start_us
            win_start_us = effective_start_us + min(avail_us // 10, rng.randint(1, 20) * US_PER_SEC)
            win_start_us = clamp_us(win_start_us, effective_start_us, upper_us)

            # ---------------------------------------------------------------
            # Execute Selected Archetype
            # ---------------------------------------------------------------

            if archetype == "direct_select_no_impression":
                # Direct card select WITHOUT any prior offer_card_impression!
                sel_ts = clamp_us(
                    win_start_us + rng.randint(3, 35) * US_PER_SEC,
                    effective_start_us,
                    upper_us,
                )
                sel_opt_id = active_opts[0]["id"]
                emit_if_measured(
                    bid_id,
                    req_id,
                    sel_ts,
                    "offer_card_select_click",
                    user_id,
                    plat,
                    dcat,
                    dos,
                    {
                        "customer_request_id": req_id,
                        "hotel_bid_id": bid_id,
                        "hotel_branch_id": branch_id,
                        "room_option_id": sel_opt_id,
                        "ga_session_id": ga_session_1,
                        "offer_total_price": offer_total,
                        "currency": currency,
                        "match_rate_pct": match_pct,
                        "decision_duration_sec": max(1, (sel_ts - respond_us) // US_PER_SEC),
                        "was_detail_viewed": 0,
                        "browse_count_before_select": 0,
                    },
                    allowed_events,
                )

            elif archetype == "low_interaction_direct_select":
                # 1 impression -> immediate direct select (low_interaction_wins + direct_select_wins)
                ts_pair = schedule_monotone_timestamps(rng, win_start_us, upper_us, 2, (3, 25))
                emit_if_measured(
                    bid_id,
                    req_id,
                    ts_pair[0],
                    "offer_card_impression",
                    user_id,
                    plat,
                    dcat,
                    dos,
                    make_imp_params(ts_pair[0], ga_session_1, use_rerank=False, unqualified=False),
                    allowed_events,
                )
                emit_if_measured(
                    bid_id,
                    req_id,
                    ts_pair[1],
                    "offer_card_select_click",
                    user_id,
                    plat,
                    dcat,
                    dos,
                    {
                        "customer_request_id": req_id,
                        "hotel_bid_id": bid_id,
                        "hotel_branch_id": branch_id,
                        "room_option_id": active_opts[0]["id"],
                        "ga_session_id": ga_session_1,
                        "offer_total_price": offer_total,
                        "currency": currency,
                        "match_rate_pct": match_pct,
                        "decision_duration_sec": max(1, (ts_pair[1] - ts_pair[0]) // US_PER_SEC),
                        "was_detail_viewed": 0,
                        "browse_count_before_select": 0,
                    },
                    allowed_events,
                )

            elif archetype == "card_interact_then_direct_select":
                card_evts, chosen_opt_id = build_card_interactions(
                    ga_session_1,
                    do_photo_slide=(True if superseded_opts else (rng.random() < 0.72)),
                    do_room_switch=(has_multi_opts and (True if superseded_opts else (rng.random() < 0.65))),
                    do_ota_expand=(bool(avail_otas) and rng.random() < 0.42),
                )
                is_retry = (rng.random() < 0.05)
                n_ev = 1 + len(card_evts) + (2 if is_retry else 1)
                ts_all = schedule_monotone_timestamps(rng, win_start_us, upper_us, n_ev, (2, 16))
                emit_if_measured(
                    bid_id,
                    req_id,
                    ts_all[0],
                    "offer_card_impression",
                    user_id,
                    plat,
                    dcat,
                    dos,
                    make_imp_params(ts_all[0], ga_session_1, use_rerank=False, unqualified=False),
                    allowed_events,
                )
                ptr = 1
                for ce_name, ce_params in card_evts:
                    emit_if_measured(bid_id, req_id, ts_all[ptr], ce_name, user_id, plat, dcat, dos, ce_params, allowed_events)
                    ptr += 1
                for _ in range(2 if is_retry else 1):
                    emit_if_measured(
                        bid_id,
                        req_id,
                        ts_all[ptr],
                        "offer_card_select_click",
                        user_id,
                        plat,
                        dcat,
                        dos,
                        {
                            "customer_request_id": req_id,
                            "hotel_bid_id": bid_id,
                            "hotel_branch_id": branch_id,
                            "room_option_id": chosen_opt_id,
                            "ga_session_id": ga_session_1,
                            "offer_total_price": offer_total,
                            "currency": currency,
                            "match_rate_pct": match_pct,
                            "decision_duration_sec": max(1, (ts_all[ptr] - ts_all[0]) // US_PER_SEC),
                            "was_detail_viewed": 0,
                            "browse_count_before_select": 0,
                        },
                        allowed_events,
                    )
                    ptr += 1

            elif archetype in ("impression_only", "impression_only_low"):
                # 1..4 impressions; includes unqualified impressions & natural causal position shifts & high_impression_loses
                if archetype == "impression_only_low":
                    n_imps = 1
                else:
                    n_imps = rng.choices([1, 2, 3, 4], weights=[0.32, 0.24, 0.28, 0.16], k=1)[0]
                # Spread impressions across the available pre-award/pre-expiry window so peers arrive between imp #1 and imp #2+
                ts_list = schedule_monotone_timestamps(
                    rng,
                    win_start_us,
                    upper_us,
                    n_imps,
                    (max(8, (upper_us - win_start_us) // (max(2, n_imps + 1) * US_PER_SEC)), max(25, (upper_us - win_start_us) // (max(1, n_imps) * US_PER_SEC))),
                )
                for i_k, ts_u in enumerate(ts_list):
                    unq = (i_k == 0 and rng.random() < 0.20)
                    emit_if_measured(
                        bid_id,
                        req_id,
                        ts_u,
                        "offer_card_impression",
                        user_id,
                        plat,
                        dcat,
                        dos,
                        make_imp_params(ts_u, ga_session_1, use_rerank=(i_k >= 1), unqualified=unq),
                        allowed_events,
                    )
                # Occasional post-expiry impression (is_expired=1) ONLY on non-awarded expired bids!
                if (
                    req_booking_us is None
                    and bid["bidStatus"] == "expired"
                    and expired_us < GLOBAL_CUTOFF_US - 15 * US_PER_SEC
                    and (not req_has_resub or expired_us >= resub_v2_max_us)
                    and rng.random() < 0.18
                ):
                    exp_ts = min(expired_us + rng.randint(10, 600) * US_PER_SEC, GLOBAL_CUTOFF_US - US_PER_SEC)
                    emit_if_measured(
                        bid_id,
                        req_id,
                        exp_ts,
                        "offer_card_impression",
                        user_id,
                        plat,
                        dcat,
                        dos,
                        make_imp_params(exp_ts, ga_session_1, use_rerank=True, unqualified=False),
                        allowed_events,
                    )

            elif archetype == "card_interact_no_detail":
                card_evts, _ = build_card_interactions(
                    ga_session_1,
                    do_photo_slide=(True if superseded_opts else (rng.random() < 0.85)),
                    do_room_switch=(has_multi_opts and (True if superseded_opts else (rng.random() < 0.72))),
                    do_ota_expand=(bool(avail_otas) and rng.random() < 0.45),
                )
                n_imps = rng.choices([1, 2, 3], weights=[0.42, 0.36, 0.22], k=1)[0]
                ts_all = schedule_monotone_timestamps(rng, win_start_us, upper_us, n_imps + len(card_evts), (5, 45))
                for ik in range(n_imps):
                    emit_if_measured(
                        bid_id,
                        req_id,
                        ts_all[ik],
                        "offer_card_impression",
                        user_id,
                        plat,
                        dcat,
                        dos,
                        make_imp_params(ts_all[ik], ga_session_1, use_rerank=(ik >= 1), unqualified=(ik == 0 and rng.random() < 0.12)),
                        allowed_events,
                    )
                for offset, (ce_name, ce_params) in enumerate(card_evts):
                    emit_if_measured(bid_id, req_id, ts_all[n_imps + offset], ce_name, user_id, plat, dcat, dos, ce_params, allowed_events)

            elif archetype == "browse_click_no_modal":
                # Clicks Browse/thumbnail -> offer_browse_click fires, NO explore_stay_modal_view!
                ts_pair = schedule_monotone_timestamps(rng, win_start_us, upper_us, 2, (4, 30))
                emit_if_measured(
                    bid_id,
                    req_id,
                    ts_pair[0],
                    "offer_card_impression",
                    user_id,
                    plat,
                    dcat,
                    dos,
                    make_imp_params(ts_pair[0], ga_session_1, use_rerank=False),
                    allowed_events,
                )
                vs_id = f"vs_{bid_suffix}_1"
                bc_pos, _ = compute_causal_pos_and_total(ts_pair[1], bid_id, use_rerank=False)
                emit_if_measured(
                    bid_id,
                    req_id,
                    ts_pair[1],
                    "offer_browse_click",
                    user_id,
                    plat,
                    dcat,
                    dos,
                    {
                        "customer_request_id": req_id,
                        "hotel_bid_id": bid_id,
                        "hotel_branch_id": branch_id,
                        "ga_session_id": ga_session_1,
                        "view_session_id": vs_id,
                        "trigger_element": rng.choice(enums["offer_browse_click_trigger_element"]),
                        "card_position": bc_pos,
                        "match_rate_pct": match_pct,
                        "offer_total_price": offer_total,
                        "elapsed_since_bid_sec": max(0, (ts_pair[1] - respond_us) // US_PER_SEC),
                        "remaining_ttl_sec": max(0, (expired_us - ts_pair[1]) // US_PER_SEC),
                    },
                    allowed_events,
                )

            elif archetype in ("detail_then_select", "detail_explore_close", "detail_close_shallow", "detail_close_then_card_select", "selected_without_award"):
                # Split window into pre-modal card actions + modal session (+ optional card select after close)
                span_us = upper_us - win_start_us
                pre_end = win_start_us + int(span_us * 0.25)
                modal_start = max(pre_end + US_PER_SEC, win_start_us + US_PER_SEC)
                modal_end = win_start_us + int(span_us * (0.85 if archetype == "detail_close_then_card_select" else 0.98))
                if modal_end <= modal_start:
                    modal_start = win_start_us
                    modal_end = upper_us

                # Pre-modal impressions + optional card interact
                do_card_pre = rng.random() < 0.42
                card_evts, chosen_opt_id = build_card_interactions(
                    ga_session_1,
                    do_photo_slide=(do_card_pre and rng.random() < 0.70),
                    do_room_switch=(has_multi_opts and rng.random() < 0.55),
                    do_ota_expand=(bool(avail_otas) and rng.random() < 0.28),
                )
                n_imps = 1 if is_winner else rng.choices([1, 2, 3], weights=[0.46, 0.32, 0.22], k=1)[0]
                # For selected_without_award, occasionally do direct card select without modal (~35%)
                if archetype == "selected_without_award" and rng.random() < 0.35:
                    no_imp_direct = (rng.random() < 0.25)
                    if no_imp_direct:
                        sel_ts = clamp_us(win_start_us + rng.randint(5, 45) * US_PER_SEC, effective_start_us, upper_us)
                        emit_if_measured(
                            bid_id,
                            req_id,
                            sel_ts,
                            "offer_card_select_click",
                            user_id,
                            plat,
                            dcat,
                            dos,
                            {
                                "customer_request_id": req_id,
                                "hotel_bid_id": bid_id,
                                "hotel_branch_id": branch_id,
                                "room_option_id": chosen_opt_id,
                                "ga_session_id": ga_session_1,
                                "offer_total_price": offer_total,
                                "currency": currency,
                                "match_rate_pct": match_pct,
                                "decision_duration_sec": max(1, (sel_ts - respond_us) // US_PER_SEC),
                                "was_detail_viewed": 0,
                                "browse_count_before_select": 0,
                            },
                            allowed_events,
                        )
                    else:
                        ts_s = schedule_monotone_timestamps(rng, win_start_us, upper_us, 2, (4, 30))
                        emit_if_measured(
                            bid_id,
                            req_id,
                            ts_s[0],
                            "offer_card_impression",
                            user_id,
                            plat,
                            dcat,
                            dos,
                            make_imp_params(ts_s[0], ga_session_1, use_rerank=False),
                            allowed_events,
                        )
                        emit_if_measured(
                            bid_id,
                            req_id,
                            ts_s[1],
                            "offer_card_select_click",
                            user_id,
                            plat,
                            dcat,
                            dos,
                            {
                                "customer_request_id": req_id,
                                "hotel_bid_id": bid_id,
                                "hotel_branch_id": branch_id,
                                "room_option_id": chosen_opt_id,
                                "ga_session_id": ga_session_1,
                                "offer_total_price": offer_total,
                                "currency": currency,
                                "match_rate_pct": match_pct,
                                "decision_duration_sec": max(1, (ts_s[1] - ts_s[0]) // US_PER_SEC),
                                "was_detail_viewed": 0,
                                "browse_count_before_select": 0,
                            },
                            allowed_events,
                        )
                    continue

                pre_ts = schedule_monotone_timestamps(
                    rng, win_start_us, max(win_start_us, modal_start - US_PER_SEC), n_imps + len(card_evts), (2, 18)
                )
                first_seen_us = pre_ts[0]
                for ik in range(n_imps):
                    emit_if_measured(
                        bid_id,
                        req_id,
                        pre_ts[ik],
                        "offer_card_impression",
                        user_id,
                        plat,
                        dcat,
                        dos,
                        make_imp_params(pre_ts[ik], ga_session_1, use_rerank=(ik >= 1), unqualified=(ik == 0 and not is_winner and rng.random() < 0.08)),
                        allowed_events,
                    )
                for offset, (ce_name, ce_params) in enumerate(card_evts):
                    emit_if_measured(bid_id, req_id, pre_ts[n_imps + offset], ce_name, user_id, plat, dcat, dos, ce_params, allowed_events)

                # Detail modal session
                vs_id = f"vs_{bid_suffix}_1"
                if archetype == "detail_close_shallow":
                    depth_p = "shallow"
                    out_m = "close"
                elif archetype == "detail_then_select":
                    depth_p = rng.choices(["shallow", "medium", "deep", "long_dwell"], weights=[0.18, 0.42, 0.28, 0.12], k=1)[0]
                    out_m = "retry_select" if rng.random() < 0.045 else "select"
                elif archetype == "selected_without_award":
                    depth_p = rng.choices(["medium", "deep", "long_dwell"], weights=[0.45, 0.35, 0.20], k=1)[0]
                    out_m = "retry_select" if rng.random() < 0.08 else "select"
                elif archetype == "detail_close_then_card_select":
                    depth_p = rng.choices(["shallow", "medium", "deep"], weights=[0.30, 0.45, 0.25], k=1)[0]
                    out_m = "close"
                else:  # detail_explore_close (losers / no-winner high-interaction)
                    depth_p = rng.choices(["shallow", "medium", "deep", "long_dwell"], weights=[0.20, 0.32, 0.26, 0.22], k=1)[0]
                    out_m = "close"

                want_ota = bool(avail_otas) and (rng.random() < (0.36 if is_winner else 0.38))
                want_map = rng.random() < (0.35 if is_winner else 0.36)
                want_rev = is_rated and (rng.random() < (0.38 if is_winner else 0.36))
                inline_no_gal = rng.random() < 0.18
                omit_summary = (cov == "FULL" and rng.random() < 0.11)
                force_cum = (
                    cov == "FULL"
                    and not omit_summary
                    and depth_p in ("deep", "long_dwell")
                    and (cum_ckpt_assigned < 260 and rng.random() < 0.12)
                )
                if force_cum:
                    cum_ckpt_assigned += 1

                m_start_clamped = clamp_us(max(modal_start, pre_ts[-1] + US_PER_SEC), pre_ts[-1], modal_end)
                modal_evts = simulate_detail_modal_session(
                    rng,
                    bid,
                    branch,
                    active_opts,
                    vs_id,
                    ga_session_1,
                    m_start_clamped,
                    modal_end,
                    respond_us,
                    expired_us,
                    1,
                    enums,
                    is_winner=is_winner,
                    outcome_mode=out_m,
                    depth_profile=depth_p,
                    force_cumulative=force_cum,
                    omit_active_summary=omit_summary,
                    inline_media_no_gallery=inline_no_gal,
                    want_ota_click=want_ota,
                    want_map_interact=want_map,
                    want_review_inspect=want_rev,
                    first_seen_us=first_seen_us,
                    selected_opt_id=chosen_opt_id,
                    causal_pos_fn=lambda t: compute_causal_pos_and_total(t, bid_id, use_rerank=False),
                )
                emitted_ckpts: List[int] = []
                for ts_u, en, prm in modal_evts:
                    if emit_if_measured(bid_id, req_id, ts_u, en, user_id, plat, dcat, dos, prm, allowed_events):
                        if force_cum and en == "explore_stay_active_time_summary":
                            emitted_ckpts.append(int(prm["active_time_ms"]))
                if force_cum and len(emitted_ckpts) >= 2:
                    cumulative_sessions_meta[vs_id] = {
                        "view_session_id": vs_id,
                        "bid_id": bid_id,
                        "request_id": req_id,
                        "checkpoint_count": len(emitted_ckpts),
                        "active_time_ms_seq": emitted_ckpts,
                    }

                if archetype == "detail_close_then_card_select":
                    last_m_ts = modal_evts[-1][0]
                    sel_ts = clamp_us(last_m_ts + rng.randint(5, 40) * US_PER_SEC, last_m_ts, upper_us)
                    if sel_ts < GLOBAL_CUTOFF_US:
                        emit_if_measured(
                            bid_id,
                            req_id,
                            sel_ts,
                            "offer_card_select_click",
                            user_id,
                            plat,
                            dcat,
                            dos,
                            {
                                "customer_request_id": req_id,
                                "hotel_bid_id": bid_id,
                                "hotel_branch_id": branch_id,
                                "room_option_id": chosen_opt_id,
                                "ga_session_id": ga_session_1,
                                "offer_total_price": offer_total,
                                "currency": currency,
                                "match_rate_pct": match_pct,
                                "decision_duration_sec": max(1, (sel_ts - first_seen_us) // US_PER_SEC),
                                "was_detail_viewed": 1,
                                "browse_count_before_select": 1,
                            },
                            allowed_events,
                        )

            elif archetype in ("reject_attempt_only", "reject_confirm"):
                # Optional detail view before reject (~35%)
                view_before = (rng.random() < 0.35 and (upper_us - win_start_us) > 30 * US_PER_SEC)
                was_detail = 0
                cur_ts = win_start_us
                emit_if_measured(
                    bid_id,
                    req_id,
                    cur_ts,
                    "offer_card_impression",
                    user_id,
                    plat,
                    dcat,
                    dos,
                    make_imp_params(cur_ts, ga_session_1, use_rerank=False),
                    allowed_events,
                )
                first_seen_us = cur_ts

                if view_before:
                    vs_id = f"vs_{bid_suffix}_1"
                    m_end = win_start_us + int((upper_us - win_start_us) * 0.65)
                    modal_evts = simulate_detail_modal_session(
                        rng,
                        bid,
                        branch,
                        active_opts,
                        vs_id,
                        ga_session_1,
                        cur_ts + 2 * US_PER_SEC,
                        m_end,
                        respond_us,
                        expired_us,
                        1,
                        enums,
                        is_winner=False,
                        outcome_mode="close",
                        depth_profile=rng.choice(["shallow", "medium"]),
                        want_ota_click=(bool(avail_otas) and rng.random() < 0.35),
                        want_map_interact=(rng.random() < 0.25),
                        want_review_inspect=(is_rated and rng.random() < 0.25),
                        first_seen_us=first_seen_us,
                        causal_pos_fn=lambda t: compute_causal_pos_and_total(t, bid_id, use_rerank=False),
                    )
                    for ts_u, en, prm in modal_evts:
                        emit_if_measured(bid_id, req_id, ts_u, en, user_id, plat, dcat, dos, prm, allowed_events)
                    cur_ts = modal_evts[-1][0]
                    was_detail = 1

                # Reject attempt (and optionally confirm + structured feedback)
                rem_start = min(upper_us, cur_ts + 2 * US_PER_SEC)
                if archetype == "reject_attempt_only":
                    att_ts = clamp_us(rem_start + rng.randint(2, 20) * US_PER_SEC, rem_start, upper_us)
                    emit_if_measured(
                        bid_id,
                        req_id,
                        att_ts,
                        "offer_reject_attempt",
                        user_id,
                        plat,
                        dcat,
                        dos,
                        {
                            "customer_request_id": req_id,
                            "hotel_bid_id": bid_id,
                            "hotel_branch_id": branch_id,
                            "ga_session_id": ga_session_1,
                            "match_rate_pct": match_pct,
                            "offer_total_price": offer_total,
                            "was_detail_viewed": was_detail,
                        },
                        allowed_events,
                    )
                else:
                    give_feedback = (rng.random() < 0.50)
                    n_rej = 3 if give_feedback else 2
                    rej_ts = schedule_monotone_timestamps(rng, rem_start, upper_us, n_rej, (2, 12))
                    emit_if_measured(
                        bid_id,
                        req_id,
                        rej_ts[0],
                        "offer_reject_attempt",
                        user_id,
                        plat,
                        dcat,
                        dos,
                        {
                            "customer_request_id": req_id,
                            "hotel_bid_id": bid_id,
                            "hotel_branch_id": branch_id,
                            "ga_session_id": ga_session_1,
                            "match_rate_pct": match_pct,
                            "offer_total_price": offer_total,
                            "was_detail_viewed": was_detail,
                        },
                        allowed_events,
                    )
                    emit_if_measured(
                        bid_id,
                        req_id,
                        rej_ts[1],
                        "offer_reject_confirm",
                        user_id,
                        plat,
                        dcat,
                        dos,
                        {
                            "customer_request_id": req_id,
                            "hotel_bid_id": bid_id,
                            "hotel_branch_id": branch_id,
                            "ga_session_id": ga_session_1,
                            "match_rate_pct": match_pct,
                            "unmatched_keys": extract_unmatched_keys_str(bid.get("unmatchedItems")),
                            "offer_total_price": offer_total,
                            "decision_duration_sec": max(1, (rej_ts[1] - first_seen_us) // US_PER_SEC),
                            "was_detail_viewed": was_detail,
                        },
                        allowed_events,
                    )
                    if give_feedback:
                        emit_if_measured(
                            bid_id,
                            req_id,
                            rej_ts[2],
                            "offer_rejection_feedback_submit",
                            user_id,
                            plat,
                            dcat,
                            dos,
                            {
                                "customer_request_id": req_id,
                                "hotel_bid_id": bid_id,
                                "hotel_branch_id": branch_id,
                                "ga_session_id": ga_session_1,
                                "reason_code": rng.choice(reason_codes),
                            },
                            allowed_events,
                        )

            elif archetype in ("multi_session_revisit_win", "multi_session_revisit_loss"):
                # Multi-session revisit across 2 distinct ga_session_id values + 2 distinct view_session_id values!
                span_us = upper_us - win_start_us
                if span_us < 120 * US_PER_SEC:
                    ts_fb = schedule_monotone_timestamps(rng, win_start_us, upper_us, 2, (1, 5))
                    emit_if_measured(
                        bid_id, req_id, ts_fb[0], "offer_card_impression", user_id, plat, dcat, dos,
                        make_imp_params(ts_fb[0], ga_session_1, use_rerank=False), allowed_events
                    )
                    if is_winner:
                        emit_if_measured(
                            bid_id, req_id, ts_fb[1], "offer_card_select_click", user_id, plat, dcat, dos,
                            {
                                "customer_request_id": req_id,
                                "hotel_bid_id": bid_id,
                                "hotel_branch_id": branch_id,
                                "room_option_id": active_opts[0]["id"],
                                "ga_session_id": ga_session_1,
                                "offer_total_price": offer_total,
                                "currency": currency,
                                "match_rate_pct": match_pct,
                                "decision_duration_sec": max(1, (ts_fb[1] - ts_fb[0]) // US_PER_SEC),
                                "was_detail_viewed": 0,
                                "browse_count_before_select": 0,
                            },
                            allowed_events,
                        )
                    continue

                s1_end = win_start_us + int(span_us * 0.40)
                s2_start = win_start_us + int(span_us * 0.56)

                # Session 1: impression + detail explore close
                emit_if_measured(
                    bid_id,
                    req_id,
                    win_start_us,
                    "offer_card_impression",
                    user_id,
                    plat,
                    dcat,
                    dos,
                    make_imp_params(win_start_us, ga_session_1, use_rerank=False),
                    allowed_events,
                )
                vs1 = f"vs_{bid_suffix}_1"
                s1_evts = simulate_detail_modal_session(
                    rng,
                    bid,
                    branch,
                    active_opts,
                    vs1,
                    ga_session_1,
                    win_start_us + 2 * US_PER_SEC,
                    s1_end,
                    respond_us,
                    expired_us,
                    1,
                    enums,
                    is_winner=is_winner,
                    outcome_mode="close",
                    depth_profile="medium",
                    want_ota_click=(bool(avail_otas) and rng.random() < 0.35),
                    want_map_interact=(rng.random() < 0.30),
                    want_review_inspect=(is_rated and rng.random() < 0.30),
                    first_seen_us=win_start_us,
                    causal_pos_fn=lambda t: compute_causal_pos_and_total(t, bid_id, use_rerank=False),
                )
                for ts_u, en, prm in s1_evts:
                    emit_if_measured(bid_id, req_id, ts_u, en, user_id, plat, dcat, dos, prm, allowed_events)

                # Session 2: revisit impression (shifted position!) + second view session (with cumulative checkpoints!)
                s2_imp_ts = max(s2_start, s1_evts[-1][0] + 10 * US_PER_SEC)
                ga_session_2 = max(ga_session_1 + 1, (s2_imp_ts // US_PER_SEC) - 3)
                if ga_session_2 <= ga_session_1:
                    ga_session_2 = ga_session_1 + 1
                if s2_imp_ts < upper_us - 6 * US_PER_SEC and ga_session_2 <= (s2_imp_ts // US_PER_SEC):
                    emitted_s2_imp = emit_if_measured(
                        bid_id,
                        req_id,
                        s2_imp_ts,
                        "offer_card_impression",
                        user_id,
                        plat,
                        dcat,
                        dos,
                        make_imp_params(s2_imp_ts, ga_session_2, use_rerank=True),
                        allowed_events,
                    )
                    if emitted_s2_imp:
                        multi_session_bids.add(bid_id)
                    vs2 = f"vs_{bid_suffix}_2"
                    force_cum_s2 = (cov == "FULL" and cum_ckpt_assigned < 320 and rng.random() < 0.20)
                    if force_cum_s2:
                        cum_ckpt_assigned += 1
                    s2_evts = simulate_detail_modal_session(
                        rng,
                        bid,
                        branch,
                        active_opts,
                        vs2,
                        ga_session_2,
                        s2_imp_ts + 2 * US_PER_SEC,
                        upper_us,
                        respond_us,
                        expired_us,
                        1,
                        enums,
                        is_winner=is_winner,
                        outcome_mode="select" if is_winner else "close",
                        depth_profile="long_dwell" if not is_winner else "deep",
                        force_cumulative=force_cum_s2,
                        want_ota_click=(bool(avail_otas) and rng.random() < 0.40),
                        want_map_interact=(rng.random() < 0.35),
                        want_review_inspect=(is_rated and rng.random() < 0.35),
                        first_seen_us=win_start_us,
                        causal_pos_fn=lambda t: compute_causal_pos_and_total(t, bid_id, use_rerank=True),
                    )
                    emitted_ckpts_s2: List[int] = []
                    for ts_u, en, prm in s2_evts:
                        if emit_if_measured(bid_id, req_id, ts_u, en, user_id, plat, dcat, dos, prm, allowed_events):
                            multi_session_bids.add(bid_id)
                            if force_cum_s2 and en == "explore_stay_active_time_summary":
                                emitted_ckpts_s2.append(int(prm["active_time_ms"]))
                    if force_cum_s2 and len(emitted_ckpts_s2) >= 2:
                        cumulative_sessions_meta[vs2] = {
                            "view_session_id": vs2,
                            "bid_id": bid_id,
                            "request_id": req_id,
                            "checkpoint_count": len(emitted_ckpts_s2),
                            "active_time_ms_seq": emitted_ckpts_s2,
                        }

    # Finalize clean events in strict chronological order
    event_pairs = emitter.finalize_sorted_events()

    # Build observation_windows_requests.jsonl and observation_windows_bids.jsonl
    obs_requests: List[Dict[str, Any]] = []
    obs_bids: List[Dict[str, Any]] = []

    for req in requests_sorted:
        req_id = req["id"]
        req_status = req["requestStatus"]
        req_created_us = parse_iso_to_us(req["createdAt"]) or WINDOW_START_US
        req_expired_us = parse_iso_to_us(req.get("expiredAt")) or (req_created_us + 7200 * US_PER_SEC)
        req_bids = bids_by_req.get(req_id, [])

        any_incomplete_submitted = False
        for b in req_bids:
            bid_id = b["id"]
            cov, _ = cov_map[bid_id]
            if cov in ("UNKNOWN", "PARTIAL"):
                any_incomplete_submitted = True
                break

        # Locked sourceComplete rule:
        # false iff requestStatus == "open" OR any submitted bid has coverage in {"UNKNOWN", "PARTIAL"}
        source_complete = (req_status != "open") and (not any_incomplete_submitted)

        if req_status == "open":
            req_asof_us = GLOBAL_CUTOFF_US  # exact cutoff valid (inclusive <=)
        else:
            latest_ev = latest_event_us_by_req.get(req_id, req_created_us)
            bkg = booking_by_req.get(req_id)
            bkg_u = parse_iso_to_us(bkg["createdAt"]) if bkg else 0
            cand = max(latest_ev + 300 * US_PER_SEC, req_expired_us, (bkg_u or 0) + 300 * US_PER_SEC)
            req_asof_us = min(cand, GLOBAL_CUTOFF_US)

        obs_requests.append(
            {
                "requestId": req_id,
                "asOf": us_to_iso(req_asof_us),
                "sourceComplete": source_complete,
            }
        )

        for b in sorted(req_bids, key=lambda x: x["id"]):
            bid_id = b["id"]
            cov, measured = cov_map[bid_id]
            b_created_us = parse_iso_to_us(b["createdAt"]) or req_created_us
            b_exp_us = parse_iso_to_us(b.get("expiredAt")) or (b_created_us + 3600 * US_PER_SEC)
            if req_status == "open":
                b_asof_us = GLOBAL_CUTOFF_US
            else:
                latest_b_ev = latest_event_us_by_bid.get(bid_id, b_created_us)
                b_asof_us = min(max(latest_b_ev + 60 * US_PER_SEC, b_exp_us), req_asof_us, GLOBAL_CUTOFF_US)
            obs_bids.append(
                {
                    "requestId": req_id,
                    "bidId": bid_id,
                    "asOf": us_to_iso(b_asof_us),
                    "coverage": cov,
                    "measuredEvents": measured,
                }
            )

    # Enrich historical_registry and cumulative_sessions_meta with finalized event_uids
    hist_v1_uids: Dict[str, List[str]] = defaultdict(list)
    hist_v2_uids: Dict[str, List[str]] = defaultdict(list)
    cum_uids: Dict[str, List[str]] = defaultdict(list)
    sup_opt_ids_all = {o["id"] for opts in superseded_opts_by_bid.values() for o in opts}
    hist_bid_set = {h["bid_id"] for h in historical_registry}

    for j_obj, c_prm in event_pairs:
        uid = j_obj["event_uid"]
        b_id = c_prm.get("hotel_bid_id")
        ro_id = c_prm.get("room_option_id")
        vs_id = c_prm.get("view_session_id")
        if b_id in hist_bid_set and ro_id:
            if ro_id in sup_opt_ids_all:
                hist_v1_uids[b_id].append(uid)
            else:
                hist_v2_uids[b_id].append(uid)
        if vs_id in cumulative_sessions_meta and j_obj["event_name"] == "explore_stay_active_time_summary":
            cum_uids[vs_id].append(uid)

    for h in historical_registry:
        h["v1_event_uids"] = hist_v1_uids[h["bid_id"]]
        h["v2_event_uids"] = hist_v2_uids[h["bid_id"]]
    cumulative_registry = []
    for vs_id in sorted(cumulative_sessions_meta.keys()):
        item = dict(cumulative_sessions_meta[vs_id])
        item["event_uids"] = cum_uids[vs_id]
        cumulative_registry.append(item)

    extra_meta = {
        "historical_room_option_registry": historical_registry,
        "cumulative_checkpoint_registry": cumulative_registry,
    }
    return event_pairs, obs_requests, obs_bids, extra_meta


# ---------------------------------------------------------------------------
# Class B Isolated Quality-Test Files (GA4 + Observation Windows)
# ---------------------------------------------------------------------------

def generate_class_b_ga4(
    contract: Dict[str, Any],
    requests: List[Dict[str, Any]],
    bids: List[Dict[str, Any]],
    bid_room_options: List[Dict[str, Any]],
) -> Tuple[
    List[Tuple[Dict[str, Any], Dict[str, Any]]],
    List[Dict[str, Any]],
    List[Dict[str, Any]],
]:
    qt_seed = int(contract["determinism"]["quality_test_seed"])
    rng = random.Random(qt_seed)

    active_opts_by_bid: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for opt in sorted(bid_room_options, key=lambda o: o["id"]):
        if not opt.get("isSuperseded"):
            active_opts_by_bid[opt["hotelBid"]].append(opt)

    submitted_bids = [
        b for b in sorted(bids, key=lambda x: x["id"]) if is_submitted_bid(b, active_opts_by_bid.get(b["id"], []))
    ]
    req_by_id = {r["id"]: r for r in requests}
    open_reqs = [r for r in sorted(requests, key=lambda x: x["id"]) if r["requestStatus"] == "open"]

    # Pick deterministic anchor bids from clean dataset
    anchor_bids = submitted_bids[:40]
    if len(anchor_bids) < 25:
        raise RuntimeError("Insufficient submitted bids to construct Class B GA4 fixtures.")

    qt_events: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
    qt_registry: List[Dict[str, Any]] = []

    cases_cfg = contract["intentional_quality_test_case_registry"]["class_b_isolated_quality_test_files"]["cases"]
    by_type = {c["case_type"]: c for c in cases_cfg}

    # 1. duplicate_event_uid (5 reserved IDs, each emitted TWICE -> 10 rows)
    dup_ids = by_type["duplicate_event_uid"]["reserved_ids"]
    for i, euid in enumerate(dup_ids):
        b = anchor_bids[i]
        resp_us = parse_iso_to_us(b["respondAt"]) or WINDOW_START_US
        ts_us = min(resp_us + 20 * US_PER_SEC, GLOBAL_CUTOFF_US - 60 * US_PER_SEC)
        params = {
            "customer_request_id": b["customerRequest"],
            "hotel_bid_id": b["id"],
            "hotel_branch_id": b["hotelBranch"],
            "ga_session_id": (ts_us // US_PER_SEC) - 10,
            "card_position": 1,
            "total_offers_count": 2,
            "is_auto_bid": 1 if b.get("isAutoBid") else 0,
            "match_rate_pct": float(b.get("matchScore") or 85.0),
            "offer_total_price": float(b["totalPrice"]),
            "currency": str(b["currency"]),
            "is_expired": 0,
            "visible_pct": 90,
            "visible_duration_ms": 2200,
            "is_qualified_impression": 1,
        }
        rec1 = build_event_record(euid, ts_us, "offer_card_impression", f"usr_qt_{i+1:04d}", "WEB", "mobile", "iOS", params)
        rec2 = build_event_record(euid, ts_us, "offer_card_impression", f"usr_qt_{i+1:04d}", "WEB", "mobile", "iOS", params)
        qt_events.append(rec1)
        qt_events.append(rec2)
        qt_registry.append(
            {
                "reserved_id": euid,
                "case_type": "duplicate_event_uid",
                "classification": "INTENTIONAL_FAULT_GA4",
                "row_count": 2,
                "expected_fault": "Duplicate event_uid appears twice in ga4_quality_test_events.(jsonl|csv)",
            }
        )

    # 2. missing_required_field_ga4 (5 reserved IDs)
    miss_ids = by_type["missing_required_field_ga4"]["reserved_ids"]
    miss_specs = [
        ("missing_customer_request_id", "offer_card_impression"),
        ("null_event_timestamp", "offer_card_impression"),
        ("missing_hotel_bid_id_on_offer_event", "offer_card_impression"),
        ("missing_ga_session_id", "offer_browse_click"),
        ("missing_room_option_id_on_select_event", "offer_card_select_click"),
    ]
    for i, (euid, (fault_detail, ename)) in enumerate(zip(miss_ids, miss_specs)):
        b = anchor_bids[5 + i]
        resp_us = parse_iso_to_us(b["respondAt"]) or WINDOW_START_US
        ts_us: Optional[int] = min(resp_us + 25 * US_PER_SEC, GLOBAL_CUTOFF_US - 60 * US_PER_SEC)
        ov_date: Optional[str] = None
        base_p: Dict[str, Any] = {
            "customer_request_id": b["customerRequest"],
            "hotel_bid_id": b["id"],
            "hotel_branch_id": b["hotelBranch"],
            "ga_session_id": ((ts_us or WINDOW_START_US) // US_PER_SEC) - 10,
        }
        if ename == "offer_card_impression":
            base_p.update(
                {
                    "card_position": 1,
                    "total_offers_count": 2,
                    "is_auto_bid": 1 if b.get("isAutoBid") else 0,
                    "match_rate_pct": float(b.get("matchScore") or 85.0),
                    "offer_total_price": float(b["totalPrice"]),
                    "currency": str(b["currency"]),
                    "is_expired": 0,
                    "visible_pct": 85,
                    "visible_duration_ms": 2100,
                    "is_qualified_impression": 1,
                }
            )
        elif ename == "offer_browse_click":
            base_p.update(
                {
                    "view_session_id": f"vs_qt_miss_{i+1:02d}",
                    "trigger_element": "browse_button",
                    "card_position": 1,
                    "match_rate_pct": float(b.get("matchScore") or 85.0),
                    "offer_total_price": float(b["totalPrice"]),
                    "elapsed_since_bid_sec": 25,
                    "remaining_ttl_sec": 3575,
                }
            )
        elif ename == "offer_card_select_click":
            base_p.update(
                {
                    "offer_total_price": float(b["totalPrice"]),
                    "currency": str(b["currency"]),
                    "match_rate_pct": float(b.get("matchScore") or 85.0),
                    "decision_duration_sec": 30,
                    "was_detail_viewed": 0,
                    "browse_count_before_select": 0,
                }
            )

        if fault_detail == "missing_customer_request_id":
            base_p.pop("customer_request_id", None)
        elif fault_detail == "null_event_timestamp":
            ov_date = us_to_event_date(ts_us)  # type: ignore[arg-type]
            ts_us = None
        elif fault_detail == "missing_hotel_bid_id_on_offer_event":
            base_p.pop("hotel_bid_id", None)
        elif fault_detail == "missing_ga_session_id":
            base_p.pop("ga_session_id", None)
        elif fault_detail == "missing_room_option_id_on_select_event":
            base_p.pop("room_option_id", None)

        qt_events.append(
            build_event_record(euid, ts_us, ename, f"usr_qt_{10+i:04d}", "WEB", "desktop", "macOS", base_p, override_event_date=ov_date)
        )
        qt_registry.append(
            {
                "reserved_id": euid,
                "case_type": "missing_required_field_ga4",
                "classification": "INTENTIONAL_FAULT_GA4",
                "row_count": 1,
                "expected_fault": fault_detail,
            }
        )

    # 3. orphan_bid_ga4 (5 reserved IDs: 3 non-existent hotel_bid_id + 2 non-existent room_option_id)
    orphan_ids = by_type["orphan_bid_ga4"]["reserved_ids"]
    for i, euid in enumerate(orphan_ids):
        b = anchor_bids[10 + i]
        resp_us = parse_iso_to_us(b["respondAt"]) or WINDOW_START_US
        ts_us = min(resp_us + 30 * US_PER_SEC, GLOBAL_CUTOFF_US - 60 * US_PER_SEC)
        if i < 3:
            fake_bid = f"bid_qt_nonexistent_{i+1:02d}"
            ename = ["offer_card_impression", "offer_browse_click", "offer_reject_confirm"][i]
            params = {
                "customer_request_id": b["customerRequest"],
                "hotel_bid_id": fake_bid,
                "hotel_branch_id": b["hotelBranch"],
                "ga_session_id": (ts_us // US_PER_SEC) - 10,
            }
            if ename == "offer_card_impression":
                params.update({"card_position": 1, "total_offers_count": 2, "is_auto_bid": 0, "match_rate_pct": 80.0, "offer_total_price": float(b["totalPrice"]), "currency": str(b["currency"]), "is_expired": 0, "visible_pct": 80, "visible_duration_ms": 2000, "is_qualified_impression": 1})
            elif ename == "offer_browse_click":
                params.update({"view_session_id": f"vs_qt_orphan_{i+1:02d}", "trigger_element": "browse_button", "card_position": 1, "match_rate_pct": 80.0, "offer_total_price": float(b["totalPrice"]), "elapsed_since_bid_sec": 30, "remaining_ttl_sec": 3570})
            else:
                params.update({"match_rate_pct": 80.0, "unmatched_keys": "", "offer_total_price": float(b["totalPrice"]), "decision_duration_sec": 30, "was_detail_viewed": 0})
            detail = f"References non-existent hotel_bid_id={fake_bid}"
        else:
            fake_bro = f"bro_qt_nonexistent_{i-2:02d}"
            ename = "offer_card_photo_slide" if i == 3 else "offer_card_select_click"
            params = {
                "customer_request_id": b["customerRequest"],
                "hotel_bid_id": b["id"],
                "hotel_branch_id": b["hotelBranch"],
                "room_option_id": fake_bro,
                "ga_session_id": (ts_us // US_PER_SEC) - 10,
            }
            if ename == "offer_card_photo_slide":
                params.update({"slide_index": 1, "direction": "next"})
            else:
                params.update({"offer_total_price": float(b["totalPrice"]), "currency": str(b["currency"]), "match_rate_pct": 85.0, "decision_duration_sec": 25, "was_detail_viewed": 0, "browse_count_before_select": 0})
            detail = f"References non-existent room_option_id={fake_bro}"

        qt_events.append(build_event_record(euid, ts_us, ename, f"usr_qt_{20+i:04d}", "WEB", "mobile", "Android", params))
        qt_registry.append(
            {
                "reserved_id": euid,
                "case_type": "orphan_bid_ga4",
                "classification": "INTENTIONAL_FAULT_GA4",
                "row_count": 1,
                "expected_fault": detail,
            }
        )

    # 4. request_mismatch_ga4 (5 reserved IDs: customer_request_id != hotel_bids.customerRequest)
    mismatch_ids = by_type["request_mismatch_ga4"]["reserved_ids"]
    all_req_ids = sorted(req_by_id.keys())
    for i, euid in enumerate(mismatch_ids):
        b = anchor_bids[15 + i]
        wrong_req = next(r for r in all_req_ids if r != b["customerRequest"])
        resp_us = parse_iso_to_us(b["respondAt"]) or WINDOW_START_US
        ts_us = min(resp_us + 35 * US_PER_SEC, GLOBAL_CUTOFF_US - 60 * US_PER_SEC)
        params = {
            "customer_request_id": wrong_req,
            "hotel_bid_id": b["id"],
            "hotel_branch_id": b["hotelBranch"],
            "ga_session_id": (ts_us // US_PER_SEC) - 10,
            "card_position": 1,
            "total_offers_count": 2,
            "is_auto_bid": 1 if b.get("isAutoBid") else 0,
            "match_rate_pct": float(b.get("matchScore") or 85.0),
            "offer_total_price": float(b["totalPrice"]),
            "currency": str(b["currency"]),
            "is_expired": 0,
            "visible_pct": 88,
            "visible_duration_ms": 2300,
            "is_qualified_impression": 1,
        }
        qt_events.append(build_event_record(euid, ts_us, "offer_card_impression", f"usr_qt_{30+i:04d}", "IOS", "mobile", "iOS", params))
        qt_registry.append(
            {
                "reserved_id": euid,
                "case_type": "request_mismatch_ga4",
                "classification": "INTENTIONAL_FAULT_GA4",
                "row_count": 1,
                "expected_fault": f"customer_request_id={wrong_req} disagrees with bid parent customerRequest={b['customerRequest']}",
            }
        )

    # 5. post_cutoff_event_ga4 (8 reserved IDs: >= 2026-12-01T00:00:00Z)
    postcut_ids = by_type["post_cutoff_event_ga4"]["reserved_ids"]
    postcut_offsets_sec = [0, 900, 3600, 7200, 14400, 43200, 86400, 172800]
    for i, (euid, off_s) in enumerate(zip(postcut_ids, postcut_offsets_sec)):
        b = anchor_bids[20 + i]
        ts_us = GLOBAL_CUTOFF_US + off_s * US_PER_SEC
        params = {
            "customer_request_id": b["customerRequest"],
            "hotel_bid_id": b["id"],
            "hotel_branch_id": b["hotelBranch"],
            "ga_session_id": (ts_us // US_PER_SEC) - 10,
            "card_position": 1,
            "total_offers_count": 2,
            "is_auto_bid": 1 if b.get("isAutoBid") else 0,
            "match_rate_pct": float(b.get("matchScore") or 85.0),
            "offer_total_price": float(b["totalPrice"]),
            "currency": str(b["currency"]),
            "is_expired": 0,
            "visible_pct": 92,
            "visible_duration_ms": 2500,
            "is_qualified_impression": 1,
        }
        qt_events.append(build_event_record(euid, ts_us, "offer_card_impression", f"usr_qt_{40+i:04d}", "WEB", "desktop", "Windows", params))
        qt_registry.append(
            {
                "reserved_id": euid,
                "case_type": "post_cutoff_event_ga4",
                "classification": "INTENTIONAL_FAULT_GA4",
                "row_count": 1,
                "expected_fault": f"event_timestamp={us_to_iso(ts_us)} >= global cutoff {GLOBAL_CUTOFF_UTC}",
            }
        )

    # 6. post_cutoff_observation_window (1 reserved ID: asOf > 2026-12-01T00:00:00Z)
    obs_qt_id = by_type["post_cutoff_observation_window"]["reserved_ids"][0]
    target_req_id = open_reqs[0]["id"] if open_reqs else anchor_bids[0]["customerRequest"]
    obs_qt_asof = "2026-12-01T02:00:00Z"
    qt_obs_windows = [
        {
            "id": obs_qt_id,
            "requestId": target_req_id,
            "asOf": obs_qt_asof,
            "sourceComplete": False,
        }
    ]
    qt_registry.append(
        {
            "reserved_id": obs_qt_id,
            "case_type": "post_cutoff_observation_window",
            "classification": "INTENTIONAL_FAULT_METADATA",
            "row_count": 1,
            "expected_fault": f"observation_windows.asOf={obs_qt_asof} strictly > global cutoff {GLOBAL_CUTOFF_UTC}",
        }
    )

    _ = rng, req_by_id  # deterministic seed reserved for future expansion
    return qt_events, qt_obs_windows, qt_registry


# ---------------------------------------------------------------------------
# Comprehensive Self-Audit & Parity Verification
# ---------------------------------------------------------------------------

def self_audit(
    contract: Dict[str, Any],
    branches: Dict[str, Dict[str, Any]],
    requests: List[Dict[str, Any]],
    bids: List[Dict[str, Any]],
    bid_room_options: List[Dict[str, Any]],
    bookings: List[Dict[str, Any]],
    jsonl_path: Path,
    csv_path: Path,
    obs_req_path: Path,
    obs_bid_path: Path,
    qt_jsonl_path: Path,
    qt_csv_path: Path,
    qt_obs_path: Path,
    be_manifest: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    ga4_rules = contract["ga4_generation_rules"]
    enums = ga4_rules["event_parameter_enum_lock"]
    floors = ga4_rules["diversity_floors"]
    s4_beh = contract["section4_counter_example_quotas"]["behavior_ga4"]
    s4_comp = contract["section4_counter_example_quotas"]["competition_and_no_winner"]

    req_by_id = {r["id"]: r for r in requests}
    bid_by_id = {b["id"]: b for b in bids}
    opt_by_id = {o["id"]: o for o in bid_room_options}
    active_opts_by_bid: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    sup_opts_by_bid: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for o in bid_room_options:
        if o.get("isSuperseded"):
            sup_opts_by_bid[o["hotelBid"]].append(o)
        else:
            active_opts_by_bid[o["hotelBid"]].append(o)

    booking_by_bid = {bk["hotelBidId"]: bk for bk in bookings}
    booking_us_by_req = {bk["customerRequestId"]: parse_iso_to_us(bk["createdAt"]) for bk in bookings}
    bids_by_req: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for b in bids:
        bids_by_req[b["customerRequest"]].append(b)

    hist_v1_start_by_bid: Dict[str, int] = {}
    if isinstance(be_manifest, dict):
        for item in be_manifest.get("class_a_registry", {}).get("historical_room_option", []):
            b_id = item.get("bid_id")
            v1_ts = parse_iso_to_us(item.get("initial_respond_at_v1"))
            if b_id and v1_ts is not None:
                hist_v1_start_by_bid[b_id] = v1_ts

    # Precompute submitted-bid causal timeline per request for GA4-POS-01
    sub_timeline_by_req: Dict[str, List[Tuple[int, int, int, Optional[int]]]] = {}
    for rid, r_bids in bids_by_req.items():
        tl = []
        for b in r_bids:
            if is_submitted_bid(b, active_opts_by_bid.get(b["id"], [])):
                r_u = parse_iso_to_us(b["respondAt"]) or 0
                init_u = hist_v1_start_by_bid.get(b["id"], r_u)
                e_u = parse_iso_to_us(b.get("expiredAt")) or (r_u + 3600 * US_PER_SEC)
                c_u = parse_iso_to_us(b.get("cancelledAt")) if b.get("bidStatus") == "cancelledByHotel" else None
                tl.append((r_u, init_u, e_u, c_u))
        sub_timeline_by_req[rid] = tl

    obs_reqs = load_jsonl(obs_req_path)
    obs_bids = load_jsonl(obs_bid_path)
    obs_bid_by_id = {ob["bidId"]: ob for ob in obs_bids}

    # 1. Exact JSONL <-> CSV lossless 1:1 parity check (both main & Class B)
    def verify_parity(jp: Path, cp: Path, require_unique_uid: bool) -> Tuple[int, List[Dict[str, Any]]]:
        j_rows = load_jsonl(jp)
        with cp.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.reader(fh)
            header = next(reader)
            assert header == CSV_COLUMNS, f"CSV header mismatch in {cp}: {header}"
            c_rows = list(reader)
        assert len(j_rows) == len(c_rows), f"Row count mismatch {jp} ({len(j_rows)}) vs {cp} ({len(c_rows)})"
        seen_uids: Set[str] = set()
        for idx, (j, c) in enumerate(zip(j_rows, c_rows)):
            uid = j["event_uid"]
            if require_unique_uid:
                assert uid not in seen_uids, f"Duplicate event_uid in clean dataset: {uid}"
            seen_uids.add(uid)
            assert c[0] == uid, f"Row {idx} event_uid mismatch"
            assert c[1] == j["event_date"], f"Row {idx} event_date mismatch"
            expected_ts = "" if j["event_timestamp"] is None else str(j["event_timestamp"])
            assert c[2] == expected_ts, f"Row {idx} event_timestamp mismatch"
            expected_iso = "" if j["event_timestamp"] is None else us_to_iso(j["event_timestamp"])
            assert c[3] == expected_iso, f"Row {idx} event_timestamp_utc mismatch"
            assert c[4] == j["event_name"], f"Row {idx} event_name mismatch"
            assert c[5] == j["user_pseudo_id"], f"Row {idx} user_pseudo_id mismatch"
            assert c[11] == j["platform"], f"Row {idx} platform mismatch"
            assert c[12] == j["device"]["category"], f"Row {idx} device_category mismatch"
            assert c[13] == j["device"]["operating_system"], f"Row {idx} device_os mismatch"
            decoded_j = decode_event_params(j["event_params"])
            decoded_c = json.loads(c[14])
            assert decoded_j == decoded_c, f"Row {idx} ({uid}) params mismatch JSONL vs CSV"
            # Flat column projection check
            for col_idx, pk in [(6, "ga_session_id"), (7, "view_session_id"), (8, "customer_request_id"), (9, "hotel_bid_id"), (10, "room_option_id")]:
                expected_flat = "" if pk not in decoded_c else str(decoded_c[pk])
                assert c[col_idx] == expected_flat, f"Row {idx} ({uid}) flat col {pk} mismatch"
        return len(j_rows), j_rows

    main_count, main_events = verify_parity(jsonl_path, csv_path, require_unique_uid=True)
    qt_count, _qt_events = verify_parity(qt_jsonl_path, qt_csv_path, require_unique_uid=False)
    qt_obs_rows = load_jsonl(qt_obs_path)

    # 2. Validate observation_windows
    assert len(obs_reqs) == len(requests), "observation_windows_requests count != customer_requests"
    assert len(obs_bids) == len(bids), "observation_windows_bids count != hotel_bids"
    for orow in obs_reqs:
        asof_u = parse_iso_to_us(orow["asOf"])
        assert asof_u is not None and asof_u <= GLOBAL_CUTOFF_US, f"obs_req asOf > cutoff: {orow}"
        req = req_by_id[orow["requestId"]]
        has_inc = any(obs_bid_by_id[b["id"]]["coverage"] in ("UNKNOWN", "PARTIAL") for b in bids_by_req.get(req["id"], []))
        expected_sc = (req["requestStatus"] != "open") and (not has_inc)
        assert orow["sourceComplete"] == expected_sc, f"sourceComplete rule violation on {req['id']}"

    cov_counts: Counter[str] = Counter()
    for ob in obs_bids:
        asof_u = parse_iso_to_us(ob["asOf"])
        assert asof_u is not None and asof_u <= GLOBAL_CUTOFF_US, f"obs_bid asOf > cutoff: {ob}"
        cov_counts[ob["coverage"]] += 1

    # 3. Audit every clean event
    event_name_counts: Counter[str] = Counter()
    group_counts: Counter[str] = Counter()
    month_counts: Counter[str] = Counter()
    platform_counts: Counter[str] = Counter()

    events_per_bid: Counter[str] = Counter()
    imps_per_bid: Counter[str] = Counter()
    imp_positions_by_bid: Dict[str, Set[int]] = defaultdict(set)
    unqualified_imp_count = 0
    photo_slides_by_bid: Dict[str, List[int]] = defaultdict(list)
    room_switches_by_bid: Dict[str, List[int]] = defaultdict(list)
    browse_vs: Set[str] = set()
    modal_view_vs: Set[str] = set()
    gallery_open_vs: Set[str] = set()
    media_click_vs: Set[str] = set()
    video_media_clicks = 0
    active_summary_by_vs: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    select_events_by_bid: Counter[str] = Counter()
    direct_select_bids: Set[str] = set()
    detail_viewed_bids: Set[str] = set()
    reject_attempt_bids: Set[str] = set()
    reject_confirm_bids: Set[str] = set()
    reject_feedback_bids: Set[str] = set()
    sessions_by_bid: Dict[str, Set[int]] = defaultdict(set)
    max_active_ms_by_bid: Dict[str, int] = defaultdict(int)
    ota_click_bids: Set[str] = set()
    map_interact_bids: Set[str] = set()
    review_inspect_bids: Set[str] = set()
    v1_hist_events = 0
    v1_hist_bids: Set[str] = set()
    v2_hist_bids: Set[str] = set()
    req_has_detail_or_select: Set[str] = set()

    obs_req_by_id = {orow["requestId"]: orow for orow in obs_reqs}
    # Check non-detail events never carry view_session_id, and FULL/measured explore_stay_* match modal_view
    non_detail_events = {
        "offer_listing_view", "offer_card_impression", "offer_card_photo_slide",
        "offer_room_option_switch", "offer_card_ota_expand", "offer_card_select_click",
        "offer_reject_attempt", "offer_reject_confirm", "offer_rejection_feedback_submit",
    }
    browse_ts_by_vs: Dict[str, Tuple[str, str, int, int]] = {}
    modal_ts_by_vs: Dict[str, Tuple[str, str, int, int]] = {}

    for j in main_events:
        ename = j["event_name"]
        ts_us = j["event_timestamp"]
        assert ts_us is not None and WINDOW_START_US <= ts_us < GLOBAL_CUTOFF_US, f"Bad ts: {j['event_uid']}"
        assert not any(ename.startswith(p) for p in FORBIDDEN_EVENT_PREFIXES), f"Forbidden event: {ename}"
        assert ename in EVENT_TO_GROUP, f"Unknown event: {ename}"

        event_name_counts[ename] += 1
        grp = EVENT_TO_GROUP[ename]
        if grp == "G01_G02":
            group_counts["G01"] += 1
            group_counts["G02"] += 1
        else:
            group_counts[grp] += 1
        month_counts[j["event_date"][:6]] += 1
        platform_counts[j["platform"]] += 1

        p = decode_event_params(j["event_params"])
        req_id = p.get("customer_request_id")
        assert req_id in req_by_id, f"Orphan customer_request_id on {j['event_uid']}"
        req = req_by_id[req_id]
        req_created_us = parse_iso_to_us(req["createdAt"]) or 0
        req_asof_us = parse_iso_to_us(obs_req_by_id[req_id]["asOf"]) or GLOBAL_CUTOFF_US
        assert ts_us <= req_asof_us, f"Event after request observation_window.asOf: {j['event_uid']}"
        # [GA4-CAUSAL-01]: ZERO clean GA4 events after winning_booking.createdAt (winner, peer, or listing view)
        req_bkg_u = booking_us_by_req.get(req_id)
        if req_bkg_u is not None:
            assert ts_us <= req_bkg_u, f"GA4-CAUSAL-01 violation on {j['event_uid']} ({ename}): ts={us_to_iso(ts_us)} > booking={us_to_iso(req_bkg_u)}"
        if "ga_session_id" in p:
            assert int(p["ga_session_id"]) <= (ts_us // US_PER_SEC), f"ga_session_id after event_timestamp: {j['event_uid']}"
        if ename in non_detail_events:
            assert "view_session_id" not in p, f"Unexpected view_session_id on {ename}: {j['event_uid']}"

        if ename == "offer_listing_view":
            assert "hotel_bid_id" not in p and "hotel_branch_id" not in p, f"Listing view must omit bid/branch: {j['event_uid']}"
            assert ts_us >= req_created_us, f"offer_listing_view before req.createdAt: {j['event_uid']}"
            # [GA4-POS-01]: exact avail_at_ts & active_offers_count
            tl = sub_timeline_by_req.get(req_id, [])
            avail_v2 = sum(1 for r_u, _, _, _ in tl if r_u <= ts_us)
            avail_v1 = sum(1 for _, init_u, _, _ in tl if init_u <= ts_us)
            active_now = sum(1 for r_u, _, e_u, c_u in tl if r_u <= ts_us and e_u > ts_us and (c_u is None or c_u > ts_us))
            assert avail_v2 == avail_v1, f"GA4-POS-01 v1/v2 ambiguity on listing {j['event_uid']}"
            assert int(p["total_offers_count"]) == avail_v2, f"GA4-POS-01 listing total mismatch on {j['event_uid']}: {p['total_offers_count']} != {avail_v2}"
            assert int(p["active_offers_count"]) == active_now, f"GA4-POS-01 listing active mismatch on {j['event_uid']}: {p['active_offers_count']} != {active_now}"
            continue

        bid_id = p.get("hotel_bid_id")
        assert bid_id in bid_by_id, f"Orphan hotel_bid_id on {j['event_uid']}"
        bid = bid_by_id[bid_id]
        assert bid["customerRequest"] == req_id, f"Request mismatch on {j['event_uid']}"
        assert p.get("hotel_branch_id") == bid["hotelBranch"], f"Missing/wrong hotel_branch_id on {j['event_uid']}"
        assert is_submitted_bid(bid, active_opts_by_bid.get(bid_id, [])), f"Event on unsubmitted bid {bid_id}"

        ob = obs_bid_by_id[bid_id]
        bid_asof_us = parse_iso_to_us(ob["asOf"]) or GLOBAL_CUTOFF_US
        assert ts_us <= bid_asof_us, f"Event after bid observation_window.asOf: {j['event_uid']}"
        assert ob["coverage"] in ("FULL", "PARTIAL"), f"Event on {ob['coverage']} bid {bid_id}"
        if ob["coverage"] == "PARTIAL":
            assert ename in ob["measuredEvents"], f"Unmeasured event {ename} on PARTIAL bid {bid_id}"

        # Track & enforce view_session_id lifecycle
        if ename == "offer_browse_click":
            browse_ts_by_vs[p["view_session_id"]] = (req_id, bid_id, int(p["ga_session_id"]), ts_us)
        elif ename == "explore_stay_modal_view":
            vs_k = p["view_session_id"]
            assert vs_k in browse_ts_by_vs, f"explore_stay_modal_view without offer_browse_click: {j['event_uid']}"
            br_r, br_b, br_s, br_t = browse_ts_by_vs[vs_k]
            assert (br_r, br_b, br_s) == (req_id, bid_id, int(p["ga_session_id"])) and br_t <= ts_us
            modal_ts_by_vs[vs_k] = (req_id, bid_id, int(p["ga_session_id"]), ts_us)
        elif ename.startswith("explore_stay_"):
            vs_k = p.get("view_session_id")
            assert vs_k, f"Missing view_session_id on {ename}: {j['event_uid']}"
            modal_measured = (ob["coverage"] == "FULL") or ("explore_stay_modal_view" in ob["measuredEvents"])
            if modal_measured:
                assert vs_k in modal_ts_by_vs, f"{ename} without preceding explore_stay_modal_view under FULL/measured: {j['event_uid']}"
                mv_r, mv_b, mv_s, mv_t = modal_ts_by_vs[vs_k]
                assert (mv_r, mv_b, mv_s) == (req_id, bid_id, int(p["ga_session_id"])) and mv_t <= ts_us

        events_per_bid[bid_id] += 1
        if "ga_session_id" in p:
            sessions_by_bid[bid_id].add(int(p["ga_session_id"]))

        # Temporal & room_option_id check ([B-01])
        bid_created_us = parse_iso_to_us(bid["createdAt"]) or 0
        resp_us = parse_iso_to_us(bid["respondAt"]) or 0
        ro_id = p.get("room_option_id")
        if ro_id is not None:
            assert ro_id in opt_by_id, f"Orphan room_option_id {ro_id}"
            opt = opt_by_id[ro_id]
            assert opt["hotelBid"] == bid_id, f"room_option_id {ro_id} not owned by {bid_id}"
            if opt.get("isSuperseded"):
                sup_us = parse_iso_to_us(opt.get("supersededAt")) or resp_us
                assert bid_created_us <= ts_us < sup_us, f"Historical v1 event out of [createdAt, supersededAt): {j['event_uid']}"
                v1_hist_events += 1
                v1_hist_bids.add(bid_id)
            else:
                assert ts_us >= resp_us, f"Active-option event before respondAt: {j['event_uid']}"
                if bid_id in sup_opts_by_bid:
                    v2_hist_bids.add(bid_id)
        else:
            assert ts_us >= resp_us, f"Bid event before respondAt: {j['event_uid']}"

        # Specific event enum & invariant checks
        if ename == "offer_card_impression":
            imps_per_bid[bid_id] += 1
            imp_positions_by_bid[bid_id].add(int(p["card_position"]))
            tl = sub_timeline_by_req.get(req_id, [])
            avail_v2 = sum(1 for r_u, _, _, _ in tl if r_u <= ts_us)
            avail_v1 = sum(1 for _, init_u, _, _ in tl if init_u <= ts_us)
            assert avail_v2 == avail_v1, f"GA4-POS-01 v1/v2 ambiguity on imp {j['event_uid']}"
            assert int(p["total_offers_count"]) == avail_v2, f"GA4-POS-01 imp total mismatch on {j['event_uid']}: {p['total_offers_count']} != {avail_v2}"
            assert 1 <= int(p["card_position"]) <= avail_v2, f"GA4-POS-01 imp pos>{avail_v2} on {j['event_uid']}"
            if int(p["is_qualified_impression"]) == 0:
                unqualified_imp_count += 1
        elif ename == "offer_card_photo_slide":
            assert int(p["slide_index"]) >= 1, f"0-based slide_index on {j['event_uid']}"
            photo_slides_by_bid[bid_id].append(int(p["slide_index"]))
        elif ename == "offer_room_option_switch":
            opt = opt_by_id[ro_id]
            if opt.get("isSuperseded"):
                assert len(sup_opts_by_bid[bid_id]) >= 2, f"v1 switch on 1-option bid {bid_id}"
            else:
                assert len(active_opts_by_bid[bid_id]) >= 2, f"offer_room_option_switch on 1-option bid {bid_id}"
            room_switches_by_bid[bid_id].append(int(p["room_option_index"]))
        elif ename == "offer_browse_click":
            assert p["trigger_element"] in enums["offer_browse_click_trigger_element"]
            tl = sub_timeline_by_req.get(req_id, [])
            avail_v2 = sum(1 for r_u, _, _, _ in tl if r_u <= ts_us)
            avail_v1 = sum(1 for _, init_u, _, _ in tl if init_u <= ts_us)
            assert avail_v2 == avail_v1, f"GA4-POS-01 v1/v2 ambiguity on browse {j['event_uid']}"
            assert 1 <= int(p["card_position"]) <= avail_v2, f"GA4-POS-01 browse pos>{avail_v2} on {j['event_uid']}"
            browse_vs.add(p["view_session_id"])
        elif ename == "explore_stay_modal_view":
            assert p["trigger_element"] in enums["explore_stay_modal_view_trigger_element"]
            modal_view_vs.add(p["view_session_id"])
            detail_viewed_bids.add(bid_id)
            req_has_detail_or_select.add(req_id)
        elif ename == "explore_stay_description_engage":
            assert p["action_type"] in enums["explore_stay_description_engage_action_type"]
        elif ename == "explore_stay_gallery_open":
            assert p["trigger_element"] in enums["explore_stay_gallery_open_trigger_element"]
            gallery_open_vs.add(p["view_session_id"])
        elif ename == "explore_stay_media_click":
            assert p["action_type"] in enums["explore_stay_media_click_action_type"]
            media_click_vs.add(p["view_session_id"])
            if p["media_type"] == "video":
                video_media_clicks += 1
        elif ename == "explore_stay_map_interact":
            assert p["map_action"] in enums["explore_stay_map_interact_map_action"]
            map_interact_bids.add(bid_id)
        elif ename == "explore_stay_review_inspect":
            assert int(branches[bid["hotelBranch"]]["reviewCount"]) > 0
            review_inspect_bids.add(bid_id)
        elif ename == "explore_stay_ota_compare_click":
            assert p["ota_code"] in enums["explore_stay_ota_compare_click_ota_code"]
            ota_click_bids.add(bid_id)
        elif ename == "offer_card_ota_expand":
            assert p["action_type"] in enums["offer_card_ota_expand_action_type"]
        elif ename == "explore_stay_room_carousel_interact":
            assert int(p["slide_index"]) >= 1
            assert p["action_type"] in enums["explore_stay_room_carousel_interact_action_type"]
        elif ename == "explore_stay_modal_close":
            assert p["close_method"] in enums["explore_stay_modal_close_close_method"]
        elif ename == "offer_card_select_click":
            select_events_by_bid[bid_id] += 1
            direct_select_bids.add(bid_id)
            req_has_detail_or_select.add(req_id)
        elif ename == "explore_stay_select_click":
            select_events_by_bid[bid_id] += 1
            req_has_detail_or_select.add(req_id)
        elif ename == "offer_reject_attempt":
            reject_attempt_bids.add(bid_id)
        elif ename == "offer_reject_confirm":
            reject_confirm_bids.add(bid_id)
        elif ename == "offer_rejection_feedback_submit":
            reject_feedback_bids.add(bid_id)
        elif ename == "explore_stay_active_time_summary":
            active_summary_by_vs[p["view_session_id"]].append(p)
            act_ms = int(p["active_time_ms"])
            if act_ms > max_active_ms_by_bid[bid_id]:
                max_active_ms_by_bid[bid_id] = act_ms

    # Compute diversity & Section 4 metrics
    def has_return_visit(seq: List[int]) -> bool:
        seen: Set[int] = set()
        for idx, val in enumerate(seq):
            if val in seen and seq[idx - 1] != val:
                return True
            seen.add(val)
        return False

    pos_shift_bids = sum(1 for s in imp_positions_by_bid.values() if len(s) >= 2)
    photo_return_bids = sum(1 for seq in photo_slides_by_bid.values() if has_return_visit(seq))
    room_return_bids = sum(1 for seq in room_switches_by_bid.values() if has_return_visit(seq))
    browse_no_modal = len(browse_vs - modal_view_vs)
    direct_select_no_imp = sum(1 for bid_id in direct_select_bids if imps_per_bid[bid_id] == 0)
    media_no_gallery = len(media_click_vs - gallery_open_vs)
    select_retry_bids = sum(1 for c in select_events_by_bid.values() if c >= 2)

    winner_bid_ids = set(booking_by_bid.keys()) | {b["id"] for b in bids if b["bidStatus"] == "accepted"}
    submitted_bid_ids = {b["id"] for b in bids if is_submitted_bid(b, active_opts_by_bid.get(b["id"], []))}
    non_winning_sub_ids = submitted_bid_ids - winner_bid_ids

    selected_without_award = sum(1 for bid_id in non_winning_sub_ids if select_events_by_bid[bid_id] >= 1)
    reject_attempt_no_confirm = len(reject_attempt_bids - reject_confirm_bids)
    reject_confirm_with_fb = len(reject_confirm_bids & reject_feedback_bids)
    multi_session_bid_count = sum(1 for s in sessions_by_bid.values() if len(s) >= 2)

    # Verify cumulative checkpoint strict monotonicity
    cum_sessions = 0
    for vs_id, plist in active_summary_by_vs.items():
        if len(plist) >= 2:
            for i in range(1, len(plist)):
                assert int(plist[i]["checkpoint_seq"]) == int(plist[i - 1]["checkpoint_seq"]) + 1
                assert int(plist[i]["active_time_ms"]) > int(plist[i - 1]["active_time_ms"])
                assert int(plist[i]["interaction_count"]) > int(plist[i - 1]["interaction_count"])
                assert int(plist[i]["max_scroll_depth_pct"]) > int(plist[i - 1]["max_scroll_depth_pct"])
            cum_sessions += 1

    # Missing active time summary among FULL-coverage modal_view sessions
    full_modal_vs = {
        decode_event_params(j["event_params"])["view_session_id"]
        for j in main_events
        if j["event_name"] == "explore_stay_modal_view"
        and obs_bid_by_id[decode_event_params(j["event_params"])["hotel_bid_id"]]["coverage"] == "FULL"
    }
    missing_active_summary_vs = len(full_modal_vs - set(active_summary_by_vs.keys()))

    # Coverage stats
    total_sub = len(submitted_bid_ids)
    unk_plus_part = cov_counts["UNKNOWN"] + cov_counts["PARTIAL"]
    unk_plus_part_ratio = round(unk_plus_part / max(1, total_sub), 4)
    full_bids = [bid_id for bid_id in submitted_bid_ids if obs_bid_by_id[bid_id]["coverage"] == "FULL"]
    full_zero_events = sum(1 for bid_id in full_bids if events_per_bid[bid_id] == 0)

    # Section 4 Behavioral Counter-Example Metrics
    high_imp_loses = sum(1 for bid_id in non_winning_sub_ids if imps_per_bid[bid_id] >= 3)
    long_dwell_loses = sum(1 for bid_id in non_winning_sub_ids if max_active_ms_by_bid[bid_id] >= 60000)
    low_inter_wins = sum(
        1 for bid_id in winner_bid_ids
        if bid_id in submitted_bid_ids
        and obs_bid_by_id[bid_id]["coverage"] == "FULL"
        and bid_id not in detail_viewed_bids
        and events_per_bid[bid_id] <= 2
    )
    direct_select_wins = sum(
        1 for bid_id in winner_bid_ids
        if bid_id in direct_select_bids and bid_id not in detail_viewed_bids
    )
    winner_req_ids = {b["customerRequest"] for b in bids if b["id"] in winner_bid_ids}
    loss_to_other_ids = {
        b["id"] for b in bids
        if b["id"] in non_winning_sub_ids and b["customerRequest"] in winner_req_ids
    }
    ota_winners = len(ota_click_bids & winner_bid_ids)
    ota_losers = len(ota_click_bids & non_winning_sub_ids)
    ota_losers_lto = len(ota_click_bids & loss_to_other_ids)
    map_winners = len(map_interact_bids & winner_bid_ids)
    map_losers = len(map_interact_bids & non_winning_sub_ids)
    map_losers_lto = len(map_interact_bids & loss_to_other_ids)
    rev_winners = len(review_inspect_bids & winner_bid_ids)
    rev_losers = len(review_inspect_bids & non_winning_sub_ids)
    rev_losers_lto = len(review_inspect_bids & loss_to_other_ids)
    high_imp_lto = sum(1 for bid_id in loss_to_other_ids if imps_per_bid[bid_id] >= 3)
    long_dwell_lto = sum(1 for bid_id in loss_to_other_ids if max_active_ms_by_bid[bid_id] >= 60000)

    # Multi-offer no-winner interaction split
    multi_no_win_high = 0
    multi_no_win_low = 0
    for req in requests:
        rid = req["id"]
        if req["requestStatus"] == "open":
            continue
        rb = [b for b in bids_by_req.get(rid, []) if b["id"] in submitted_bid_ids]
        if len(rb) < 2:
            continue
        if any(b["id"] in winner_bid_ids for b in rb):
            continue
        if rid in req_has_detail_or_select:
            multi_no_win_high += 1
        elif all(obs_bid_by_id[b["id"]]["coverage"] == "FULL" for b in rb):
            multi_no_win_low += 1

    # Hard assertions on ALL contract floors
    lo_ev, hi_ev = ga4_rules["target_raw_event_count_range"]
    assert lo_ev <= main_count <= hi_ev, f"Clean event count {main_count} outside [{lo_ev}, {hi_ev}]"
    assert len(group_counts) == 14, f"Expected G01..G13 + SUP (14 keys), got {sorted(group_counts.keys())}"
    for g_idx in range(1, 14):
        assert group_counts[f"G{g_idx:02d}"] > 0, f"Tracking group G{g_idx:02d} has 0 events!"
    assert 0.10 <= unk_plus_part_ratio <= 0.15, f"(UNKNOWN+PARTIAL)/submitted={unk_plus_part_ratio} outside [0.10, 0.15]"
    assert full_zero_events > 0, "Zero FULL-coverage 0-event bids!"
    expected_resub_bids = set(sup_opts_by_bid.keys())
    assert v1_hist_bids == expected_resub_bids, f"Missing v1 hist events on bids: {expected_resub_bids - v1_hist_bids}"
    assert v2_hist_bids == expected_resub_bids, f"Missing v2 post-resubmit room events on bids: {expected_resub_bids - v2_hist_bids}"

    diversity_actuals = {
        "unqualified_impressions_min": (unqualified_imp_count, floors["unqualified_impressions_min"]),
        "position_shift_across_impressions_min": (pos_shift_bids, floors["position_shift_across_impressions_min"]),
        "photo_slide_return_to_previous_min": (photo_return_bids, floors["photo_slide_return_to_previous_min"]),
        "room_switch_return_to_prior_min": (room_return_bids, floors["room_switch_return_to_prior_min"]),
        "browse_click_without_modal_view_min": (browse_no_modal, floors["browse_click_without_modal_view_min"]),
        "direct_select_without_impression_min": (direct_select_no_imp, floors["direct_select_without_impression_min"]),
        "media_click_without_gallery_open_min": (media_no_gallery, floors["media_click_without_gallery_open_min"]),
        "video_media_clicks_min": (video_media_clicks, floors["video_media_clicks_min"]),
        "select_retry_valid_min": (select_retry_bids, floors["select_retry_valid_min"]),
        "selected_without_award_min": (selected_without_award, floors["selected_without_award_min"]),
        "reject_attempt_without_confirm_min": (reject_attempt_no_confirm, floors["reject_attempt_without_confirm_min"]),
        "reject_confirm_with_feedback_min": (reject_confirm_with_fb, floors["reject_confirm_with_feedback_min"]),
        "multi_session_revisit_bids_min": (multi_session_bid_count, floors["multi_session_revisit_bids_min"]),
        "missing_active_time_summary_sessions_min": (missing_active_summary_vs, floors["missing_active_time_summary_sessions_min"]),
        "cumulative_checkpoint_sessions_min": (cum_sessions, floors["cumulative_checkpoint_sessions_min"]),
    }
    s4_actuals = {
        "high_impression_loses_min": (high_imp_loses, s4_beh["high_impression_loses_min"]),
        "long_dwell_loses_min": (long_dwell_loses, s4_beh["long_dwell_loses_min"]),
        "low_interaction_wins_min": (low_inter_wins, s4_beh["low_interaction_wins_min"]),
        "direct_select_wins_min": (direct_select_wins, s4_beh["direct_select_wins_min"]),
        "ota_compare_click_on_winners_min": (ota_winners, s4_beh["ota_compare_click_on_winners_min"]),
        "ota_compare_click_on_losers_min": (ota_losers, s4_beh["ota_compare_click_on_losers_min"]),
        "map_interact_on_winners_min": (map_winners, s4_beh["map_interact_on_winners_min"]),
        "map_interact_on_losers_min": (map_losers, s4_beh["map_interact_on_losers_min"]),
        "review_inspect_on_winners_min": (rev_winners, s4_beh["review_inspect_on_winners_min"]),
        "review_inspect_on_losers_min": (rev_losers, s4_beh["review_inspect_on_losers_min"]),
        "selected_without_award_min": (selected_without_award, s4_beh["selected_without_award_min"]),
        "multi_offer_no_winner_high_interaction_min": (multi_no_win_high, s4_comp["multi_offer_no_winner_high_interaction_min"]),
        "multi_offer_no_winner_zero_or_low_interaction_min": (multi_no_win_low, s4_comp["multi_offer_no_winner_zero_or_low_interaction_min"]),
    }

    failed_floors: List[str] = []
    for k, (act, req_min) in {**diversity_actuals, **s4_actuals}.items():
        if act < req_min:
            failed_floors.append(f"{k}: actual={act} < min={req_min}")
    if failed_floors:
        raise AssertionError("Quota/floor failures:\n  - " + "\n  - ".join(failed_floors))

    return {
        "clean_event_count": main_count,
        "jsonl_csv_parity_verified": True,
        "ga4_causal_01_post_award_violations": 0,
        "ga4_pos_01_causal_count_or_pos_violations": 0,
        "class_b_ga4_row_count": qt_count,
        "class_b_obs_window_row_count": len(qt_obs_rows),
        "class_b_jsonl_csv_parity_verified": True,
        "tracking_group_counts": {k: group_counts[k] for k in sorted(group_counts.keys())},
        "event_name_counts": {k: event_name_counts[k] for k in sorted(event_name_counts.keys())},
        "month_counts_utc": {k: month_counts[k] for k in sorted(month_counts.keys())},
        "platform_counts": {k: platform_counts[k] for k in sorted(platform_counts.keys())},
        "observation_windows_summary": {
            "request_windows_total": len(obs_reqs),
            "request_source_complete_true": sum(1 for r in obs_reqs if r["sourceComplete"]),
            "request_source_complete_false": sum(1 for r in obs_reqs if not r["sourceComplete"]),
            "bid_windows_total": len(obs_bids),
            "bid_coverage_counts": {k: cov_counts[k] for k in sorted(cov_counts.keys())},
            "submitted_bids_total": total_sub,
            "unknown_plus_partial_share_of_submitted": unk_plus_part_ratio,
            "full_coverage_zero_event_bids": full_zero_events,
            "full_coverage_zero_event_share": round(full_zero_events / max(1, len(full_bids)), 4),
        },
        "class_a_ga4_counts": {
            "historical_room_option_v1_bids": len(v1_hist_bids),
            "historical_room_option_v2_bids": len(v2_hist_bids),
            "historical_room_option_v1_events": v1_hist_events,
            "cumulative_checkpoint_sessions": cum_sessions,
        },
        "diversity_floors_audit": {k: {"actual": a, "min": m, "pass": a >= m} for k, (a, m) in diversity_actuals.items()},
        "section4_behavior_audit": {k: {"actual": a, "min": m, "pass": a >= m} for k, (a, m) in s4_actuals.items()},
        "section4_loss_to_other_strict_subset": {
            "high_impression_loses_lto": high_imp_lto,
            "long_dwell_loses_lto": long_dwell_lto,
            "ota_compare_click_on_losers_lto": ota_losers_lto,
            "map_interact_on_losers_lto": map_losers_lto,
            "review_inspect_on_losers_lto": rev_losers_lto,
        },
    }


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------

def main() -> int:
    t0 = time.monotonic()
    with CONTRACT_PATH.open("r", encoding="utf-8") as fh:
        contract = json.load(fh)

    d02 = contract["output_paths"]["d02_files"]
    d03 = contract["output_paths"]["d03_files"]

    # Verify D02 inputs exist
    required_be = [
        REPO_ROOT / d02["hotel_branches"],
        REPO_ROOT / d02["hotel_room_configs"],
        REPO_ROOT / d02["customer_requests"],
        REPO_ROOT / d02["hotel_bids"],
        REPO_ROOT / d02["bid_room_options"],
        REPO_ROOT / d02["accommodation_bookings"],
    ]
    missing = [str(p) for p in required_be if not p.exists()]
    if missing:
        print(f"ERROR: Missing D02 BE files:\n  - " + "\n  - ".join(missing), file=sys.stderr)
        return 1

    print("[1/5] Loading D02 BE JSONL entities...")
    branches = {r["id"]: r for r in load_jsonl(REPO_ROOT / d02["hotel_branches"])}
    room_configs = {r["id"]: r for r in load_jsonl(REPO_ROOT / d02["hotel_room_configs"])}
    requests = load_jsonl(REPO_ROOT / d02["customer_requests"])
    bids = load_jsonl(REPO_ROOT / d02["hotel_bids"])
    bid_room_options = load_jsonl(REPO_ROOT / d02["bid_room_options"])
    bookings = load_jsonl(REPO_ROOT / d02["accommodation_bookings"])
    print(
        f"      Loaded branches={len(branches)}, rooms={len(room_configs)}, "
        f"requests={len(requests)}, bids={len(bids)}, options={len(bid_room_options)}, bookings={len(bookings)}"
    )

    be_manifest_path = REPO_ROOT / d02["manifest"]
    be_manifest = json.loads(be_manifest_path.read_text(encoding="utf-8")) if be_manifest_path.exists() else None

    print("[2/5] Generating clean GA4 raw events + observation_windows...")
    event_pairs, obs_requests, obs_bids, extra_meta = generate_clean_ga4(
        contract, branches, room_configs, requests, bids, bid_room_options, bookings, be_manifest=be_manifest
    )
    print(f"      Generated {len(event_pairs):,} clean GA4 events, {len(obs_requests):,} req windows, {len(obs_bids):,} bid windows.")

    print("[3/5] Generating Class B isolated GA4 + observation_windows fault fixtures...")
    qt_events, qt_obs_windows, qt_registry = generate_class_b_ga4(contract, requests, bids, bid_room_options)
    print(f"      Generated {len(qt_events)} Class B GA4 rows (28 unique IDs) + {len(qt_obs_windows)} obs_window row.")

    print("[4/5] Writing dual-format JSONL + 15-col CSV + observation_windows files...")
    jsonl_path = REPO_ROOT / d03["ga4_raw_events_jsonl"]
    csv_path = REPO_ROOT / d03["ga4_raw_events_csv"]
    obs_req_path = REPO_ROOT / d03["observation_windows_requests"]
    obs_bid_path = REPO_ROOT / d03["observation_windows_bids"]
    qt_jsonl_path = REPO_ROOT / d03["quality_test_files"]["ga4_events_jsonl"]
    qt_csv_path = REPO_ROOT / d03["quality_test_files"]["ga4_events_csv"]
    qt_obs_path = REPO_ROOT / d03["quality_test_files"]["observation_windows"]
    manifest_path = REPO_ROOT / d03["manifest"]

    write_dual_ga4_files(jsonl_path, csv_path, event_pairs)
    write_jsonl(obs_req_path, obs_requests)
    write_jsonl(obs_bid_path, obs_bids)
    write_dual_ga4_files(qt_jsonl_path, qt_csv_path, qt_events)
    write_jsonl(qt_obs_path, qt_obs_windows)

    print("[5/5] Running comprehensive zero-trust self-audit & JSONL<->CSV parity verification...")
    audit = self_audit(
        contract,
        branches,
        requests,
        bids,
        bid_room_options,
        bookings,
        jsonl_path,
        csv_path,
        obs_req_path,
        obs_bid_path,
        qt_jsonl_path,
        qt_csv_path,
        qt_obs_path,
        be_manifest=be_manifest,
    )

    elapsed = round(time.monotonic() - t0, 2)
    manifest = {
        "schema_version": "1.0.0",
        "generator": "scripts/generate_ga4_data.py",
        "scope": "STEP 03 ONLY (GA4 Raw Events + observation_windows Mock Metadata + Class B GA4 Fault Fixtures)",
        "seeds": {
            "ga4_seed": int(contract["determinism"]["ga4_seed"]),
            "quality_test_seed": int(contract["determinism"]["quality_test_seed"]),
        },
        "runtime_seconds": elapsed,
        "output_files": {
            "ga4_raw_events_jsonl": {"path": d03["ga4_raw_events_jsonl"], "bytes": jsonl_path.stat().st_size, "rows": audit["clean_event_count"], "sha256": sha256_file(jsonl_path)},
            "ga4_raw_events_csv": {"path": d03["ga4_raw_events_csv"], "bytes": csv_path.stat().st_size, "rows": audit["clean_event_count"], "sha256": sha256_file(csv_path)},
            "observation_windows_requests": {"path": d03["observation_windows_requests"], "bytes": obs_req_path.stat().st_size, "rows": len(obs_requests), "sha256": sha256_file(obs_req_path)},
            "observation_windows_bids": {"path": d03["observation_windows_bids"], "bytes": obs_bid_path.stat().st_size, "rows": len(obs_bids), "sha256": sha256_file(obs_bid_path)},
            "ga4_quality_test_events_jsonl": {"path": d03["quality_test_files"]["ga4_events_jsonl"], "bytes": qt_jsonl_path.stat().st_size, "rows": audit["class_b_ga4_row_count"], "sha256": sha256_file(qt_jsonl_path)},
            "ga4_quality_test_events_csv": {"path": d03["quality_test_files"]["ga4_events_csv"], "bytes": qt_csv_path.stat().st_size, "rows": audit["class_b_ga4_row_count"], "sha256": sha256_file(qt_csv_path)},
            "observation_windows_quality_test": {"path": d03["quality_test_files"]["observation_windows"], "bytes": qt_obs_path.stat().st_size, "rows": audit["class_b_obs_window_row_count"], "sha256": sha256_file(qt_obs_path)},
        },
        "audit_summary": audit,
        "class_a_ga4_registry": {
            "historical_room_option": extra_meta["historical_room_option_registry"],
            "cumulative_checkpoint": extra_meta["cumulative_checkpoint_registry"],
        },
        "class_b_ga4_registry": qt_registry,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(f"\nDONE in {elapsed:.2f}s — ALL SELF-AUDIT CHECKS PASSED!")
    print(f"  Clean GA4 events (JSONL == CSV): {audit['clean_event_count']:,}")
    print(f"  13-Group + SUP counts: {audit['tracking_group_counts']}")
    print(f"  Coverage breakdown: {audit['observation_windows_summary']['bid_coverage_counts']} "
          f"(UNKNOWN+PARTIAL={audit['observation_windows_summary']['unknown_plus_partial_share_of_submitted']*100:.2f}%, "
          f"FULL-zero={audit['observation_windows_summary']['full_coverage_zero_event_bids']:,})")
    print(f"  Class A GA4: v1_hist_bids={audit['class_a_ga4_counts']['historical_room_option_v1_bids']}, "
          f"cumulative_sessions={audit['class_a_ga4_counts']['cumulative_checkpoint_sessions']}")
    print(f"  Class B GA4: {audit['class_b_ga4_row_count']} rows (28 unique IDs) + {audit['class_b_obs_window_row_count']} obs_window row")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
