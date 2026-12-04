#!/usr/bin/env python3
"""
D02 BE Synthetic Dataset Generator (STEP 02 — GoodNStay BE Logical Export)
goodNstay STEP 02-03 MVP Synthetic Input Data (20 Hotels, 15 Months)

Reads all parameters, hotel profiles, monthly bid targets, catalogs, counter-example
quotas, Class A special cases, and Class B isolated quality test specs directly from:
  mvp-step02-03-input-data/config/generation_contract.json

Writes strictly to contracted D02 & BE Class B paths:
  - d02_be_dataset/hotel_branches.jsonl
  - d02_be_dataset/hotel_room_configs.jsonl
  - d02_be_dataset/customer_requests.jsonl
  - d02_be_dataset/hotel_bids.jsonl
  - d02_be_dataset/bid_room_options.jsonl
  - d02_be_dataset/accommodation_bookings.jsonl
  - d02_be_dataset/catalog_reference.json
  - d02_be_dataset/be_generation_manifest.json
  - quality_test_cases/qt_customer_requests.jsonl
  - quality_test_cases/qt_hotel_bids.jsonl
  - quality_test_cases/qt_accommodation_bookings.jsonl

Scope guardrail: STEP 02 raw BE logical export ONLY. Zero derived STEP 01 / STEP 04
outcomes, enums, or KPI columns. 100% deterministic from contract seeds.
"""

from __future__ import annotations

import calendar
import hashlib
import json
import math
import random
import re
import statistics
import sys
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any


PROJECT_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = PROJECT_DIR.parent
CONTRACT_PATH = PROJECT_DIR / "config" / "generation_contract.json"
BE_DICT_PATH = PROJECT_DIR / "d01_data_dictionary" / "BE_data_dictionary.csv"

CUTOFF_STR = "2026-12-01T00:00:00Z"
CUTOFF_DT = datetime(2026, 12, 1, 0, 0, 0, tzinfo=timezone.utc)
WINDOW_START_DT = datetime(2025, 9, 1, 0, 0, 0, tzinfo=timezone.utc)


def fmt_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_utc(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def weighted_choice(rng: random.Random, items: list[Any], weights: list[float]) -> Any:
    total = sum(weights)
    r = rng.random() * total
    acc = 0.0
    for item, w in zip(items, weights):
        acc += w
        if r <= acc:
            return item
    return items[-1]


def weighted_sample_without_replacement(
    rng: random.Random, items: list[Any], weights: list[float], k: int
) -> list[Any]:
    pool = list(zip(items, weights))
    chosen: list[Any] = []
    for _ in range(min(k, len(pool))):
        total = sum(w for _, w in pool)
        if total <= 0:
            idx = rng.randrange(len(pool))
        else:
            r = rng.random() * total
            acc = 0.0
            idx = len(pool) - 1
            for i, (_, w) in enumerate(pool):
                acc += w
                if r <= acc:
                    idx = i
                    break
        chosen.append(pool.pop(idx)[0])
    return chosen


def largest_remainder_apportion(weights: dict[str, float], total: int) -> dict[str, int]:
    keys = sorted(weights.keys())
    w_sum = sum(weights[k] for k in keys)
    raw = {k: (weights[k] / w_sum) * total for k in keys}
    floors = {k: int(math.floor(raw[k])) for k in keys}
    rem = total - sum(floors.values())
    remainders = sorted(keys, key=lambda k: (-(raw[k] - floors[k]), k))
    for k in remainders[:rem]:
        floors[k] += 1
    return floors


def round_local_price(amount: float, currency: str) -> int:
    if currency == "VND":
        step = 10000
        return max(step, int(round(amount / step)) * step)
    if currency == "KRW":
        step = 1000
        return max(step, int(round(amount / step)) * step)
    return max(1, int(round(amount)))


def build_room_config_export(
    hotel_record: dict[str, Any], raw_rc: dict[str, Any]
) -> dict[str, Any]:
    ota_profile = raw_rc["otaProfile"]
    p = raw_rc["pricePerNight"]
    agoda = raw_rc["comparePriceAgoda"]
    booking = raw_rc["comparePriceBooking"]
    if ota_profile == "full":
        pricing_otas: dict[str, Any] | None = {
            "agoda": agoda,
            "booking": booking,
            "trip": round(p * 1.16),
            "expedia": round(p * 1.19),
            "basis": "PER_NIGHT_BASE_LOCAL",
            "comparable": True,
        }
    elif ota_profile == "partial":
        pricing_otas = {
            "agoda": agoda,
            "booking": None,
            "trip": None,
            "expedia": None,
            "basis": "PER_NIGHT_BASE_LOCAL",
            "comparable": True,
        }
    elif ota_profile == "missing":
        pricing_otas = None
    elif ota_profile == "non_comparable":
        pricing_otas = {
            "agoda": agoda,
            "booking": booking,
            "trip": None,
            "expedia": None,
            "basis": "PER_NIGHT_TAX_INCLUDED_MIXED",
            "comparable": False,
        }
    else:
        raise ValueError(f"Unknown otaProfile: {ota_profile}")

    return {
        "id": raw_rc["id"],
        "hotelBranch": hotel_record["id"],
        "roomName": raw_rc["roomName"],
        "roomType": raw_rc["roomType"],
        "bedType": raw_rc["bedType"],
        "viewType": raw_rc["viewType"],
        "maxGuestPerRoom": raw_rc["maxGuestPerRoom"],
        "pricePerNight": raw_rc["pricePerNight"],
        "currency": hotel_record["currency"],
        "minNights": raw_rc["minNights"],
        "stockCount": raw_rc["stockCount"],
        "isVisible": raw_rc["isVisible"],
        "isAutoBidEnabled": raw_rc["isAutoBidEnabled"],
        "comparePriceAgoda": raw_rc["comparePriceAgoda"],
        "comparePriceBooking": raw_rc["comparePriceBooking"],
        "pricingCompareOTAs": pricing_otas,
        "mediaCount": raw_rc["mediaCount"],
    }


def eligible_room_configs_for_hotel(
    hotel_rcs: list[dict[str, Any]],
    req_room_types: list[str],
    nights: int,
    room_count: int,
    guest_count: int,
) -> list[dict[str, Any]]:
    """
    Exact implementation of eligible_pool_filter from generation_contract.json:
      - isVisible == True and stockCount >= 1
      - hard rule accommodation.room (or 'anyRoom')
      - minNights <= nights
      - capacity: exists integer qty[i] in [0, stockCount[i]] with sum(qty) == room_count
        and sum(qty[i] * maxGuestPerRoom[i]) >= guest_count.
    Returns matching eligible room configs if hotel passes, else [].
    """
    any_room = "anyRoom" in req_room_types
    cand = [
        rc
        for rc in hotel_rcs
        if rc["isVisible"]
        and rc["stockCount"] >= 1
        and rc["minNights"] <= nights
        and (any_room or rc["roomType"] in req_room_types)
    ]
    if not cand:
        return []
    total_stock = sum(rc["stockCount"] for rc in cand)
    if total_stock < room_count:
        return []
    # Maximum achievable guest capacity across room_count rooms respecting stockCount
    ordered = sorted(cand, key=lambda r: (-r["maxGuestPerRoom"], r["id"]))
    rem_rooms = room_count
    max_cap = 0
    for rc in ordered:
        take = min(rem_rooms, rc["stockCount"])
        max_cap += take * rc["maxGuestPerRoom"]
        rem_rooms -= take
        if rem_rooms == 0:
            break
    if max_cap < guest_count:
        return []
    return cand


def hotel_passes_filter(
    hotel_be: dict[str, Any],
    hotel_rcs: list[dict[str, Any]],
    req_room_types: list[str],
    filter_options: dict[str, Any],
    nights: int,
    room_count: int,
    guest_count: int,
) -> list[dict[str, Any]]:
    star_min = filter_options.get("starRatingMin")
    if star_min is not None and hotel_be["starRating"] < star_min:
        return []
    return eligible_room_configs_for_hotel(
        hotel_rcs, req_room_types, nights, room_count, guest_count
    )


def allocate_rooms(
    rng: random.Random,
    cand_rcs: list[dict[str, Any]],
    room_count: int,
    guest_count: int,
    req_bed_types: list[str],
    req_view_types: list[str],
    prefer_multi_line: bool,
) -> list[tuple[dict[str, Any], int]]:
    """
    Deterministically select a valid room allocation [(rc, qty), ...] such that:
      - each rc is in cand_rcs, qty >= 1, qty <= rc['stockCount']
      - sum(qty) == room_count
      - sum(qty * rc['maxGuestPerRoom']) >= guest_count
    """
    any_bed = "anyBed" in req_bed_types
    any_view = "anyView" in req_view_types

    def rc_pref_score(rc: dict[str, Any]) -> float:
        s = 1.0
        if any_bed or rc["bedType"] in req_bed_types:
            s += 1.5
        if any_view or rc["viewType"] in req_view_types:
            s += 1.2
        return s

    if room_count == 1:
        valid = [rc for rc in cand_rcs if rc["maxGuestPerRoom"] >= guest_count and rc["stockCount"] >= 1]
        weights = [rc_pref_score(rc) for rc in valid]
        chosen = weighted_choice(rng, valid, weights)
        return [(chosen, 1)]

    # Try 2-line allocation when prefer_multi_line and len(cand_rcs) >= 2
    two_line_pairs: list[tuple[tuple[dict[str, Any], int], tuple[dict[str, Any], int], float]] = []
    if len(cand_rcs) >= 2:
        for i in range(len(cand_rcs)):
            for j in range(i + 1, len(cand_rcs)):
                r1, r2 = cand_rcs[i], cand_rcs[j]
                for q1 in range(1, min(room_count - 1, r1["stockCount"]) + 1):
                    q2 = room_count - q1
                    if q2 < 1 or q2 > r2["stockCount"]:
                        continue
                    if q1 * r1["maxGuestPerRoom"] + q2 * r2["maxGuestPerRoom"] >= guest_count:
                        score = rc_pref_score(r1) + rc_pref_score(r2)
                        two_line_pairs.append(((r1, q1), (r2, q2), score))

    single_line_cands = [
        rc
        for rc in cand_rcs
        if rc["stockCount"] >= room_count
        and room_count * rc["maxGuestPerRoom"] >= guest_count
    ]

    if prefer_multi_line and two_line_pairs:
        pick = weighted_choice(
            rng,
            [(a, b) for a, b, _ in two_line_pairs],
            [s for _, _, s in two_line_pairs],
        )
        return [pick[0], pick[1]]

    if single_line_cands:
        chosen = weighted_choice(
            rng, single_line_cands, [rc_pref_score(rc) for rc in single_line_cands]
        )
        return [(chosen, room_count)]

    if two_line_pairs:
        pick = weighted_choice(
            rng,
            [(a, b) for a, b, _ in two_line_pairs],
            [s for _, _, s in two_line_pairs],
        )
        return [pick[0], pick[1]]

    # Greedy multi-line fallback (guaranteed to succeed because hotel passed capacity check)
    ordered = sorted(cand_rcs, key=lambda r: (-r["maxGuestPerRoom"], r["id"]))
    rem = room_count
    alloc: list[tuple[dict[str, Any], int]] = []
    for rc in ordered:
        take = min(rem, rc["stockCount"])
        if take > 0:
            alloc.append((rc, take))
            rem -= take
        if rem == 0:
            break
    return alloc


def sample_party_and_rooms(
    rng: random.Random, joint_cfg: dict[str, Any]
) -> tuple[str, int, int, dict[str, int]]:
    profiles = ["solo", "couple", "family", "group"]
    p_weights = [joint_cfg[p]["weight"] for p in profiles]
    profile = weighted_choice(rng, profiles, p_weights)
    pcfg = joint_cfg[profile]

    rc_keys = sorted(pcfg["room_count_weights"].keys(), key=int)
    rc_weights = [pcfg["room_count_weights"][k] for k in rc_keys]
    rc_key = weighted_choice(rng, rc_keys, rc_weights)
    room_count = int(rc_key)

    g_bounds = pcfg["guests_by_room_count"][rc_key]
    adults = rng.randint(g_bounds["adults"][0], g_bounds["adults"][1])
    children = rng.randint(g_bounds["children"][0], g_bounds["children"][1])
    infants = rng.randint(g_bounds["infants"][0], g_bounds["infants"][1])
    pets = 1 if rng.random() < pcfg["pets_prob"] else 0

    guest_count = adults + children + infants
    # Guarantee 1 <= roomCount <= guestCount and ceil(guestCount / roomCount) <= 4
    while guest_count < room_count:
        adults += 1
        guest_count = adults + children + infants
    while math.ceil(guest_count / room_count) > 4:
        if infants > 0:
            infants -= 1
        elif children > 0:
            children -= 1
        else:
            adults -= 1
        guest_count = adults + children + infants

    comp = {"adults": adults, "children": children, "infants": infants, "pets": pets}
    return profile, room_count, guest_count, comp


def sample_bucket_int(rng: random.Random, buckets: list[dict[str, Any]]) -> int:
    b = weighted_choice(rng, buckets, [x["weight"] for x in buckets])
    return rng.randint(b["min"], b["max"])


def compute_match_score_and_unmatched(
    rng: random.Random,
    hotel_be: dict[str, Any],
    alloc: list[tuple[dict[str, Any], int]],
    req_bed_types: list[str],
    req_view_types: list[str],
    req_service_types: list[str],
) -> tuple[float, dict[str, list[str]]]:
    unmatched: dict[str, list[str]] = {}
    score = 100.0

    # Bed soft rule
    alloc_beds = {rc["bedType"] for rc, _ in alloc}
    if "anyBed" not in req_bed_types:
        if not (alloc_beds & set(req_bed_types)):
            unmatched["bedTypes"] = [b for b in req_bed_types if b != "anyBed"]
            score -= 18.0

    # View soft rule
    alloc_views = {rc["viewType"] for rc, _ in alloc if rc["viewType"] is not None}
    if "anyView" not in req_view_types:
        if not (alloc_views & set(req_view_types)):
            unmatched["viewTypes"] = [v for v in req_view_types if v != "anyView"]
            score -= 14.0

    # Service soft rule
    hotel_services = set(hotel_be["serviceTypes"])
    missing_svcs = [s for s in req_service_types if s not in hotel_services]
    if missing_svcs:
        unmatched["serviceTypes"] = missing_svcs
        per_svc = 18.0 / max(1, len(req_service_types))
        score -= per_svc * len(missing_svcs)

    if not unmatched:
        return 100.0, {}

    # Subtle continuous variation while staying strictly < 100.0 and >= 40.0
    score += rng.uniform(-2.5, 2.5)
    score = max(40.0, min(98.5, round(score, 1)))
    return score, unmatched


def build_pricing_details(
    base_price: int,
    currency: str,
    fee_percent: int = 15,
    vat_percent: int = 10,
    price_basis: str = "TAX_AND_FEE_INCLUDED",
) -> dict[str, Any]:
    fee_price = round(base_price * (fee_percent / 100.0))
    sub_total = base_price + fee_price
    vat_price = round(sub_total * (vat_percent / 100.0))
    total_price = sub_total + vat_price
    return {
        "basePrice": base_price,
        "feePercent": fee_percent,
        "feePrice": fee_price,
        "subTotalPrice": sub_total,
        "vat": vat_percent,
        "vatPrice": vat_price,
        "totalPrice": total_price,
        "currency": currency,
        "priceBasis": price_basis,
    }


def build_nightly_breakdown(
    check_in_date: date, nights: int, unit_price: int, qty: int
) -> list[dict[str, Any]]:
    rows = []
    for d in range(nights):
        day_str = (check_in_date + timedelta(days=d)).isoformat()
        rows.append(
            {
                "date": day_str,
                "unitPrice": unit_price,
                "quantity": qty,
                "lineTotal": unit_price * qty,
            }
        )
    return rows


def build_comparable_bid_ota(
    rng: random.Random,
    alloc: list[tuple[dict[str, Any], int]],
    ota_profiles_by_rc: dict[str, str],
    nights: int,
    currency: str,
) -> dict[str, Any] | None:
    """
    Build comparable TOTAL_STAY_TAX_INCLUDED OTA comparison for normal submitted bids.
    Non-comparable OTA bids (comparable=False) are strictly reserved for the exact 24
    registered Class A ota_compare_non_comparable_basis cases!
    """
    primary_rc = alloc[0][0]
    prof = ota_profiles_by_rc[primary_rc["id"]]
    if prof == "missing":
        return None
    # For room configs marked 'non_comparable', keep clean bids either None or comparable
    # so exact count(comparable == False) on hotel_bids equals registered Class A = 24.
    if prof == "non_comparable":
        if rng.random() < 0.55:
            return None
        prof = "partial"

    mult = 1.15 * 1.10 * rng.uniform(0.97, 1.04)
    agoda_base = 0.0
    booking_base = 0.0
    has_booking = True
    trip_base = 0.0
    expedia_base = 0.0
    for rc, qty in alloc:
        p_night = rc["pricePerNight"]
        ag = rc["comparePriceAgoda"] if rc["comparePriceAgoda"] else round(p_night * 1.15)
        bk = rc["comparePriceBooking"]
        if bk is None:
            has_booking = False
            bk = round(p_night * 1.18)
        agoda_base += ag * qty * nights
        booking_base += bk * qty * nights
        trip_base += round(p_night * 1.16) * qty * nights
        expedia_base += round(p_night * 1.19) * qty * nights

    if prof == "full" and has_booking:
        return {
            "agoda": round_local_price(agoda_base * mult, currency),
            "booking": round_local_price(booking_base * mult, currency),
            "trip": round_local_price(trip_base * mult, currency),
            "expedia": round_local_price(expedia_base * mult, currency),
            "basis": "TOTAL_STAY_TAX_INCLUDED",
            "comparable": True,
        }
    return {
        "agoda": round_local_price(agoda_base * mult, currency),
        "booking": round_local_price(booking_base * mult, currency) if (has_booking and rng.random() < 0.4) else None,
        "trip": None,
        "expedia": None,
        "basis": "TOTAL_STAY_TAX_INCLUDED",
        "comparable": True,
    }


def sample_day_and_time(
    rng: random.Random,
    year: int,
    month: int,
    dow_weights: list[float],
    peak_days: set[int],
    max_day_exclusive_buffer_hours: int = 6,
) -> datetime:
    days_in_month = calendar.monthrange(year, month)[1]
    days = list(range(1, days_in_month + 1))
    weights = []
    for d in days:
        wd = date(year, month, d).weekday()  # Mon=0 .. Sun=6
        w = dow_weights[wd]
        if d in peak_days:
            w *= 1.80
        # Slight deterministic day-level variance via hash-like wave
        w *= 0.90 + 0.20 * ((d * 7 + month * 3) % 5) / 4.0
        weights.append(w)

    chosen_day = weighted_choice(rng, days, weights)
    # Realistic diurnal curve (UTC, covering VN UTC+7 and KR UTC+9 daytime/evening booking peaks)
    hour_weights = [
        0.55, 0.70, 0.95, 1.15, 1.30, 1.35, 1.40, 1.45,
        1.45, 1.50, 1.65, 1.85, 2.00, 1.95, 1.75, 1.35,
        0.95, 0.60, 0.40, 0.30, 0.25, 0.25, 0.30, 0.40,
    ]
    if chosen_day == days_in_month:
        max_hour = 24 - max_day_exclusive_buffer_hours - 1
        hours = list(range(0, max_hour + 1))
        h = weighted_choice(rng, hours, hour_weights[: len(hours)])
    else:
        h = weighted_choice(rng, list(range(24)), hour_weights)
    m = rng.randint(0, 59)
    s = rng.randint(0, 59)
    return datetime(year, month, chosen_day, h, m, s, tzinfo=timezone.utc)


def generate_be_dataset() -> None:
    t0 = time.monotonic()
    with CONTRACT_PATH.open("r", encoding="utf-8") as f:
        contract = json.load(f)

    be_seed = int(contract["determinism"]["be_seed"])
    qt_seed = int(contract["determinism"]["quality_test_seed"])

    rng_req = random.Random(be_seed)
    rng_bid = random.Random(be_seed + 101)
    rng_class_a = random.Random(be_seed + 202)
    rng_class_b = random.Random(qt_seed)

    # 1. Static Master Entities: hotel_branches (20) & hotel_room_configs (90)
    hotel_branches: list[dict[str, Any]] = []
    hotel_room_configs: list[dict[str, Any]] = []
    hotel_profiles: dict[str, dict[str, Any]] = {}
    hotel_by_id: dict[str, dict[str, Any]] = {}
    rcs_by_hotel: dict[str, list[dict[str, Any]]] = defaultdict(list)
    ota_profile_by_rc: dict[str, str] = {}
    hotels_by_country: dict[str, list[str]] = defaultdict(list)
    hotels_by_province: dict[str, list[str]] = defaultdict(list)
    provinces_by_country: dict[str, list[str]] = defaultdict(list)

    for h in contract["hotels"]:
        be_rec = dict(h["be_record"])
        hid = be_rec["id"]
        cc = be_rec["countryCode"]
        prov = be_rec["provinceCode"]
        hotel_branches.append(be_rec)
        hotel_by_id[hid] = be_rec
        hotel_profiles[hid] = dict(h["generator_profile"])
        hotels_by_country[cc].append(hid)
        hotels_by_province[prov].append(hid)
        if prov not in provinces_by_country[cc]:
            provinces_by_country[cc].append(prov)
        for raw_rc in h["room_configs"]:
            rc_exp = build_room_config_export(be_rec, raw_rc)
            hotel_room_configs.append(rc_exp)
            rcs_by_hotel[hid].append(rc_exp)
            ota_profile_by_rc[raw_rc["id"]] = raw_rc["otaProfile"]

    # Precompute catalog helpers
    catalogs = contract["catalogs"]
    acfg_ref = {
        "id": catalogs["accommodation_config"]["id"],
        "code": catalogs["accommodation_config"]["code"],
    }
    locations_cfg = catalogs["locations"]
    bed_types_allowed = catalogs["bedTypes_request_allowed"]
    view_types_allowed = catalogs["viewTypes_mock_only"]["request_allowed"]
    service_types_verified = catalogs["serviceTypes_verified"]
    sys_params = catalogs["system_parameters"]
    fee_pct = int(sys_params["FEE_PERCENT"])
    vat_pct = int(sys_params["VAT_PERCENT"])
    max_guests_auto = int(sys_params["MAX_GUESTS_FOR_AUTOBID"])
    max_rooms_auto = int(sys_params["MAX_ROOMS_FOR_AUTOBID"])
    bid_ttl_sec = int(sys_params["BID_TTL_HOURS"]) * 3600

    be_rules = contract["be_generation_rules"]
    req_div = be_rules["request_diversity"]
    joint_cfg = req_div["joint_party_profile_and_room_count"]
    nights_buckets = req_div["stay_nights_buckets"]
    lead_buckets = req_div["lead_time_days_buckets"]
    svc_count_keys = sorted(req_div["service_count_weights"].keys(), key=int)
    svc_count_weights = [req_div["service_count_weights"][k] for k in svc_count_keys]
    bid_rules = be_rules["bid_level_rules"]
    manual_rt_buckets = bid_rules["manual_bid_response_time_buckets_sec"]
    auto_rt_min, auto_rt_max = bid_rules["auto_bid_guardrails"]["response_time_sec_range"]
    subsecond_zero_share = float(bid_rules["auto_bid_guardrails"]["subsecond_zero_response_time_share"])
    multi_line_prob = float(bid_rules["multi_line_room_option_prob_when_rooms_ge_2"])
    nightly_bd_prob = float(bid_rules["nightly_breakdown_populated_prob"])
    other_pref_tags = ["quietRoom", "highFloor", "nonSmoking", "earlyCheckin"]

    monthly_cfg = contract["monthly_bid_targets"]
    dow_weights = monthly_cfg["day_of_week_weights_mon_to_sun"]
    traj_curves = monthly_cfg["trajectory_curves_15_months"]
    months_specs = monthly_cfg["months"]

    # Room type preference templates (naturally create varied subsets of size 1..4)
    room_type_templates = [
        (["anyRoom"], 0.50),
        (["standard", "superior", "deluxe"], 0.22),
        (["standard", "superior"], 0.10),
        (["deluxe", "superior"], 0.07),
        (["deluxe", "executive", "suite"], 0.04),
        (["deluxe"], 0.03),
        (["standard"], 0.02),
        (["suite"], 0.01),
        (["executive"], 0.01),
    ]
    rt_tpl_items = [x[0] for x in room_type_templates]
    rt_tpl_weights = [x[1] for x in room_type_templates]

    filter_opt_templates = [
        ({}, 0.85),
        ({"starRatingMin": 3}, 0.07),
        ({"starRatingMin": 4}, 0.05),
        ({"starRatingMin": 5}, 0.03),
    ]
    fo_items = [x[0] for x in filter_opt_templates]
    fo_weights = [x[1] for x in filter_opt_templates]

    # 2. Generate Request + Eligible Hotel Pool Skeletons hitting EXACT (month, country) bid targets
    # Each entry in raw_requests holds request metadata + chosen eligible hotel IDs + month context
    raw_requests: list[dict[str, Any]] = []

    for m_idx, m_spec in enumerate(months_specs):
        month_str = m_spec["month"]
        year, month_num = int(month_str[:4]), int(month_str[5:7])

        for cc in ("VN", "KR"):
            target_bids = int(m_spec[cc.lower()])
            is_holiday = bool(m_spec[f"is_holiday_{cc.lower()}"])
            peak_days = set(m_spec[f"mock_peak_days_{cc.lower()}"])
            cc_hotels = hotels_by_country[cc]

            # Apportion exact hotel targets preserving steep trajectory curves and strong
            # non-uniform hotel volume spread while keeping natural matched-request count inside [12k, 14.5k]
            h_weights = {}
            for hid in cc_hotels:
                prof = hotel_profiles[hid]
                traj = prof["trajectory"]
                h_weights[hid] = (prof["base_volume_weight"] ** 0.65) * (traj_curves[traj][m_idx] ** 0.85)
            rem = largest_remainder_apportion(h_weights, target_bids)

            cc_matched_reqs: list[dict[str, Any]] = []
            guard_iters = 0
            while sum(rem.values()) > 0:
                guard_iters += 1
                if guard_iters > 200000:
                    raise RuntimeError(f"Exceeded loop guard for {month_str} {cc}: rem={rem}")

                # Pick province weighted by remaining bids in province
                prov_list = provinces_by_country[cc]
                prov_weights = [sum(rem[h] for h in hotels_by_province[p]) for p in prov_list]
                prov = weighted_choice(rng_req, prov_list, prov_weights)
                pool_hotels = hotels_by_province[prov]
                active_hotels = [h for h in pool_hotels if rem[h] > 0]
                max_active_g = max(
                    max(rc["maxGuestPerRoom"] for rc in rcs_by_hotel[h] if rc["isVisible"] and rc["stockCount"] > 0)
                    for h in active_hotels
                )

                # Sample joint party profile & roomCount compatible with at least 1 active hotel
                for _ in range(12):
                    _, room_count, guest_count, guest_comp = sample_party_and_rooms(rng_req, joint_cfg)
                    if math.ceil(guest_count / room_count) <= max_active_g:
                        break
                else:
                    room_count, guest_count, guest_comp = 1, 2, {"adults": 2, "children": 0, "infants": 0, "pets": 0}

                nights = sample_bucket_int(rng_req, nights_buckets)
                lead_days = sample_bucket_int(rng_req, lead_buckets)

                # Sample roomTypes & filterOptions naturally; retry briefly to get >=1 active eligible hotel
                eligible_active: list[str] = []
                chosen_room_types: list[str] = ["anyRoom"]
                chosen_filter_opts: dict[str, Any] = {}
                for attempt in range(8):
                    if attempt < 6:
                        cand_rts = list(weighted_choice(rng_req, rt_tpl_items, rt_tpl_weights))
                        cand_fo = dict(weighted_choice(rng_req, fo_items, fo_weights))
                    elif attempt == 6:
                        cand_rts = ["anyRoom"]
                        cand_fo = {}
                    else:
                        cand_rts = ["anyRoom"]
                        cand_fo = {}
                        nights = max(nights, 2)

                    ea = [
                        h
                        for h in active_hotels
                        if hotel_passes_filter(
                            hotel_by_id[h], rcs_by_hotel[h], cand_rts, cand_fo, nights, room_count, guest_count
                        )
                    ]
                    if ea:
                        eligible_active = ea
                        chosen_room_types = cand_rts
                        chosen_filter_opts = cand_fo
                        break

                if not eligible_active:
                    # Fallback strictly guaranteed to match an active hotel
                    chosen_room_types = ["anyRoom"]
                    chosen_filter_opts = {}
                    room_count = 1
                    guest_count = 2
                    guest_comp = {"adults": 2, "children": 0, "infants": 0, "pets": 0}
                    nights = 2
                    eligible_active = [
                        h
                        for h in active_hotels
                        if hotel_passes_filter(
                            hotel_by_id[h], rcs_by_hotel[h], chosen_room_types, chosen_filter_opts, nights, room_count, guest_count
                        )
                    ]

                # Natural partial-pool matching size k in 1..len(eligible_active)
                n_ea = len(eligible_active)
                if n_ea == 1:
                    k = 1
                elif n_ea == 2:
                    k = weighted_choice(rng_req, [1, 2], [0.10, 0.90])
                elif n_ea == 3:
                    k = weighted_choice(rng_req, [1, 2, 3], [0.03, 0.12, 0.85])
                else:
                    k = weighted_choice(rng_req, [1, 2, 3, 4], [0.02, 0.06, 0.20, 0.72])

                chosen_hotels = weighted_sample_without_replacement(
                    rng_req, eligible_active, [float(rem[h]) ** 3.0 for h in eligible_active], k
                )
                for h in chosen_hotels:
                    rem[h] -= 1

                # Sample soft preferences (bedTypes, viewTypes, 0-2 serviceTypes per EC-14)
                if rng_req.random() < 0.32:
                    req_beds = ["anyBed"]
                else:
                    n_beds = 1 if rng_req.random() < 0.72 else 2
                    req_beds = sorted(rng_req.sample(["single", "doubleSingle", "double", "queen"], n_beds))

                if rng_req.random() < 0.38:
                    req_views = ["anyView"]
                else:
                    n_views = 1 if rng_req.random() < 0.78 else 2
                    req_views = sorted(rng_req.sample(catalogs["viewTypes_mock_only"]["concrete"], n_views))

                n_svcs = int(weighted_choice(rng_req, svc_count_keys, svc_count_weights))
                req_svcs = sorted(rng_req.sample(service_types_verified, n_svcs)) if n_svcs > 0 else []
                if guest_comp["pets"] > 0 and "petAllow" not in req_svcs:
                    if len(req_svcs) < 2:
                        req_svcs = sorted(req_svcs + ["petAllow"])
                    else:
                        req_svcs = sorted([req_svcs[0], "petAllow"])

                others = [rng_req.choice(other_pref_tags)] if rng_req.random() < 0.14 else []
                req_dt = sample_day_and_time(rng_req, year, month_num, dow_weights, peak_days, 6)

                cc_matched_reqs.append(
                    {
                        "month_str": month_str,
                        "month_idx": m_idx,
                        "country": cc,
                        "province": prov,
                        "is_holiday": is_holiday,
                        "created_dt": req_dt,
                        "lead_days": lead_days,
                        "nights": nights,
                        "room_count": room_count,
                        "guest_count": guest_count,
                        "guest_comp": guest_comp,
                        "room_types": chosen_room_types,
                        "bed_types": req_beds,
                        "view_types": req_views,
                        "service_types": req_svcs,
                        "filter_options": chosen_filter_opts,
                        "others": others,
                        "matched_hotels": sorted(chosen_hotels),
                        "is_no_match": False,
                    }
                )

            # Generate genuine zero-eligible cancelledNoMatchedHotel requests (~3.4% of total)
            n_no_match = max(6, round(len(cc_matched_reqs) * (0.034 / (1.0 - 0.034))))
            prov_list = provinces_by_country[cc]
            for nm_i in range(n_no_match):
                prov = prov_list[nm_i % len(prov_list)]
                pool_hotels = hotels_by_province[prov]
                # Choose a genuinely zero-eligible constraint combination
                mode = nm_i % 3
                if mode == 0:
                    # 1-night suite (every suite across all 20 hotels has minNights=2)
                    nm_nights = 1
                    nm_rts = ["suite"]
                    nm_rc = 1
                    nm_gc = 2
                    nm_comp = {"adults": 2, "children": 0, "infants": 0, "pets": 0}
                    nm_fo: dict[str, Any] = {}
                elif mode == 1:
                    # 1-room 4-guest standard only (all standard rooms have maxGuestPerRoom <= 2)
                    nm_nights = rng_req.randint(2, 4)
                    nm_rts = ["standard"]
                    nm_rc = 1
                    nm_gc = 4
                    nm_comp = {"adults": 2, "children": 2, "infants": 0, "pets": 0}
                    nm_fo = {}
                else:
                    # 5-room suite (max suite stockCount per hotel <= 3)
                    nm_nights = rng_req.randint(2, 5)
                    nm_rts = ["suite"]
                    nm_rc = 5
                    nm_gc = 8
                    nm_comp = {"adults": 8, "children": 0, "infants": 0, "pets": 0}
                    nm_fo = {}

                # Verify genuinely 0 eligible hotels in destination pool!
                elig_check = [
                    h
                    for h in pool_hotels
                    if hotel_passes_filter(
                        hotel_by_id[h], rcs_by_hotel[h], nm_rts, nm_fo, nm_nights, nm_rc, nm_gc
                    )
                ]
                assert len(elig_check) == 0, f"Expected 0 eligible for no-match, got {elig_check}"

                req_dt = sample_day_and_time(rng_req, year, month_num, dow_weights, peak_days, 6)
                n_svcs = int(weighted_choice(rng_req, svc_count_keys, svc_count_weights))
                req_svcs = sorted(rng_req.sample(service_types_verified, n_svcs)) if n_svcs > 0 else []
                cc_matched_reqs.append(
                    {
                        "month_str": month_str,
                        "month_idx": m_idx,
                        "country": cc,
                        "province": prov,
                        "is_holiday": is_holiday,
                        "created_dt": req_dt,
                        "lead_days": sample_bucket_int(rng_req, lead_buckets),
                        "nights": nm_nights,
                        "room_count": nm_rc,
                        "guest_count": nm_gc,
                        "guest_comp": nm_comp,
                        "room_types": nm_rts,
                        "bed_types": [rng_req.choice(bed_types_allowed)],
                        "view_types": [rng_req.choice(view_types_allowed)],
                        "service_types": req_svcs,
                        "filter_options": nm_fo,
                        "others": [],
                        "matched_hotels": [],
                        "is_no_match": True,
                    }
                )

            raw_requests.extend(cc_matched_reqs)

    # 3. Assign request outcomes: ~1% open near cutoff (in 2026-11), ~65% confirmed_winner, ~34% ended_no_winner
    total_reqs = len(raw_requests)
    target_open_count = round(total_reqs * float(be_rules["request_outcome_targets"]["still_open_near_cutoff_share"]))

    nov26_matched_indices = [
        i
        for i, r in enumerate(raw_requests)
        if r["month_str"] == "2026-11" and not r["is_no_match"]
    ]
    # Balance open requests evenly across VN and KR in 2026-11
    nov26_vn = [i for i in nov26_matched_indices if raw_requests[i]["country"] == "VN"]
    nov26_kr = [i for i in nov26_matched_indices if raw_requests[i]["country"] == "KR"]
    open_vn_n = min(len(nov26_vn) // 3, target_open_count // 2)
    open_kr_n = min(len(nov26_kr) // 3, target_open_count - open_vn_n)
    open_indices = set(rng_req.sample(nov26_vn, open_vn_n)) | set(rng_req.sample(nov26_kr, open_kr_n))

    # Re-timestamp open requests cleanly into last 18 hours before cutoff (2026-11-30)
    # 80% in final 55 min (23:05..23:54Z) so waiting offers have respondAt < cutoff & expiredAt > cutoff;
    # 20% in 06:00..22:55Z with pending offers and req.expiredAt > cutoff.
    for idx in sorted(open_indices):
        r = raw_requests[idx]
        if rng_req.random() < 0.80:
            sec_before_cutoff = rng_req.randint(360, 3300)  # 6m .. 55m before cutoff
            r["open_mode"] = "recent_waiting_and_pending"
        else:
            sec_before_cutoff = rng_req.randint(3900, 18 * 3600 - 300)  # 1h05m .. 17h55m before cutoff
            r["open_mode"] = "pending_only"
        r["created_dt"] = CUTOFF_DT - timedelta(seconds=sec_before_cutoff)
        r["outcome_type"] = "open"

    # Assign outcomes to all remaining matched requests
    outcome_targets = be_rules["request_outcome_targets"]
    no_match_actual_share = sum(1 for r in raw_requests if r["is_no_match"]) / total_reqs
    open_actual_share = len(open_indices) / total_reqs
    closed_matched_share = 1.0 - no_match_actual_share - open_actual_share

    w_confirmed = outcome_targets["confirmed_winner_share"] / closed_matched_share
    ended_no_win_total = outcome_targets["ended_no_winner_share"]
    sub_mix = outcome_targets["ended_no_winner_subtype_mix"]
    w_exp_offers = (ended_no_win_total * sub_mix["expired_with_offers"]) / closed_matched_share
    w_can_offers = (ended_no_win_total * sub_mix["cancelled_with_offers"]) / closed_matched_share
    w_zero_sub = (ended_no_win_total * sub_mix["expired_or_cancelled_zero_submitted_offers"]) / closed_matched_share
    outcome_labels = [
        "confirmed_winner",
        "expired_with_offers",
        "cancelled_with_offers",
        "zero_submitted_offers",
    ]
    outcome_weights = [w_confirmed, w_exp_offers, w_can_offers, w_zero_sub]

    for i, r in enumerate(raw_requests):
        if r["is_no_match"]:
            r["outcome_type"] = "cancelledNoMatchedHotel"
        elif i in open_indices:
            pass
        else:
            r["outcome_type"] = weighted_choice(rng_req, outcome_labels, outcome_weights)

    # Sort requests deterministically by (month_str, country, created_dt, province, room_count, guest_count)
    raw_requests.sort(
        key=lambda r: (
            r["month_str"],
            r["country"],
            r["created_dt"],
            r["province"],
            r["room_count"],
            r["guest_count"],
            tuple(r["matched_hotels"]),
        )
    )

    # 4. Materialize customer_requests, hotel_bids, bid_room_options, accommodation_bookings
    customer_requests: list[dict[str, Any]] = []
    hotel_bids: list[dict[str, Any]] = []
    bid_room_options: list[dict[str, Any]] = []
    accommodation_bookings: list[dict[str, Any]] = []

    req_seq_counter: dict[tuple[str, str], int] = defaultdict(int)
    bid_seq_counter: dict[tuple[str, str], int] = defaultdict(int)
    bkg_seq_counter: dict[tuple[str, str], int] = defaultdict(int)

    # Track rich metadata for Class A post-processing & self-audit
    req_by_id: dict[str, dict[str, Any]] = {}
    bid_by_id: dict[str, dict[str, Any]] = {}
    bids_by_req: dict[str, list[dict[str, Any]]] = defaultdict(list)
    opts_by_bid: dict[str, list[dict[str, Any]]] = defaultdict(list)
    bkg_by_req: dict[str, dict[str, Any]] = {}
    req_meta_by_id: dict[str, dict[str, Any]] = {}
    bid_alloc_by_id: dict[str, list[tuple[dict[str, Any], int]]] = {}

    bkg_status_mix = outcome_targets["booking_status_mix_on_confirmed_awards"]
    bkg_status_keys = ["CONFIRMED", "CANCELLED", "REFUNDED"]
    bkg_status_weights = [bkg_status_mix[k] for k in bkg_status_keys]

    cancel_by_hotel_share = float(bid_rules["cancelled_by_hotel_share_of_non_winning_bids"])

    for r in raw_requests:
        m_str = r["month_str"]
        ym = m_str.replace("-", "")
        cc = r["country"]
        cc_low = cc.lower()
        prov = r["province"]
        loc_cc = locations_cfg[cc]
        dest_cfg = loc_cc["destinations"][prov]

        req_seq_counter[(ym, cc)] += 1
        r_seq = req_seq_counter[(ym, cc)]
        req_id = f"req_{ym}_{cc_low}_{r_seq:05d}"
        req_code = f"CRQ-{ym}{cc}{r_seq:05d}"

        created_dt: datetime = r["created_dt"]
        check_in = created_dt.date() + timedelta(days=r["lead_days"])
        check_out = check_in + timedelta(days=r["nights"])

        outcome = r["outcome_type"]
        if outcome == "confirmed_winner":
            req_status = "completed"
            req_exp_dt = created_dt + timedelta(hours=3)
        elif outcome == "expired_with_offers":
            req_status = "expired"
            req_exp_dt = created_dt + timedelta(hours=2)
        elif outcome == "cancelled_with_offers":
            req_status = "cancelled"
            req_exp_dt = created_dt + timedelta(hours=2)
        elif outcome == "zero_submitted_offers":
            req_status = "expired" if rng_bid.random() < 0.62 else "cancelled"
            req_exp_dt = created_dt + timedelta(hours=2)
        elif outcome == "cancelledNoMatchedHotel":
            req_status = "cancelledNoMatchedHotel"
            req_exp_dt = created_dt + timedelta(hours=2)
        elif outcome == "open":
            req_status = "open"
            # Strictly > CUTOFF for realistic open request near cutoff
            req_exp_dt = CUTOFF_DT + timedelta(minutes=rng_bid.randint(45, 240))
        else:
            raise ValueError(outcome)

        req_rec = {
            "id": req_id,
            "code": req_code,
            "createdAt": fmt_utc(created_dt),
            "requestStatus": req_status,
            "checkInDate": check_in.isoformat(),
            "checkOutDate": check_out.isoformat(),
            "roomCount": r["room_count"],
            "guestCount": r["guest_count"],
            "guestComposition": r["guest_comp"],
            "roomTypes": r["room_types"],
            "bedTypes": r["bed_types"],
            "viewTypes": r["view_types"],
            "serviceTypes": r["service_types"],
            "filterOptions": r["filter_options"],
            "others": r["others"],
            "segmentType": None,
            "accommodationType": dict(acfg_ref),
            "locationCodes": {
                "stayingCountry": cc,
                "stayingProvince": prov,
                "stayingCity": dest_cfg["cityCode"],
                "stayingDistrict": "",
                "stayingWard": "",
            },
            "locationSnapshot": {
                "countryCode": cc,
                "provinceCode": prov,
                "cityCode": dest_cfg["cityCode"],
                "destinationName": dest_cfg["label"],
                "timezone": loc_cc["timezone"],
            },
            "currency": loc_cc["currency"],
            "expiredAt": fmt_utc(req_exp_dt),
            "isNoMatchedHotel": bool(r["is_no_match"]),
        }
        customer_requests.append(req_rec)
        req_by_id[req_id] = req_rec
        req_meta_by_id[req_id] = {
            "is_holiday": r["is_holiday"],
            "nights": r["nights"],
            "outcome_type": outcome,
            "created_dt": created_dt,
            "check_in": check_in,
            "check_out": check_out,
        }

        if r["is_no_match"]:
            continue

        # Decide which matched hotels submit an offer
        matched_hids: list[str] = r["matched_hotels"]
        sub_flags: dict[str, bool] = {}

        if outcome == "zero_submitted_offers":
            for hid in matched_hids:
                sub_flags[hid] = False
        elif outcome == "open":
            if r.get("open_mode") == "pending_only":
                for hid in matched_hids:
                    sub_flags[hid] = False
            else:
                for hid in matched_hids:
                    sub_flags[hid] = rng_bid.random() < 0.72
        else:
            # confirmed_winner / expired_with_offers / cancelled_with_offers -> >= 1 submitted offer
            for hid in matched_hids:
                p_sub = hotel_profiles[hid]["base_submit_prob"]
                sub_flags[hid] = rng_bid.random() < p_sub
            if not any(sub_flags.values()):
                # Promote highest base_submit_prob hotel in matched set
                best_h = max(matched_hids, key=lambda h: (hotel_profiles[h]["base_submit_prob"], h))
                sub_flags[best_h] = True

        # Generate bid draft objects for each matched hotel
        req_bid_drafts: list[dict[str, Any]] = []
        for hid in matched_hids:
            bid_seq_counter[(ym, cc)] += 1
            b_seq = bid_seq_counter[(ym, cc)]
            bid_id = f"bid_{ym}_{cc_low}_{b_seq:05d}"
            h_be = hotel_by_id[hid]
            h_prof = hotel_profiles[hid]
            currency = h_be["currency"]

            bid_created_dt = created_dt + timedelta(seconds=rng_bid.randint(1, 4))
            if bid_created_dt >= CUTOFF_DT:
                bid_created_dt = CUTOFF_DT - timedelta(seconds=30)

            cand_rcs = hotel_passes_filter(
                h_be,
                rcs_by_hotel[hid],
                r["room_types"],
                r["filter_options"],
                r["nights"],
                r["room_count"],
                r["guest_count"],
            )
            assert cand_rcs, f"Ineligible hotel {hid} for {req_id}"

            if not sub_flags[hid]:
                bid_rec = {
                    "id": bid_id,
                    "customerRequest": req_id,
                    "hotelBranch": hid,
                    "bidStatus": "pending",  # finalized below
                    "createdAt": fmt_utc(bid_created_dt),
                    "respondAt": None,
                    "responseTime": None,
                    "expiredAt": None,
                    "cancelledAt": None,
                    "isAutoBid": False,
                    "isDeleted": False,
                    "totalPrice": None,
                    "currency": None,
                    "totalRooms": None,
                    "matchScore": None,
                    "unmatchedItems": None,
                    "bidRoomOptions": [],
                    "pricingDetails": None,
                    "pricingCompareOTAs": None,
                }
                req_bid_drafts.append(
                    {
                        "bid": bid_rec,
                        "submitted": False,
                        "bid_created_dt": bid_created_dt,
                        "respond_dt": None,
                        "expired_dt": None,
                        "options": [],
                        "alloc": [],
                    }
                )
                continue

            # Determine Auto-Bid vs Manual Bid strictly respecting all 4 Auto-Bid guardrails
            auto_eligible_rcs = [rc for rc in cand_rcs if rc["isAutoBidEnabled"]]
            can_auto = (
                h_be["enableAutoBid"]
                and r["guest_count"] <= max_guests_auto
                and r["room_count"] <= max_rooms_auto
                and len(
                    eligible_room_configs_for_hotel(
                        auto_eligible_rcs,
                        r["room_types"],
                        r["nights"],
                        r["room_count"],
                        r["guest_count"],
                    )
                )
                > 0
            )
            # Auto-Bid branches use Auto-Bid ~80% of eligible opportunities and Manual ~20%
            is_auto = can_auto and (rng_bid.random() < 0.80)
            pool_for_alloc = auto_eligible_rcs if is_auto else cand_rcs

            prefer_multi = (r["room_count"] >= 2) and (rng_bid.random() < multi_line_prob)
            alloc = allocate_rooms(
                rng_bid,
                pool_for_alloc,
                r["room_count"],
                r["guest_count"],
                r["bed_types"],
                r["view_types"],
                prefer_multi,
            )

            # Double-check all 4 Auto-Bid invariants on chosen allocation
            if is_auto:
                assert h_be["enableAutoBid"]
                assert all(rc["isAutoBidEnabled"] for rc, _ in alloc)
                assert r["guest_count"] <= max_guests_auto
                assert r["room_count"] <= max_rooms_auto

            # Response time & respondAt
            if is_auto:
                if rng_bid.random() < subsecond_zero_share:
                    rt_sec = 0
                else:
                    rt_sec = rng_bid.randint(auto_rt_min, auto_rt_max)
            else:
                rt_sec = sample_bucket_int(rng_bid, manual_rt_buckets)

            respond_dt = bid_created_dt + timedelta(seconds=rt_sec)
            if respond_dt >= CUTOFF_DT:
                # Clamp strictly < CUTOFF (only happens on open requests very near cutoff)
                max_rt = max(0, int((CUTOFF_DT - timedelta(seconds=15) - bid_created_dt).total_seconds()))
                rt_sec = min(rt_sec, max_rt)
                respond_dt = bid_created_dt + timedelta(seconds=rt_sec)
            bid_exp_dt = respond_dt + timedelta(seconds=bid_ttl_sec)

            # Match score & unmatchedItems
            match_score, unmatched = compute_match_score_and_unmatched(
                rng_bid, h_be, alloc, r["bed_types"], r["view_types"], r["service_types"]
            )

            # Offer-time pricing (independent of current catalog pricePerNight)
            hol_mult = h_prof["holiday_price_multiplier"] if r["is_holiday"] else 1.0
            base_aggr = h_prof["price_aggressiveness"]
            # Slightly wider spread so multi-offer price differences are rich & natural
            req_offer_var = rng_bid.uniform(0.84, 1.21)

            options_list: list[dict[str, Any]] = []
            base_price_sum = 0
            for opt_idx, (rc, qty) in enumerate(alloc, start=1):
                line_jitter = rng_bid.uniform(0.97, 1.03)
                raw_unit = rc["pricePerNight"] * base_aggr * hol_mult * req_offer_var * line_jitter
                unit_price = round_local_price(raw_unit, currency)
                # Ensure offer-time unitPrice differs from current catalog pricePerNight (~96%+)
                if unit_price == rc["pricePerNight"]:
                    step = 10000 if currency == "VND" else 1000
                    unit_price = max(step, unit_price + (step if rng_bid.random() < 0.5 else -step))

                line_total = unit_price * qty * r["nights"]
                base_price_sum += line_total
                nb = (
                    build_nightly_breakdown(check_in, r["nights"], unit_price, qty)
                    if rng_bid.random() < nightly_bd_prob
                    else None
                )
                opt_id = f"bro_{ym}_{cc_low}_{b_seq:05d}_{opt_idx}"
                options_list.append(
                    {
                        "id": opt_id,
                        "hotelBid": bid_id,
                        "roomOptions": [rc["id"]],
                        "quantity": qty,
                        "nights": r["nights"],
                        "unitPrice": unit_price,
                        "totalPrice": line_total,
                        "nightlyBreakdown": nb,
                        "optionVersion": 1,
                        "isSuperseded": False,
                        "supersededAt": None,
                    }
                )

            pricing_details = build_pricing_details(
                base_price_sum, currency, fee_pct, vat_pct, "TAX_AND_FEE_INCLUDED"
            )
            pricing_otas = build_comparable_bid_ota(
                rng_bid, alloc, ota_profile_by_rc, r["nights"], currency
            )

            bid_rec = {
                "id": bid_id,
                "customerRequest": req_id,
                "hotelBranch": hid,
                "bidStatus": "waiting",  # finalized below
                "createdAt": fmt_utc(bid_created_dt),
                "respondAt": fmt_utc(respond_dt),
                "responseTime": rt_sec,
                "expiredAt": fmt_utc(bid_exp_dt),
                "cancelledAt": None,
                "isAutoBid": is_auto,
                "isDeleted": False,
                "totalPrice": pricing_details["totalPrice"],
                "currency": currency,
                "totalRooms": r["room_count"],
                "matchScore": match_score,
                "unmatchedItems": unmatched,
                "bidRoomOptions": [o["id"] for o in options_list],
                "pricingDetails": pricing_details,
                "pricingCompareOTAs": pricing_otas,
            }
            req_bid_drafts.append(
                {
                    "bid": bid_rec,
                    "submitted": True,
                    "bid_created_dt": bid_created_dt,
                    "respond_dt": respond_dt,
                    "expired_dt": bid_exp_dt,
                    "options": options_list,
                    "alloc": alloc,
                }
            )

        # Finalize bidStatus, cancelledAt, and bookings according to request outcome
        submitted_drafts = [d for d in req_bid_drafts if d["submitted"]]
        unsubmitted_drafts = [d for d in req_bid_drafts if not d["submitted"]]

        if outcome == "open":
            for d in submitted_drafts:
                d["bid"]["bidStatus"] = "waiting"
            for d in unsubmitted_drafts:
                d["bid"]["bidStatus"] = "pending"

        elif outcome == "zero_submitted_offers":
            for d in unsubmitted_drafts:
                if rng_bid.random() < 0.06:
                    d["bid"]["bidStatus"] = "cancelledByHotel"
                    c_dt = d["bid_created_dt"] + timedelta(seconds=rng_bid.randint(60, 2400))
                    d["bid"]["cancelledAt"] = fmt_utc(c_dt)
                else:
                    d["bid"]["bidStatus"] = "expired" if req_status == "expired" else "rejected"

        elif outcome in ("expired_with_offers", "cancelled_with_offers"):
            for d in submitted_drafts:
                if rng_bid.random() < cancel_by_hotel_share:
                    d["bid"]["bidStatus"] = "cancelledByHotel"
                    c_dt = d["respond_dt"] + timedelta(seconds=rng_bid.randint(30, 1800))
                    d["bid"]["cancelledAt"] = fmt_utc(c_dt)
                elif outcome == "expired_with_offers":
                    d["bid"]["bidStatus"] = "expired" if rng_bid.random() < 0.78 else "rejected"
                else:
                    d["bid"]["bidStatus"] = "rejected" if rng_bid.random() < 0.75 else "expired"
            for d in unsubmitted_drafts:
                d["bid"]["bidStatus"] = "rejected" if outcome == "cancelled_with_offers" else (
                    "rejected" if rng_bid.random() < 0.50 else "expired"
                )

        elif outcome == "confirmed_winner":
            # Softmax utility selection over submitted offers
            if len(submitted_drafts) == 1:
                winner_draft = submitted_drafts[0]
            else:
                prices = [d["bid"]["totalPrice"] for d in submitted_drafts]
                med_price = statistics.median(prices)
                utilities = []
                for d in submitted_drafts:
                    b = d["bid"]
                    hid = b["hotelBranch"]
                    h_be = hotel_by_id[hid]
                    h_prof = hotel_profiles[hid]
                    cohort = h_prof["cohort_pattern"]
                    rel_price = (b["totalPrice"] - med_price) / max(1.0, med_price)
                    m_norm = (b["matchScore"] - 80.0) / 20.0
                    rt = b["responseTime"]
                    fast_bonus = 0.25 if rt <= 60 else (-0.12 if rt >= 721 else 0.05)

                    if cohort == "positive_price_match":
                        u = -2.1 * rel_price + 0.85 * m_norm + fast_bonus + 0.15 * (h_be["starRating"] - 3)
                        noise = rng_bid.gauss(0.0, 0.65)
                    elif cohort == "negative_counter_example":
                        # Deliberately counter-example prone: cheaper offers still lose often,
                        # while higher-priced / upgraded offers win more frequently (non_cheapest_WR > cheapest_WR).
                        min_req_p = min(prices)
                        max_req_p = max(prices)
                        cheap_pen = -0.55 if (b["totalPrice"] == min_req_p and min_req_p < max_req_p) else 0.15
                        u = 2.8 * rel_price - 0.65 * m_norm + cheap_pen + 0.25 * (h_be["starRating"] - 3)
                        noise = rng_bid.gauss(0.0, 0.75)
                    elif cohort == "mixed_pattern":
                        u = -0.80 * rel_price + 0.45 * m_norm + 0.10 * fast_bonus + 0.22 * (h_be["starRating"] - 3)
                        noise = rng_bid.gauss(0.0, 0.85)
                    elif cohort == "unclear_small_effect":
                        u = -0.15 * rel_price + 0.10 * m_norm
                        noise = rng_bid.gauss(0.0, 0.90)
                    else:  # insufficient_evidence_high_unknown
                        u = -1.2 * rel_price + 0.50 * m_norm
                        noise = rng_bid.gauss(0.0, 0.75)

                    # Holiday win-rate cohort differentiation (strong clear swing across all 20 hotels)
                    if r["is_holiday"]:
                        if h_prof["holiday_win_behavior"] == "holiday_win_up":
                            u += 1.05 + 2.0 * h_prof["holiday_win_bonus"]
                        else:
                            u += -1.05 + 2.0 * h_prof["holiday_win_bonus"]

                    utilities.append(u + noise)

                max_u = max(utilities)
                probs = [math.exp(u - max_u) for u in utilities]
                winner_draft = weighted_choice(rng_bid, submitted_drafts, probs)

            winner_draft["bid"]["bidStatus"] = "accepted"
            w_resp_dt: datetime = winner_draft["respond_dt"]
            w_exp_dt: datetime = winner_draft["expired_dt"]

            # [G2-B01] Causal lifecycle invariant: EVERY submitted peer on an awarded request
            # MUST have peer.respondAt <= booking.createdAt < min(winner.expiredAt, cutoff),
            # leaving a realistic >= 180s pre-award browsing window whenever possible.
            max_peer_resp_dt = max(d["respond_dt"] for d in submitted_drafts)
            high_book_dt = min(w_exp_dt - timedelta(seconds=30), CUTOFF_DT - timedelta(seconds=60))
            min_book_dt = max_peer_resp_dt + timedelta(seconds=180)
            if min_book_dt >= high_book_dt:
                min_book_dt = max(max_peer_resp_dt, w_resp_dt)

            # Check if an earlier losing submitted offer can naturally expire BEFORE booking award
            earlier_losers = [
                d
                for d in submitted_drafts
                if d is not winner_draft and (w_resp_dt - d["respond_dt"]).total_seconds() >= 90
            ]
            if earlier_losers and rng_bid.random() < 0.48:
                earliest_exp = min(d["expired_dt"] for d in earlier_losers)
                low_dt = max(min_book_dt, earliest_exp + timedelta(seconds=15))
                if low_dt < high_book_dt:
                    span = int((high_book_dt - low_dt).total_seconds())
                    book_dt = low_dt + timedelta(seconds=rng_bid.randint(0, span))
                else:
                    span = max(0, int((high_book_dt - min_book_dt).total_seconds()))
                    book_dt = min_book_dt + timedelta(seconds=rng_bid.randint(0, min(span, 1800)))
            else:
                span = max(0, int((high_book_dt - min_book_dt).total_seconds()))
                book_dt = min_book_dt + timedelta(seconds=rng_bid.randint(0, min(span, 1800)))

            assert max_peer_resp_dt <= book_dt < w_exp_dt and book_dt < CUTOFF_DT, (
                f"Causal award bound broken on {req_id}: max_peer={max_peer_resp_dt}, book={book_dt}, w_exp={w_exp_dt}"
            )

            # Set losing submitted & unsubmitted bid statuses
            for d in submitted_drafts:
                if d is winner_draft:
                    continue
                if d["expired_dt"] < book_dt:
                    d["bid"]["bidStatus"] = "expired"
                elif rng_bid.random() < cancel_by_hotel_share and (book_dt - d["respond_dt"]).total_seconds() >= 30:
                    d["bid"]["bidStatus"] = "cancelledByHotel"
                    max_c = int((min(book_dt, d["expired_dt"]) - timedelta(seconds=5) - d["respond_dt"]).total_seconds())
                    c_off = rng_bid.randint(10, max(10, max_c))
                    d["bid"]["cancelledAt"] = fmt_utc(d["respond_dt"] + timedelta(seconds=c_off))
                else:
                    d["bid"]["bidStatus"] = "rejected"

            for d in unsubmitted_drafts:
                # Unsubmitted opportunities on awarded requests become raw 'rejected' (never traveler rejection!)
                d["bid"]["bidStatus"] = "rejected"

            # Emit accommodation_booking for winner
            bkg_seq_counter[(ym, cc)] += 1
            k_seq = bkg_seq_counter[(ym, cc)]
            bkg_id = f"bkg_{ym}_{cc_low}_{k_seq:05d}"
            bkg_status = weighted_choice(rng_bid, bkg_status_keys, bkg_status_weights)

            cancelled_at_fs = None
            refunded_at_fs = None
            max_post_sec = max(60, int((CUTOFF_DT - timedelta(seconds=60) - book_dt).total_seconds()))
            if bkg_status == "CANCELLED":
                off = rng_bid.randint(30, min(72 * 3600, max_post_sec))
                cancelled_at_fs = fmt_utc(book_dt + timedelta(seconds=off))
            elif bkg_status == "REFUNDED":
                off1 = rng_bid.randint(30, min(48 * 3600, max(30, max_post_sec // 2)))
                c_dt = book_dt + timedelta(seconds=off1)
                cancelled_at_fs = fmt_utc(c_dt)
                rem_sec = max(30, int((CUTOFF_DT - timedelta(seconds=30) - c_dt).total_seconds()))
                off2 = rng_bid.randint(30, min(48 * 3600, rem_sec))
                refunded_at_fs = fmt_utc(c_dt + timedelta(seconds=off2))

            w_bid = winner_draft["bid"]
            bkg_rec = {
                "id": bkg_id,
                "hotelBidId": w_bid["id"],
                "customerRequestId": req_id,
                "productType": "accommodation",
                "bookingStatus": bkg_status,
                "createdAt": fmt_utc(book_dt),
                "checkInDate": check_in.isoformat(),
                "checkOutDate": check_out.isoformat(),
                "nights": r["nights"],
                "totalPrice": w_bid["totalPrice"],
                "currency": w_bid["currency"],
                "fulfillmentSnapshot": {
                    "hotelBranchId": w_bid["hotelBranch"],
                    "roomCount": r["room_count"],
                    "guestCount": r["guest_count"],
                    "isAutoBid": w_bid["isAutoBid"],
                    "confirmedAt": fmt_utc(book_dt),
                    "cancelledAt": cancelled_at_fs,
                    "refundedAt": refunded_at_fs,
                },
            }
            accommodation_bookings.append(bkg_rec)
            bkg_by_req[req_id] = bkg_rec

        # Store bids and options
        for d in req_bid_drafts:
            b = d["bid"]
            hotel_bids.append(b)
            bid_by_id[b["id"]] = b
            bids_by_req[req_id].append(b)
            bid_alloc_by_id[b["id"]] = d["alloc"]
            for opt in d["options"]:
                bid_room_options.append(opt)
                opts_by_bid[b["id"]].append(opt)

    # =========================================================================
    # 5. Apply Exact Class A Special Cases (IN MAIN DATASET, REGISTERED)
    # =========================================================================
    used_class_a_bids: set[str] = set()
    used_class_a_reqs: set[str] = set()
    class_a_registry: dict[str, Any] = {
        "historical_room_option": [],
        "non_comparable_price_or_currency": {
            "bid_currency_mismatch_usd_in_local_request_non_winning": [],
            "bid_tax_basis_mismatch_tax_excluded_non_winning": [],
            "bid_room_night_scope_mismatch_non_winning": [],
            "ota_compare_non_comparable_basis": [],
        },
        "missing_or_conflicting_award_evidence": {
            "completed_request_accepted_bid_missing_booking_row": [],
            "booking_missing_fulfillment_snapshot": [],
            "conflicting_cancelled_request_with_booking": [],
            "conflicting_expired_request_with_accepted_bid_no_booking": [],
        },
        "ambiguous_submission_trap": {
            "unsubmitted_bid_with_response_time_zero": [],
            "unsubmitted_rejected_bid_with_stale_total_price": [],
        },
    }

    # --- 5A. historical_room_option (24 manual resubmitted bids: 16 multi-option + 8 single-option) ---
    manual_resubmit_cands_multi = [
        b
        for b in hotel_bids
        if not b["isAutoBid"]
        and b["respondAt"] is not None
        and len(b["bidRoomOptions"]) >= 2
        and b["bidStatus"] in ("accepted", "rejected", "expired")
        and req_by_id[b["customerRequest"]]["requestStatus"] in ("completed", "expired", "cancelled")
        and parse_utc(b["createdAt"]) < CUTOFF_DT - timedelta(hours=3)
    ]
    manual_resubmit_cands_single = [
        b
        for b in hotel_bids
        if not b["isAutoBid"]
        and b["respondAt"] is not None
        and len(b["bidRoomOptions"]) == 1
        and b["bidStatus"] in ("accepted", "rejected", "expired")
        and req_by_id[b["customerRequest"]]["requestStatus"] in ("completed", "expired", "cancelled")
        and parse_utc(b["createdAt"]) < CUTOFF_DT - timedelta(hours=3)
    ]

    # Pick 16 multi-option (8 VN + 8 KR) + 8 single-option (4 VN + 4 KR) on distinct requests
    def pick_balanced_by_cc(cands: list[dict[str, Any]], n_vn: int, n_kr: int) -> list[dict[str, Any]]:
        vn_c = [b for b in cands if b["currency"] == "VND" and b["customerRequest"] not in used_class_a_reqs]
        kr_c = [b for b in cands if b["currency"] == "KRW" and b["customerRequest"] not in used_class_a_reqs]
        rng_class_a.shuffle(vn_c)
        rng_class_a.shuffle(kr_c)
        picked: list[dict[str, Any]] = []
        for pool, target_n in ((vn_c, n_vn), (kr_c, n_kr)):
            cnt = 0
            for b in pool:
                if b["customerRequest"] in used_class_a_reqs or b["id"] in used_class_a_bids:
                    continue
                picked.append(b)
                used_class_a_bids.add(b["id"])
                used_class_a_reqs.add(b["customerRequest"])
                cnt += 1
                if cnt >= target_n:
                    break
            assert cnt == target_n, f"Shortfall picking Class A bids: got {cnt} < {target_n}"
        return picked

    resubmit_bids = pick_balanced_by_cc(manual_resubmit_cands_multi, 8, 8) + pick_balanced_by_cc(
        manual_resubmit_cands_single, 4, 4
    )

    for b in resubmit_bids:
        bid_id = b["id"]
        req_id = b["customerRequest"]
        req = req_by_id[req_id]
        r_meta = req_meta_by_id[req_id]
        b_created = parse_utc(b["createdAt"])
        rt_v1 = rng_class_a.randint(45, 240)
        t_v1 = b_created + timedelta(seconds=rt_v1)
        delta_v2 = rng_class_a.randint(360, 900)
        t_v2 = t_v1 + timedelta(seconds=delta_v2)
        exp_v2 = t_v2 + timedelta(seconds=bid_ttl_sec)

        old_opts = opts_by_bid[bid_id]
        # Rename old options to _v1_<k> and mark superseded
        v1_ids: list[str] = []
        v2_ids: list[str] = []
        v2_opts: list[dict[str, Any]] = []
        base_v2_sum = 0
        currency = b["currency"]
        step = 10000 if currency == "VND" else 1000

        for k_idx, old_opt in enumerate(old_opts, start=1):
            base_prefix = old_opt["id"].rsplit("_", 1)[0]
            old_opt["id"] = f"{base_prefix}_v1_{k_idx}"
            old_opt["optionVersion"] = 1
            old_opt["isSuperseded"] = True
            old_opt["supersededAt"] = fmt_utc(t_v2)
            v1_ids.append(old_opt["id"])

            # Create active v2 replacement option (e.g. 5-9% revised rate)
            v2_unit = round_local_price(old_opt["unitPrice"] * rng_class_a.uniform(0.91, 0.96), currency)
            if v2_unit == old_opt["unitPrice"]:
                v2_unit = max(step, v2_unit - step)
            v2_total = v2_unit * old_opt["quantity"] * old_opt["nights"]
            base_v2_sum += v2_total
            v2_nb = (
                build_nightly_breakdown(r_meta["check_in"], old_opt["nights"], v2_unit, old_opt["quantity"])
                if old_opt["nightlyBreakdown"] is not None
                else None
            )
            v2_id = f"{base_prefix}_v2_{k_idx}"
            v2_opt = {
                "id": v2_id,
                "hotelBid": bid_id,
                "roomOptions": list(old_opt["roomOptions"]),
                "quantity": old_opt["quantity"],
                "nights": old_opt["nights"],
                "unitPrice": v2_unit,
                "totalPrice": v2_total,
                "nightlyBreakdown": v2_nb,
                "optionVersion": 2,
                "isSuperseded": False,
                "supersededAt": None,
            }
            v2_ids.append(v2_id)
            v2_opts.append(v2_opt)
            bid_room_options.append(v2_opt)

        opts_by_bid[bid_id].extend(v2_opts)

        # Update parent hotel_bids row IN PLACE (never create a 2nd bid!)
        new_pd = build_pricing_details(base_v2_sum, currency, fee_pct, vat_pct, "TAX_AND_FEE_INCLUDED")
        b["respondAt"] = fmt_utc(t_v2)
        b["responseTime"] = int((t_v2 - b_created).total_seconds())
        b["expiredAt"] = fmt_utc(exp_v2)
        b["bidRoomOptions"] = v2_ids
        b["pricingDetails"] = new_pd
        b["totalPrice"] = new_pd["totalPrice"]

        # Keep req.expiredAt >= exp_v2
        if parse_utc(req["expiredAt"]) <= exp_v2:
            req["expiredAt"] = fmt_utc(exp_v2 + timedelta(minutes=30))

        # [G2-B01] Reconcile booking.createdAt >= max(all submitted peers' respondAt) on awarded requests
        if req_id in bkg_by_req:
            bkg = bkg_by_req[req_id]
            win_b = next(x for x in bids_by_req[req_id] if x["bidStatus"] == "accepted")
            win_exp_dt = parse_utc(win_b["expiredAt"])
            max_all_resp_dt = max(
                parse_utc(x["respondAt"]) for x in bids_by_req[req_id] if x["respondAt"] is not None
            )
            cur_book_dt = parse_utc(bkg["createdAt"])
            need_move = (b["bidStatus"] == "accepted") or (cur_book_dt < max_all_resp_dt + timedelta(seconds=180))
            if need_move:
                low_b = max_all_resp_dt + timedelta(seconds=180)
                high_b = min(win_exp_dt - timedelta(seconds=30), CUTOFF_DT - timedelta(seconds=60))
                if low_b >= high_b:
                    low_b = max_all_resp_dt
                span_b = max(0, int((high_b - low_b).total_seconds()))
                new_book_dt = low_b + timedelta(seconds=rng_class_a.randint(0, min(span_b, 900)))
                assert max_all_resp_dt <= new_book_dt < win_exp_dt and new_book_dt < CUTOFF_DT
                bkg["createdAt"] = fmt_utc(new_book_dt)
                # Ensure non-winning submitted bid statuses stay causally consistent with new_book_dt
                for peer in bids_by_req[req_id]:
                    if peer is win_b or peer["respondAt"] is None:
                        continue
                    p_exp = parse_utc(peer["expiredAt"])
                    if p_exp < new_book_dt and peer["bidStatus"] == "rejected":
                        peer["bidStatus"] = "expired"
                    elif p_exp >= new_book_dt and peer["bidStatus"] == "expired":
                        peer["bidStatus"] = "rejected"
                if bkg["fulfillmentSnapshot"] is not None:
                    bkg["fulfillmentSnapshot"]["confirmedAt"] = fmt_utc(new_book_dt)
                    if bkg["fulfillmentSnapshot"]["cancelledAt"] is not None:
                        c_dt = min(CUTOFF_DT - timedelta(seconds=60), new_book_dt + timedelta(hours=12))
                        bkg["fulfillmentSnapshot"]["cancelledAt"] = fmt_utc(c_dt)
                        if bkg["fulfillmentSnapshot"]["refundedAt"] is not None:
                            r_dt = min(CUTOFF_DT - timedelta(seconds=30), c_dt + timedelta(hours=12))
                            bkg["fulfillmentSnapshot"]["refundedAt"] = fmt_utc(r_dt)
            if b["bidStatus"] == "accepted":
                bkg["totalPrice"] = new_pd["totalPrice"]

        class_a_registry["historical_room_option"].append(
            {
                "request_id": req_id,
                "bid_id": bid_id,
                "hotel_branch_id": b["hotelBranch"],
                "bid_created_at": b["createdAt"],
                "initial_respond_at_v1": fmt_utc(t_v1),
                "superseded_at_v2": fmt_utc(t_v2),
                "expired_at_v2": fmt_utc(exp_v2),
                "v1_option_ids": v1_ids,
                "v2_option_ids": v2_ids,
                "is_multi_option": len(v2_ids) >= 2,
                "bid_status": b["bidStatus"],
            }
        )

    # --- 5B. non_comparable_price_or_currency (60 non-winning bids: 12 USD + 12 TAX_EXCL + 12 SCOPE + 24 OTA) ---
    non_winning_submitted = [
        b
        for b in hotel_bids
        if b["respondAt"] is not None
        and b["bidStatus"] in ("rejected", "expired")
        and b["customerRequest"] not in used_class_a_reqs
        and len([x for x in bids_by_req[b["customerRequest"]] if x["respondAt"] is not None]) >= 2
    ]

    # (1) 12 USD currency mismatch (6 VN + 6 KR, non-winning)
    usd_bids = pick_balanced_by_cc(non_winning_submitted, 6, 6)
    for b in usd_bids:
        orig_ccy = b["currency"]
        fx = 25000.0 if orig_ccy == "VND" else 1350.0
        base_usd_sum = 0
        r_meta = req_meta_by_id[b["customerRequest"]]
        for opt in opts_by_bid[b["id"]]:
            u_usd = max(25, int(round(opt["unitPrice"] / fx)))
            opt["unitPrice"] = u_usd
            opt["totalPrice"] = u_usd * opt["quantity"] * opt["nights"]
            if opt["nightlyBreakdown"] is not None:
                opt["nightlyBreakdown"] = build_nightly_breakdown(
                    r_meta["check_in"], opt["nights"], u_usd, opt["quantity"]
                )
            base_usd_sum += opt["totalPrice"]
        pd_usd = build_pricing_details(base_usd_sum, "USD", fee_pct, vat_pct, "TAX_AND_FEE_INCLUDED")
        b["currency"] = "USD"
        b["pricingDetails"] = pd_usd
        b["totalPrice"] = pd_usd["totalPrice"]
        b["pricingCompareOTAs"] = None
        class_a_registry["non_comparable_price_or_currency"][
            "bid_currency_mismatch_usd_in_local_request_non_winning"
        ].append(
            {
                "request_id": b["customerRequest"],
                "bid_id": b["id"],
                "hotel_branch_id": b["hotelBranch"],
                "request_currency": req_by_id[b["customerRequest"]]["currency"],
                "bid_currency": "USD",
                "subtype": "bid_currency_mismatch_usd_in_local_request_non_winning",
            }
        )

    # (2) 12 TAX_EXCLUDED (6 VN + 6 KR, non-winning, vat=0)
    tax_excl_cands = [b for b in non_winning_submitted if b["customerRequest"] not in used_class_a_reqs]
    tax_excl_bids = pick_balanced_by_cc(tax_excl_cands, 6, 6)
    for b in tax_excl_bids:
        base_p = b["pricingDetails"]["basePrice"]
        pd_tax_excl = build_pricing_details(base_p, b["currency"], fee_pct, 0, "TAX_EXCLUDED")
        b["pricingDetails"] = pd_tax_excl
        b["totalPrice"] = pd_tax_excl["totalPrice"]
        class_a_registry["non_comparable_price_or_currency"][
            "bid_tax_basis_mismatch_tax_excluded_non_winning"
        ].append(
            {
                "request_id": b["customerRequest"],
                "bid_id": b["id"],
                "hotel_branch_id": b["hotelBranch"],
                "priceBasis": "TAX_EXCLUDED",
                "subtype": "bid_tax_basis_mismatch_tax_excluded_non_winning",
            }
        )

    # (3) 12 ROOM_NIGHT_SCOPE_MISMATCH (6 partial-nights + 6 partial-rooms, 6 VN + 6 KR, non-winning)
    scope_nights_cands = [
        b
        for b in non_winning_submitted
        if b["customerRequest"] not in used_class_a_reqs
        and req_meta_by_id[b["customerRequest"]]["nights"] >= 3
        and len(opts_by_bid[b["id"]]) == 1
    ]
    scope_nights_bids = pick_balanced_by_cc(scope_nights_cands, 3, 3)
    for b in scope_nights_bids:
        req = req_by_id[b["customerRequest"]]
        r_meta = req_meta_by_id[b["customerRequest"]]
        opt = opts_by_bid[b["id"]][0]
        quoted_nights = r_meta["nights"] - 1
        opt["nights"] = quoted_nights
        opt["totalPrice"] = opt["unitPrice"] * opt["quantity"] * quoted_nights
        if opt["nightlyBreakdown"] is not None:
            opt["nightlyBreakdown"] = build_nightly_breakdown(
                r_meta["check_in"], quoted_nights, opt["unitPrice"], opt["quantity"]
            )
        pd_sc = build_pricing_details(opt["totalPrice"], b["currency"], fee_pct, vat_pct, "ROOM_NIGHT_SCOPE_MISMATCH")
        b["pricingDetails"] = pd_sc
        b["totalPrice"] = pd_sc["totalPrice"]
        class_a_registry["non_comparable_price_or_currency"][
            "bid_room_night_scope_mismatch_non_winning"
        ].append(
            {
                "request_id": b["customerRequest"],
                "bid_id": b["id"],
                "hotel_branch_id": b["hotelBranch"],
                "scope_mismatch_axis": "partial_nights",
                "request_nights": r_meta["nights"],
                "quoted_nights": quoted_nights,
                "request_rooms": req["roomCount"],
                "quoted_rooms": b["totalRooms"],
                "subtype": "bid_room_night_scope_mismatch_non_winning",
            }
        )

    scope_rooms_cands = [
        b
        for b in non_winning_submitted
        if b["customerRequest"] not in used_class_a_reqs
        and req_by_id[b["customerRequest"]]["roomCount"] >= 2
        and len(opts_by_bid[b["id"]]) == 1
    ]
    scope_rooms_bids = pick_balanced_by_cc(scope_rooms_cands, 3, 3)
    for b in scope_rooms_bids:
        req = req_by_id[b["customerRequest"]]
        r_meta = req_meta_by_id[b["customerRequest"]]
        opt = opts_by_bid[b["id"]][0]
        quoted_rooms = req["roomCount"] - 1
        opt["quantity"] = quoted_rooms
        opt["totalPrice"] = opt["unitPrice"] * quoted_rooms * opt["nights"]
        if opt["nightlyBreakdown"] is not None:
            opt["nightlyBreakdown"] = build_nightly_breakdown(
                r_meta["check_in"], opt["nights"], opt["unitPrice"], quoted_rooms
            )
        b["totalRooms"] = quoted_rooms
        pd_sc = build_pricing_details(opt["totalPrice"], b["currency"], fee_pct, vat_pct, "ROOM_NIGHT_SCOPE_MISMATCH")
        b["pricingDetails"] = pd_sc
        b["totalPrice"] = pd_sc["totalPrice"]
        class_a_registry["non_comparable_price_or_currency"][
            "bid_room_night_scope_mismatch_non_winning"
        ].append(
            {
                "request_id": b["customerRequest"],
                "bid_id": b["id"],
                "hotel_branch_id": b["hotelBranch"],
                "scope_mismatch_axis": "partial_rooms",
                "request_nights": r_meta["nights"],
                "quoted_nights": opt["nights"],
                "request_rooms": req["roomCount"],
                "quoted_rooms": quoted_rooms,
                "subtype": "bid_room_night_scope_mismatch_non_winning",
            }
        )

    # (4) 24 ota_compare_non_comparable_basis (12 VN + 12 KR, non-winning, nights >= 2)
    ota_nc_cands = [
        b
        for b in non_winning_submitted
        if b["customerRequest"] not in used_class_a_reqs
        and req_meta_by_id[b["customerRequest"]]["nights"] >= 2
    ]
    ota_nc_bids = pick_balanced_by_cc(ota_nc_cands, 12, 12)
    for b in ota_nc_bids:
        opt0 = opts_by_bid[b["id"]][0]
        per_night_agoda = round_local_price(opt0["unitPrice"] * 1.14, b["currency"])
        per_night_booking = round_local_price(opt0["unitPrice"] * 1.18, b["currency"])
        b["pricingCompareOTAs"] = {
            "agoda": per_night_agoda,
            "booking": per_night_booking,
            "trip": None,
            "expedia": None,
            "basis": "PER_NIGHT_VS_TOTAL_STAY_MISMATCH",
            "comparable": False,
        }
        class_a_registry["non_comparable_price_or_currency"][
            "ota_compare_non_comparable_basis"
        ].append(
            {
                "request_id": b["customerRequest"],
                "bid_id": b["id"],
                "hotel_branch_id": b["hotelBranch"],
                "basis": "PER_NIGHT_VS_TOTAL_STAY_MISMATCH",
                "subtype": "ota_compare_non_comparable_basis",
            }
        )

    # --- 5C. missing_or_conflicting_award_evidence (35 closed/ended requests, independent of open!) ---
    awarded_bids_cands = [
        b
        for b in hotel_bids
        if b["bidStatus"] == "accepted"
        and b["customerRequest"] not in used_class_a_reqs
        and b["customerRequest"] in bkg_by_req
        and req_by_id[b["customerRequest"]]["requestStatus"] == "completed"
    ]

    drop_booking_ids: set[str] = set()

    # (1) 15 completed_request_accepted_bid_missing_booking_row (8 VN + 7 KR)
    miss_bkg_bids = pick_balanced_by_cc(awarded_bids_cands, 8, 7)
    for b in miss_bkg_bids:
        req_id = b["customerRequest"]
        bkg = bkg_by_req.pop(req_id)
        drop_booking_ids.add(bkg["id"])
        class_a_registry["missing_or_conflicting_award_evidence"][
            "completed_request_accepted_bid_missing_booking_row"
        ].append(
            {
                "request_id": req_id,
                "bid_id": b["id"],
                "booking_id": None,
                "hotel_branch_id": b["hotelBranch"],
                "requestStatus": "completed",
                "bidStatus": "accepted",
                "subtype": "completed_request_accepted_bid_missing_booking_row",
            }
        )

    # (2) 10 booking_missing_fulfillment_snapshot (5 VN + 5 KR)
    rem_awarded = [b for b in awarded_bids_cands if b["customerRequest"] not in used_class_a_reqs]
    miss_fs_bids = pick_balanced_by_cc(rem_awarded, 5, 5)
    for b in miss_fs_bids:
        req_id = b["customerRequest"]
        bkg = bkg_by_req[req_id]
        bkg["fulfillmentSnapshot"] = None
        class_a_registry["missing_or_conflicting_award_evidence"][
            "booking_missing_fulfillment_snapshot"
        ].append(
            {
                "request_id": req_id,
                "bid_id": b["id"],
                "booking_id": bkg["id"],
                "hotel_branch_id": b["hotelBranch"],
                "requestStatus": "completed",
                "bidStatus": "accepted",
                "subtype": "booking_missing_fulfillment_snapshot",
            }
        )

    # (3) 5 conflicting_cancelled_request_with_booking (3 VN + 2 KR)
    rem_awarded = [b for b in awarded_bids_cands if b["customerRequest"] not in used_class_a_reqs]
    conf_can_bids = pick_balanced_by_cc(rem_awarded, 3, 2)
    for b in conf_can_bids:
        req_id = b["customerRequest"]
        req_by_id[req_id]["requestStatus"] = "cancelled"
        bkg = bkg_by_req[req_id]
        class_a_registry["missing_or_conflicting_award_evidence"][
            "conflicting_cancelled_request_with_booking"
        ].append(
            {
                "request_id": req_id,
                "bid_id": b["id"],
                "booking_id": bkg["id"],
                "hotel_branch_id": b["hotelBranch"],
                "requestStatus": "cancelled",
                "bidStatus": "accepted",
                "bookingStatus": bkg["bookingStatus"],
                "subtype": "conflicting_cancelled_request_with_booking",
            }
        )

    # (4) 5 conflicting_expired_request_with_accepted_bid_no_booking (2 VN + 3 KR)
    rem_awarded = [b for b in awarded_bids_cands if b["customerRequest"] not in used_class_a_reqs]
    conf_exp_bids = pick_balanced_by_cc(rem_awarded, 2, 3)
    for b in conf_exp_bids:
        req_id = b["customerRequest"]
        req_by_id[req_id]["requestStatus"] = "expired"
        bkg = bkg_by_req.pop(req_id)
        drop_booking_ids.add(bkg["id"])
        class_a_registry["missing_or_conflicting_award_evidence"][
            "conflicting_expired_request_with_accepted_bid_no_booking"
        ].append(
            {
                "request_id": req_id,
                "bid_id": b["id"],
                "booking_id": None,
                "hotel_branch_id": b["hotelBranch"],
                "requestStatus": "expired",
                "bidStatus": "accepted",
                "subtype": "conflicting_expired_request_with_accepted_bid_no_booking",
            }
        )

    if drop_booking_ids:
        accommodation_bookings = [k for k in accommodation_bookings if k["id"] not in drop_booking_ids]

    # --- 5D. ambiguous_submission_trap (30 unsubmitted bids: 15 rt=0 + 15 stale totalPrice) ---
    unsub_cands = [
        b
        for b in hotel_bids
        if b["respondAt"] is None
        and b["bidRoomOptions"] == []
        and b["bidStatus"] == "rejected"
        and b["customerRequest"] not in used_class_a_reqs
        and req_by_id[b["customerRequest"]]["requestStatus"] != "open"
    ]

    def pick_balanced_unsub(cands: list[dict[str, Any]], n_vn: int, n_kr: int) -> list[dict[str, Any]]:
        vn_c = [b for b in cands if hotel_by_id[b["hotelBranch"]]["countryCode"] == "VN" and b["customerRequest"] not in used_class_a_reqs]
        kr_c = [b for b in cands if hotel_by_id[b["hotelBranch"]]["countryCode"] == "KR" and b["customerRequest"] not in used_class_a_reqs]
        rng_class_a.shuffle(vn_c)
        rng_class_a.shuffle(kr_c)
        picked: list[dict[str, Any]] = []
        for pool, target_n in ((vn_c, n_vn), (kr_c, n_kr)):
            cnt = 0
            for b in pool:
                if b["customerRequest"] in used_class_a_reqs or b["id"] in used_class_a_bids:
                    continue
                picked.append(b)
                used_class_a_bids.add(b["id"])
                used_class_a_reqs.add(b["customerRequest"])
                cnt += 1
                if cnt >= target_n:
                    break
            assert cnt == target_n, f"Shortfall picking unsub traps: {cnt} < {target_n}"
        return picked

    trap_rt0_bids = pick_balanced_unsub(unsub_cands, 8, 7)
    for b in trap_rt0_bids:
        b["responseTime"] = 0
        class_a_registry["ambiguous_submission_trap"]["unsubmitted_bid_with_response_time_zero"].append(
            {
                "request_id": b["customerRequest"],
                "bid_id": b["id"],
                "hotel_branch_id": b["hotelBranch"],
                "bidStatus": b["bidStatus"],
                "respondAt": None,
                "responseTime": 0,
                "subtype": "unsubmitted_bid_with_response_time_zero",
            }
        )

    rem_unsub = [b for b in unsub_cands if b["customerRequest"] not in used_class_a_reqs]
    trap_stale_bids = pick_balanced_unsub(rem_unsub, 7, 8)
    for b in trap_stale_bids:
        h_be = hotel_by_id[b["hotelBranch"]]
        req = req_by_id[b["customerRequest"]]
        r_meta = req_meta_by_id[b["customerRequest"]]
        base_rc = rcs_by_hotel[b["hotelBranch"]][0]
        stale_price = round_local_price(
            base_rc["pricePerNight"] * req["roomCount"] * r_meta["nights"] * 1.265, h_be["currency"]
        )
        b["totalPrice"] = stale_price
        b["currency"] = h_be["currency"]
        class_a_registry["ambiguous_submission_trap"][
            "unsubmitted_rejected_bid_with_stale_total_price"
        ].append(
            {
                "request_id": b["customerRequest"],
                "bid_id": b["id"],
                "hotel_branch_id": b["hotelBranch"],
                "bidStatus": "rejected",
                "respondAt": None,
                "stale_totalPrice": stale_price,
                "subtype": "unsubmitted_rejected_bid_with_stale_total_price",
            }
        )

    # =========================================================================
    # 6. Build Class B Isolated Quality Test Files (Exact 21 Reserved BE IDs -> 24 Rows)
    # =========================================================================
    # Pick clean reference records from early stable month (2025-10) for realistic templates
    sample_clean_reqs = [
        req for req in customer_requests if req["requestStatus"] == "completed" and req["id"] not in used_class_a_reqs
    ][:20]
    sample_clean_bids = [
        b for b in hotel_bids if b["bidStatus"] == "accepted" and b["id"] not in used_class_a_bids and b["customerRequest"] in bkg_by_req
    ][:20]

    qt_customer_requests: list[dict[str, Any]] = []
    qt_hotel_bids: list[dict[str, Any]] = []
    qt_accommodation_bookings: list[dict[str, Any]] = []
    class_b_registry: list[dict[str, Any]] = []

    def clone_req(base_req: dict[str, Any], new_id: str, new_code: str) -> dict[str, Any]:
        c = json.loads(json.dumps(base_req))
        c["id"] = new_id
        c["code"] = new_code
        return c

    def clone_bid(base_bid: dict[str, Any], new_id: str) -> dict[str, Any]:
        c = json.loads(json.dumps(base_bid))
        c["id"] = new_id
        return c

    def clone_bkg(base_bkg: dict[str, Any], new_id: str) -> dict[str, Any]:
        c = json.loads(json.dumps(base_bkg))
        c["id"] = new_id
        return c

    # 6A. qt_customer_requests.jsonl (3 rows: req_qt_miss_01, req_qt_miss_02, req_qt_postcut_01)
    r_m1 = clone_req(sample_clean_reqs[0], "req_qt_miss_01", "CRQ-QTMISS01")
    r_m1["checkInDate"] = None
    qt_customer_requests.append(r_m1)
    class_b_registry.append({"reserved_id": "req_qt_miss_01", "case_type": "missing_required_field_be", "file": "quality_test_cases/qt_customer_requests.jsonl", "fault": "checkInDate is null"})

    r_m2 = clone_req(sample_clean_reqs[1], "req_qt_miss_02", "CRQ-QTMISS02")
    r_m2["currency"] = None
    qt_customer_requests.append(r_m2)
    class_b_registry.append({"reserved_id": "req_qt_miss_02", "case_type": "missing_required_field_be", "file": "quality_test_cases/qt_customer_requests.jsonl", "fault": "currency is null"})

    r_pc1 = clone_req(sample_clean_reqs[2], "req_qt_postcut_01", "CRQ-QTPOST01")
    r_pc1["createdAt"] = "2026-12-01T01:15:00Z"
    r_pc1["expiredAt"] = "2026-12-01T03:15:00Z"
    r_pc1["checkInDate"] = "2026-12-10"
    r_pc1["checkOutDate"] = "2026-12-12"
    qt_customer_requests.append(r_pc1)
    class_b_registry.append({"reserved_id": "req_qt_postcut_01", "case_type": "post_cutoff_event_be", "file": "quality_test_cases/qt_customer_requests.jsonl", "fault": "createdAt=2026-12-01T01:15:00Z >= cutoff"})

    # 6B. qt_hotel_bids.jsonl (16 rows: 3 dup x2 + 2 miss + 5 orphan + 3 postcut)
    for idx, dup_id in enumerate(["bid_qt_dup_01", "bid_qt_dup_02", "bid_qt_dup_03"]):
        b_dup = clone_bid(sample_clean_bids[idx], dup_id)
        qt_hotel_bids.append(b_dup)
        qt_hotel_bids.append(json.loads(json.dumps(b_dup)))  # exact duplicate PK row
        class_b_registry.append({"reserved_id": dup_id, "case_type": "duplicate_bid_id", "file": "quality_test_cases/qt_hotel_bids.jsonl", "fault": "duplicate primary key id appears twice"})

    b_m1 = clone_bid(sample_clean_bids[3], "bid_qt_miss_01")
    b_m1["hotelBranch"] = None
    qt_hotel_bids.append(b_m1)
    class_b_registry.append({"reserved_id": "bid_qt_miss_01", "case_type": "missing_required_field_be", "file": "quality_test_cases/qt_hotel_bids.jsonl", "fault": "hotelBranch is null"})

    b_m2 = clone_bid(sample_clean_bids[4], "bid_qt_miss_02")
    b_m2["bidStatus"] = None
    qt_hotel_bids.append(b_m2)
    class_b_registry.append({"reserved_id": "bid_qt_miss_02", "case_type": "missing_required_field_be", "file": "quality_test_cases/qt_hotel_bids.jsonl", "fault": "bidStatus is null"})

    for idx, orph_id in enumerate(["bid_qt_orphan_01", "bid_qt_orphan_02", "bid_qt_orphan_03"]):
        b_o = clone_bid(sample_clean_bids[5 + idx], orph_id)
        b_o["customerRequest"] = f"req_qt_nonexistent_0{idx + 1}"
        qt_hotel_bids.append(b_o)
        class_b_registry.append({"reserved_id": orph_id, "case_type": "orphan_bid_be", "file": "quality_test_cases/qt_hotel_bids.jsonl", "fault": f"customerRequest={b_o['customerRequest']} does not exist"})

    for idx, orph_id in enumerate(["bid_qt_orphan_04", "bid_qt_orphan_05"]):
        b_o = clone_bid(sample_clean_bids[8 + idx], orph_id)
        b_o["hotelBranch"] = f"hb_qt_nonexistent_0{idx + 1}"
        qt_hotel_bids.append(b_o)
        class_b_registry.append({"reserved_id": orph_id, "case_type": "orphan_bid_be", "file": "quality_test_cases/qt_hotel_bids.jsonl", "fault": f"hotelBranch={b_o['hotelBranch']} does not exist"})

    b_pc1 = clone_bid(sample_clean_bids[10], "bid_qt_postcut_01")
    b_pc1["createdAt"] = "2026-12-01T00:00:00Z"
    b_pc1["respondAt"] = "2026-12-01T00:00:12Z"
    b_pc1["responseTime"] = 12
    b_pc1["expiredAt"] = "2026-12-01T01:00:12Z"
    qt_hotel_bids.append(b_pc1)
    class_b_registry.append({"reserved_id": "bid_qt_postcut_01", "case_type": "post_cutoff_event_be", "file": "quality_test_cases/qt_hotel_bids.jsonl", "fault": "createdAt == exact cutoff 2026-12-01T00:00:00Z (violates strict <)"})

    b_pc2 = clone_bid(sample_clean_bids[11], "bid_qt_postcut_02")
    b_pc2["createdAt"] = "2026-12-01T06:20:00Z"
    b_pc2["respondAt"] = "2026-12-01T06:21:10Z"
    b_pc2["responseTime"] = 70
    b_pc2["expiredAt"] = "2026-12-01T07:21:10Z"
    qt_hotel_bids.append(b_pc2)
    class_b_registry.append({"reserved_id": "bid_qt_postcut_02", "case_type": "post_cutoff_event_be", "file": "quality_test_cases/qt_hotel_bids.jsonl", "fault": "createdAt & respondAt after cutoff"})

    b_pc3 = clone_bid(sample_clean_bids[12], "bid_qt_postcut_03")
    b_pc3["createdAt"] = "2026-11-30T23:58:00Z"
    b_pc3["respondAt"] = "2026-12-01T00:04:30Z"
    b_pc3["responseTime"] = 390
    b_pc3["expiredAt"] = "2026-12-01T01:04:30Z"
    qt_hotel_bids.append(b_pc3)
    class_b_registry.append({"reserved_id": "bid_qt_postcut_03", "case_type": "post_cutoff_event_be", "file": "quality_test_cases/qt_hotel_bids.jsonl", "fault": "respondAt=2026-12-01T00:04:30Z after cutoff"})

    # 6C. qt_accommodation_bookings.jsonl (5 rows: 1 miss + 3 request_mismatch + 1 postcut)
    base_b_for_bkg = [bkg_by_req[b["customerRequest"]] for b in sample_clean_bids[:10]]

    k_m1 = clone_bkg(base_b_for_bkg[0], "bkg_qt_miss_01")
    k_m1["bookingStatus"] = None
    qt_accommodation_bookings.append(k_m1)
    class_b_registry.append({"reserved_id": "bkg_qt_miss_01", "case_type": "missing_required_field_be", "file": "quality_test_cases/qt_accommodation_bookings.jsonl", "fault": "bookingStatus is null"})

    for idx, mm_id in enumerate(["bkg_qt_mismatch_01", "bkg_qt_mismatch_02", "bkg_qt_mismatch_03"]):
        src_bkg = base_b_for_bkg[1 + idx]
        wrong_req_id = base_b_for_bkg[5 + idx]["customerRequestId"]
        assert wrong_req_id != src_bkg["customerRequestId"]
        k_mm = clone_bkg(src_bkg, mm_id)
        k_mm["customerRequestId"] = wrong_req_id
        qt_accommodation_bookings.append(k_mm)
        class_b_registry.append({
            "reserved_id": mm_id,
            "case_type": "request_mismatch_be",
            "file": "quality_test_cases/qt_accommodation_bookings.jsonl",
            "fault": f"customerRequestId={wrong_req_id} disagrees with hotelBidId={k_mm['hotelBidId']} parent={src_bkg['customerRequestId']}",
        })

    k_pc1 = clone_bkg(base_b_for_bkg[4], "bkg_qt_postcut_01")
    k_pc1["createdAt"] = "2026-12-01T02:45:00Z"
    if k_pc1["fulfillmentSnapshot"] is not None:
        k_pc1["fulfillmentSnapshot"]["confirmedAt"] = "2026-12-01T02:45:00Z"
    qt_accommodation_bookings.append(k_pc1)
    class_b_registry.append({"reserved_id": "bkg_qt_postcut_01", "case_type": "post_cutoff_event_be", "file": "quality_test_cases/qt_accommodation_bookings.jsonl", "fault": "booking.createdAt=2026-12-01T02:45:00Z >= cutoff"})

    # Keep RNG deterministic touch unused-warning free
    _ = rng_class_b.random()

    # =========================================================================
    # 7. Write Clean D02 Files + Catalog Reference + Class B Files
    # =========================================================================
    d02_paths = contract["output_paths"]["d02_files"]
    qt_paths = d02_paths["quality_test_files"]

    def write_jsonl(rel_path: str, records: list[dict[str, Any]]) -> tuple[Path, str]:
        out_path = REPO_ROOT / rel_path
        out_path.parent.mkdir(parents=True, exist_ok=True)
        h = hashlib.sha256()
        with out_path.open("w", encoding="utf-8", newline="\n") as f:
            for rec in records:
                line = json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n"
                f.write(line)
                h.update(line.encode("utf-8"))
        return out_path, h.hexdigest()

    def write_json(rel_path: str, obj: Any) -> tuple[Path, str]:
        out_path = REPO_ROOT / rel_path
        out_path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(obj, ensure_ascii=False, indent=2) + "\n"
        out_path.write_text(payload, encoding="utf-8")
        return out_path, hashlib.sha256(payload.encode("utf-8")).hexdigest()

    file_hashes: dict[str, str] = {}
    for key, records in (
        ("hotel_branches", hotel_branches),
        ("hotel_room_configs", hotel_room_configs),
        ("customer_requests", customer_requests),
        ("hotel_bids", hotel_bids),
        ("bid_room_options", bid_room_options),
        ("accommodation_bookings", accommodation_bookings),
    ):
        _, sha = write_jsonl(d02_paths[key], records)
        file_hashes[d02_paths[key]] = sha

    # Read-only catalog_reference.json (explicitly omitting forbidden_raw_be_fields_and_values)
    catalog_ref = {
        k: v for k, v in catalogs.items() if k != "forbidden_raw_be_fields_and_values"
    }
    _, sha_cat = write_json(d02_paths["catalog_reference"], catalog_ref)
    file_hashes[d02_paths["catalog_reference"]] = sha_cat

    # Class B isolated quality test files
    for key, records in (
        ("customer_requests", qt_customer_requests),
        ("hotel_bids", qt_hotel_bids),
        ("accommodation_bookings", qt_accommodation_bookings),
    ):
        _, sha = write_jsonl(qt_paths[key], records)
        file_hashes[qt_paths[key]] = sha

    # =========================================================================
    # 8. Comprehensive Built-In Self-Audit & Manifest Generation
    # =========================================================================
    audit = run_self_audit(
        contract=contract,
        hotel_branches=hotel_branches,
        hotel_room_configs=hotel_room_configs,
        customer_requests=customer_requests,
        hotel_bids=hotel_bids,
        bid_room_options=bid_room_options,
        accommodation_bookings=accommodation_bookings,
        qt_customer_requests=qt_customer_requests,
        qt_hotel_bids=qt_hotel_bids,
        qt_accommodation_bookings=qt_accommodation_bookings,
        class_a_registry=class_a_registry,
        class_b_registry=class_b_registry,
    )

    # Valid sub-second Auto-Bid summary
    subsec_auto_ids = [
        b["id"] for b in hotel_bids if b["isAutoBid"] and b["respondAt"] is not None and b["responseTime"] == 0
    ]

    manifest = {
        "schema_version": "1.0.0",
        "deliverable": "D02_BE_Synthetic_Dataset",
        "scope_guardrail": "STEP 02 raw BE logical export only (no STEP 04-10 derived analytics).",
        "seeds": {
            "be_seed": be_seed,
            "quality_test_seed": qt_seed,
        },
        "time_contract": {
            "window_start_utc": contract["time_contract"]["window_start_utc"],
            "global_cutoff_utc": CUTOFF_STR,
            "monthly_count_anchor": "hotel_bids.createdAt",
        },
        "entity_counts": {
            "hotel_branches": len(hotel_branches),
            "hotel_room_configs": len(hotel_room_configs),
            "customer_requests": len(customer_requests),
            "hotel_bids": len(hotel_bids),
            "bid_room_options": len(bid_room_options),
            "accommodation_bookings": len(accommodation_bookings),
            "qt_customer_requests": len(qt_customer_requests),
            "qt_hotel_bids": len(qt_hotel_bids),
            "qt_accommodation_bookings": len(qt_accommodation_bookings),
        },
        "file_sha256": dict(sorted(file_hashes.items())),
        "monthly_country_bid_counts": audit["monthly_country_bid_counts"],
        "hotel_month_bid_counts": audit["hotel_month_bid_counts"],
        "distributions": audit["distributions"],
        "valid_subsecond_autobid_zero_rt": {
            "count": len(subsec_auto_ids),
            "sample_ids": subsec_auto_ids[:20],
        },
        "class_a_registry": class_a_registry,
        "class_a_counts": audit["class_a_counts"],
        "class_b_registry": class_b_registry,
        "class_b_counts": audit["class_b_counts"],
        "section4_be_counter_examples": audit["section4_be_counter_examples"],
        "holiday_and_trajectory_summary": audit["holiday_and_trajectory_summary"],
        "self_audit_passed": audit["all_passed"],
        "self_audit_errors": audit["errors"],
    }
    write_json(d02_paths["manifest"], manifest)

    elapsed = time.monotonic() - t0
    print(f"[generate_be_data] Completed in {elapsed:.2f}s | self_audit_passed={audit['all_passed']}")
    print(json.dumps(manifest["entity_counts"], indent=2))
    print("Submitted offer share:", f"{audit['distributions']['submitted_offer_share']:.4f}")
    print("Request outcome shares:", json.dumps(audit["distributions"]["request_status_shares"], indent=2))
    print("Bids per matched request:", json.dumps(audit["distributions"]["bids_per_matched_request"], indent=2))
    print("Class A counts:", json.dumps(audit["class_a_counts"], indent=2))
    print("Class B counts:", json.dumps(audit["class_b_counts"], indent=2))
    print("Section 4 BE counter-examples:", json.dumps(audit["section4_be_counter_examples"], indent=2))
    if not audit["all_passed"]:
        print("SELF-AUDIT FAILURES:")
        for e in audit["errors"]:
            print("  -", e)
        sys.exit(1)


def run_self_audit(
    contract: dict[str, Any],
    hotel_branches: list[dict[str, Any]],
    hotel_room_configs: list[dict[str, Any]],
    customer_requests: list[dict[str, Any]],
    hotel_bids: list[dict[str, Any]],
    bid_room_options: list[dict[str, Any]],
    accommodation_bookings: list[dict[str, Any]],
    qt_customer_requests: list[dict[str, Any]],
    qt_hotel_bids: list[dict[str, Any]],
    qt_accommodation_bookings: list[dict[str, Any]],
    class_a_registry: dict[str, Any],
    class_b_registry: list[dict[str, Any]],
) -> dict[str, Any]:
    errors: list[str] = []

    def check(cond: bool, msg: str) -> None:
        if not cond:
            errors.append(msg)

    # 1. Exact schema field sets matching BE_data_dictionary.csv
    expected_fields: dict[str, set[str]] = defaultdict(set)
    with BE_DICT_PATH.open("r", encoding="utf-8") as f:
        header = f.readline()
        for line in f:
            parts = line.split(",", 2)
            if len(parts) >= 2:
                expected_fields[parts[0].strip()].add(parts[1].strip())

    for ename, rows in (
        ("hotel_branches", hotel_branches),
        ("hotel_room_configs", hotel_room_configs),
        ("customer_requests", customer_requests),
        ("hotel_bids", hotel_bids),
        ("bid_room_options", bid_room_options),
        ("accommodation_bookings", accommodation_bookings),
    ):
        exp_set = expected_fields[ename]
        for r in rows:
            if set(r.keys()) != exp_set:
                errors.append(f"Schema key mismatch on {ename} id={r.get('id')}: {set(r.keys()) ^ exp_set}")
                break

    # 2. Forbidden fields & derived enums check across ALL clean BE rows
    forb_fields = set(contract["catalogs"]["forbidden_raw_be_fields_and_values"]["forbidden_field_names"])
    forb_vals = set(contract["catalogs"]["forbidden_raw_be_fields_and_values"]["forbidden_status_values"])
    for ename, rows in (
        ("hotel_branches", hotel_branches),
        ("hotel_room_configs", hotel_room_configs),
        ("customer_requests", customer_requests),
        ("hotel_bids", hotel_bids),
        ("bid_room_options", bid_room_options),
        ("accommodation_bookings", accommodation_bookings),
    ):
        for r in rows:
            bad_k = set(r.keys()) & forb_fields
            if bad_k:
                errors.append(f"Forbidden key {bad_k} in {ename} {r['id']}")
                break
            for k, v in r.items():
                if isinstance(v, str) and v in forb_vals:
                    errors.append(f"Forbidden value {v!r} on {ename}.{k} ({r['id']})")
                    break

    # 3. Unique PKs & FK Integrity
    hb_map = {h["id"]: h for h in hotel_branches}
    hrc_map = {r["id"]: r for r in hotel_room_configs}
    req_map = {r["id"]: r for r in customer_requests}
    bid_map = {b["id"]: b for b in hotel_bids}
    bro_map = {o["id"]: o for o in bid_room_options}
    bkg_map = {k["id"]: k for k in accommodation_bookings}

    check(len(hb_map) == 20, f"Expected 20 hotel_branches, got {len(hb_map)}")
    check(len(hrc_map) == 90, f"Expected 90 hotel_room_configs, got {len(hrc_map)}")
    check(len(req_map) == len(customer_requests), "Duplicate customer_requests PK")
    check(len(bid_map) == len(hotel_bids), "Duplicate hotel_bids PK")
    check(len(bro_map) == len(bid_room_options), "Duplicate bid_room_options PK")
    check(len(bkg_map) == len(accommodation_bookings), "Duplicate accommodation_bookings PK")

    req_range = contract["be_generation_rules"]["customer_requests_estimated_range"]
    check(req_range[0] <= len(customer_requests) <= req_range[1], f"Requests {len(customer_requests)} outside {req_range}")
    check(len(hotel_bids) == 34800, f"Expected 34800 bids, got {len(hotel_bids)}")

    # 4. Exact monthly x country bid counts & hotel x month non-zero coverage
    mc_counts: dict[str, dict[str, int]] = defaultdict(lambda: {"VN": 0, "KR": 0, "total": 0})
    hm_counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    pair_seen: set[tuple[str, str]] = set()
    cross_dest_bids = 0
    post_cutoff_leaks = 0
    scope_mismatch_ids = {
        x["bid_id"]
        for x in class_a_registry["non_comparable_price_or_currency"]["bid_room_night_scope_mismatch_non_winning"]
    }
    trap_stale_ids = {
        x["bid_id"]
        for x in class_a_registry["ambiguous_submission_trap"]["unsubmitted_rejected_bid_with_stale_total_price"]
    }
    trap_rt0_ids = {
        x["bid_id"]
        for x in class_a_registry["ambiguous_submission_trap"]["unsubmitted_bid_with_response_time_zero"]
    }
    resub_bid_ids = {x["bid_id"] for x in class_a_registry["historical_room_option"]}

    # Check request invariants
    for req in customer_requests:
        c_dt = parse_utc(req["createdAt"])
        if not (WINDOW_START_DT <= c_dt < CUTOFF_DT):
            post_cutoff_leaks += 1
        check(req["segmentType"] is None, f"segmentType non-null on {req['id']}")
        gc = req["guestComposition"]
        check(req["guestCount"] == gc["adults"] + gc["children"] + gc["infants"], f"guestCount mismatch on {req['id']}")
        check(1 <= req["roomCount"] <= req["guestCount"], f"roomCount > guestCount on {req['id']}")
        check(math.ceil(req["guestCount"] / req["roomCount"]) <= 4, f"ceil(guest/room)>4 on {req['id']}")
        check(len(req["serviceTypes"]) <= 2, f"EC-14 >2 services on {req['id']}")
        ci = date.fromisoformat(req["checkInDate"])
        co = date.fromisoformat(req["checkOutDate"])
        check(ci >= c_dt.date() and co > ci, f"Invalid stay dates on {req['id']}")

    # Check room configs -> hotel_branches
    rcs_by_h: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rc in hotel_room_configs:
        check(rc["hotelBranch"] in hb_map, f"Orphan hotel_room_config {rc['id']}")
        rcs_by_h[rc["hotelBranch"]].append(rc)

    # Check bid_room_options -> hotel_bids & hotel_room_configs
    active_opts_by_bid: dict[str, list[dict[str, Any]]] = defaultdict(list)
    superseded_opts_by_bid: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for o in bid_room_options:
        check(o["hotelBid"] in bid_map, f"Orphan bro.hotelBid {o['id']}")
        b = bid_map[o["hotelBid"]]
        for rc_id in o["roomOptions"]:
            check(rc_id in hrc_map and hrc_map[rc_id]["hotelBranch"] == b["hotelBranch"], f"Cross-hotel rc in {o['id']}")
        check(o["totalPrice"] == o["quantity"] * o["nights"] * o["unitPrice"], f"bro totalPrice mismatch {o['id']}")
        if o["nightlyBreakdown"] is not None:
            check(sum(x["lineTotal"] for x in o["nightlyBreakdown"]) == o["totalPrice"], f"nightlyBreakdown mismatch {o['id']}")
        if o["isSuperseded"]:
            check(o["optionVersion"] == 1 and o["supersededAt"] == b["respondAt"], f"Superseded invariant failed on {o['id']}")
            superseded_opts_by_bid[o["hotelBid"]].append(o)
        else:
            check(o["supersededAt"] is None, f"Active opt has supersededAt on {o['id']}")
            active_opts_by_bid[o["hotelBid"]].append(o)

    bids_by_req_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for b in hotel_bids:
        req = req_map.get(b["customerRequest"])
        hb = hb_map.get(b["hotelBranch"])
        check(req is not None and hb is not None, f"Orphan FK on bid {b['id']}")
        if req is None or hb is None:
            continue
        bids_by_req_map[req["id"]].append(b)
        pair = (b["customerRequest"], b["hotelBranch"])
        check(pair not in pair_seen, f"Duplicate (request, hotel) pair {pair}")
        pair_seen.add(pair)

        if req["locationCodes"]["stayingCountry"] != hb["countryCode"] or req["locationCodes"]["stayingProvince"] != hb["provinceCode"]:
            cross_dest_bids += 1

        # Verify eligible_pool_filter holds for every clean bid!
        req_nights = (date.fromisoformat(req["checkOutDate"]) - date.fromisoformat(req["checkInDate"])).days
        elig_rcs = hotel_passes_filter(
            hb, rcs_by_h[hb["id"]], req["roomTypes"], req["filterOptions"], req_nights, req["roomCount"], req["guestCount"]
        )
        check(len(elig_rcs) > 0, f"Bid {b['id']} failed eligible_pool_filter")

        bc_dt = parse_utc(b["createdAt"])
        rc_dt = parse_utc(req["createdAt"])
        if not (WINDOW_START_DT <= bc_dt < CUTOFF_DT) or bc_dt < rc_dt:
            post_cutoff_leaks += 1
        ym_key = b["createdAt"][:7]
        mc_counts[ym_key][hb["countryCode"]] += 1
        mc_counts[ym_key]["total"] += 1
        hm_counts[hb["id"]][ym_key] += 1

        if b["respondAt"] is not None:
            resp_dt = parse_utc(b["respondAt"])
            if not (bc_dt <= resp_dt < CUTOFF_DT):
                post_cutoff_leaks += 1
            check(b["responseTime"] == int((resp_dt - bc_dt).total_seconds()), f"responseTime mismatch on {b['id']}")
            act_opts = active_opts_by_bid[b["id"]]
            check(len(act_opts) >= 1 and set(b["bidRoomOptions"]) == {o["id"] for o in act_opts}, f"bidRoomOptions mismatch {b['id']}")
            sum_qty = sum(o["quantity"] for o in act_opts)
            sum_base = sum(o["totalPrice"] for o in act_opts)
            check(sum_qty == b["totalRooms"], f"totalRooms != sum(active qty) on {b['id']}")
            if b["id"] not in scope_mismatch_ids:
                check(sum_qty == req["roomCount"], f"totalRooms != req.roomCount on {b['id']}")
            check(b["pricingDetails"] is not None and b["pricingDetails"]["basePrice"] == sum_base, f"basePrice mismatch on {b['id']}")
            check(b["totalPrice"] == b["pricingDetails"]["totalPrice"], f"totalPrice mismatch on {b['id']}")
            if b["isAutoBid"]:
                check(hb["enableAutoBid"] and req["guestCount"] <= 8 and req["roomCount"] <= 4, f"AutoBid guardrail broken on {b['id']}")
                for o in act_opts:
                    for rcid in o["roomOptions"]:
                        check(hrc_map[rcid]["isAutoBidEnabled"], f"AutoBid room toggle broken on {b['id']}")
            if b["matchScore"] == 100.0:
                check(b["unmatchedItems"] == {}, f"matchScore=100 but non-empty unmatched on {b['id']}")
            if b["bidStatus"] != "waiting":
                check(b["expiredAt"] is None or parse_utc(b["expiredAt"]) < CUTOFF_DT, f"Non-waiting expiredAt>=cutoff on {b['id']}")
        else:
            check(b["bidRoomOptions"] == [] and len(active_opts_by_bid[b["id"]]) == 0, f"Unsubmitted has options on {b['id']}")
            if b["id"] not in trap_rt0_ids:
                check(b["responseTime"] is None, f"Unexpected non-null responseTime on unsub {b['id']}")
            if b["id"] not in trap_stale_ids:
                check(b["totalPrice"] is None, f"Unexpected non-null totalPrice on unsub {b['id']}")

        if b["cancelledAt"] is not None:
            can_dt = parse_utc(b["cancelledAt"])
            if not (bc_dt <= can_dt < CUTOFF_DT):
                post_cutoff_leaks += 1

    check(cross_dest_bids == 0, f"Found {cross_dest_bids} cross-destination bids")
    check(post_cutoff_leaks == 0, f"Found {post_cutoff_leaks} timestamp/cutoff violations")

    # Verify exact 30 month x country bid targets
    for m_spec in contract["monthly_bid_targets"]["months"]:
        m = m_spec["month"]
        for cc_key, cc in (("vn", "VN"), ("kr", "KR")):
            got = mc_counts[m][cc]
            exp = int(m_spec[cc_key])
            check(got == exp, f"Month {m} {cc} bids={got} != target {exp}")

    # Verify every hotel has bids in every month
    months_ordered = contract["time_contract"]["months_ordered"]
    for hid in hb_map:
        for m in months_ordered:
            check(hm_counts[hid][m] > 0, f"Hotel {hid} has 0 bids in {m}")

    # Verify bookings
    bkg_by_req_check: dict[str, dict[str, Any]] = {}
    for k in accommodation_bookings:
        check(k["productType"] == "accommodation", f"Bad productType on {k['id']}")
        check(k["currency"] in ("VND", "KRW"), f"Bad booking currency {k['currency']} on {k['id']}")
        b = bid_map.get(k["hotelBidId"])
        req = req_map.get(k["customerRequestId"])
        check(b is not None and req is not None, f"Orphan FK on booking {k['id']}")
        if b is None or req is None:
            continue
        check(b["customerRequest"] == req["id"], f"Booking request mismatch in clean data {k['id']}")
        check(b["bidStatus"] == "accepted", f"Booking bid not accepted {k['id']}")
        check(k["totalPrice"] == b["totalPrice"] and k["currency"] == b["currency"], f"Booking price/ccy mismatch {k['id']}")
        k_dt = parse_utc(k["createdAt"])
        b_resp_dt = parse_utc(b["respondAt"])
        b_exp_dt = parse_utc(b["expiredAt"])
        check(b_resp_dt <= k_dt < min(b_exp_dt, CUTOFF_DT), f"Booking createdAt out of bounds {k['id']}")
        fs = k["fulfillmentSnapshot"]
        if fs is not None:
            check(fs["confirmedAt"] == k["createdAt"], f"fs.confirmedAt mismatch {k['id']}")
            for ts_k in ("cancelledAt", "refundedAt"):
                if fs[ts_k] is not None:
                    check(parse_utc(fs[ts_k]) < CUTOFF_DT, f"fs.{ts_k} >= cutoff on {k['id']}")
        bkg_by_req_check[req["id"]] = k

    # [BE-CAUSAL-01] Verify 0 peer respondAt > winning_booking.createdAt across ALL bookings
    peer_after_award = 0
    cancel_after_award = 0
    min_pre_award_gap_sec: int | None = None
    for req_id, k in bkg_by_req_check.items():
        k_dt = parse_utc(k["createdAt"])
        for pb in bids_by_req_map[req_id]:
            if pb["respondAt"] is not None:
                pr_dt = parse_utc(pb["respondAt"])
                gap = int((k_dt - pr_dt).total_seconds())
                if min_pre_award_gap_sec is None or gap < min_pre_award_gap_sec:
                    min_pre_award_gap_sec = gap
                if pr_dt > k_dt:
                    peer_after_award += 1
            if pb["cancelledAt"] is not None and parse_utc(pb["cancelledAt"]) > k_dt:
                cancel_after_award += 1
    check(peer_after_award == 0, f"[BE-CAUSAL-01] Found {peer_after_award} peer bids with respondAt > booking.createdAt")
    check(cancel_after_award == 0, f"[BE-CAUSAL-01] Found {cancel_after_award} peer bids with cancelledAt > booking.createdAt")

    # Check cancelledNoMatchedHotel requests have 0 bids & 0 bookings
    no_match_reqs = [r for r in customer_requests if r["requestStatus"] == "cancelledNoMatchedHotel"]
    for r in no_match_reqs:
        check(r["isNoMatchedHotel"] is True and len(bids_by_req_map[r["id"]]) == 0 and r["id"] not in bkg_by_req_check, f"No-match invariant failed {r['id']}")

    # 5. Compute Section 4 BE Counter-Example Counts
    s4 = {
        "low_price_wins": 0,
        "low_price_loses": 0,
        "high_price_wins": 0,
        "high_match_wins": 0,
        "high_match_loses": 0,
        "current_above_winner_below_peer_median_excl_self": 0,
        "current_above_winner_below_all_median": 0,
        "fast_response_wins": 0,
        "fast_response_loses": 0,
        "slow_response_wins": 0,
        "unsubmitted_raw_rejected": 0,
        "expired_before_award_strict": 0,
        "expired_submitted_total": 0,
        "cancelled_by_hotel_before_award_strict": 0,
        "cancelled_by_hotel_total": 0,
        "manual_bid_resubmit_option_replaced": len(resub_bid_ids),
        "single_offer_wins": 0,
        "single_offer_no_winner": 0,
        "ended_request_zero_submitted_offers": 0,
        "no_match_requests": len(no_match_reqs),
        "winner_not_cheapest_in_multi_offer": 0,
        "requests_room_count_gt_4": sum(1 for r in customer_requests if r["roomCount"] > 4),
        "requests_guest_count_gt_8": sum(1 for r in customer_requests if r["guestCount"] > 8),
        "stay_dates_past_cutoff": sum(1 for r in customer_requests if r["checkInDate"] >= "2026-12-01" or r["checkOutDate"] >= "2026-12-01"),
    }

    for b in hotel_bids:
        if b["respondAt"] is None and b["bidStatus"] == "rejected":
            s4["unsubmitted_raw_rejected"] += 1
        if b["respondAt"] is not None and b["bidStatus"] == "expired":
            s4["expired_submitted_total"] += 1
        if b["bidStatus"] == "cancelledByHotel":
            s4["cancelled_by_hotel_total"] += 1

    for req in customer_requests:
        rid = req["id"]
        rbids = bids_by_req_map[rid]
        sub_bids = [b for b in rbids if b["respondAt"] is not None]
        comp_bids = [
            b
            for b in sub_bids
            if b["currency"] == req["currency"]
            and b["pricingDetails"] is not None
            and b["pricingDetails"]["priceBasis"] == "TAX_AND_FEE_INCLUDED"
        ]
        bkg = bkg_by_req_check.get(rid)
        winners = [b for b in sub_bids if b["bidStatus"] == "accepted"]
        winner = winners[0] if winners else None

        if len(rbids) >= 1 and len(sub_bids) == 0 and req["requestStatus"] in ("expired", "cancelled"):
            s4["ended_request_zero_submitted_offers"] += 1
        if len(sub_bids) == 1:
            if winner is not None and bkg is not None:
                s4["single_offer_wins"] += 1
            elif req["requestStatus"] in ("expired", "cancelled") and bkg is None:
                s4["single_offer_no_winner"] += 1

        if winner is not None and bkg is not None:
            bkg_dt = parse_utc(bkg["createdAt"])
            for b in sub_bids:
                if b is winner:
                    if b["matchScore"] >= 90.0:
                        s4["high_match_wins"] += 1
                    if b["responseTime"] <= 60:
                        s4["fast_response_wins"] += 1
                    if b["responseTime"] >= 721:
                        s4["slow_response_wins"] += 1
                else:
                    if b["matchScore"] >= 90.0:
                        s4["high_match_loses"] += 1
                    if b["responseTime"] <= 60:
                        s4["fast_response_loses"] += 1
                    if b["bidStatus"] == "expired" and parse_utc(b["expiredAt"]) < bkg_dt:
                        s4["expired_before_award_strict"] += 1
                    if b["bidStatus"] == "cancelledByHotel" and b["cancelledAt"] is not None and parse_utc(b["cancelledAt"]) < bkg_dt:
                        s4["cancelled_by_hotel_before_award_strict"] += 1

            if len(comp_bids) >= 2 and winner in comp_bids:
                min_p = min(b["totalPrice"] for b in comp_bids)
                max_p = max(b["totalPrice"] for b in comp_bids)
                if winner["totalPrice"] == min_p:
                    s4["low_price_wins"] += 1
                else:
                    s4["winner_not_cheapest_in_multi_offer"] += 1
                if winner["totalPrice"] == max_p and max_p > min_p:
                    s4["high_price_wins"] += 1
                for b in comp_bids:
                    if b is not winner and b["totalPrice"] == min_p and min_p < winner["totalPrice"]:
                        s4["low_price_loses"] += 1
                if len(comp_bids) >= 3:
                    all_med = statistics.median(b["totalPrice"] for b in comp_bids)
                    for b in comp_bids:
                        if b is winner:
                            continue
                        if b["totalPrice"] > winner["totalPrice"]:
                            if b["totalPrice"] < all_med:
                                s4["current_above_winner_below_all_median"] += 1
                            other_med = statistics.median(x["totalPrice"] for x in comp_bids if x is not b)
                            if b["totalPrice"] < other_med:
                                s4["current_above_winner_below_peer_median_excl_self"] += 1

    # Assert EVERY Section 4 BE quota floor!
    q = contract["section4_counter_example_quotas"]
    pm = q["price_and_matching"]
    ra = q["response_and_availability"]
    cn = q["competition_and_no_winner"]
    check(s4["low_price_wins"] >= pm["low_price_wins_min"], f"low_price_wins {s4['low_price_wins']}")
    check(s4["low_price_loses"] >= pm["low_price_loses_min"], f"low_price_loses {s4['low_price_loses']}")
    check(s4["high_price_wins"] >= pm["high_price_wins_min"], f"high_price_wins {s4['high_price_wins']}")
    check(s4["high_match_wins"] >= pm["high_match_wins_min"], f"high_match_wins {s4['high_match_wins']}")
    check(s4["high_match_loses"] >= pm["high_match_loses_min"], f"high_match_loses {s4['high_match_loses']}")
    check(s4["current_above_winner_below_all_median"] >= pm["current_above_winner_below_peer_median_min"], f"above_win_below_all_med {s4['current_above_winner_below_all_median']}")
    check(s4["current_above_winner_below_peer_median_excl_self"] >= pm["current_above_winner_below_peer_median_min"], f"above_win_below_peer_med {s4['current_above_winner_below_peer_median_excl_self']}")
    check(s4["fast_response_wins"] >= ra["fast_response_wins_min"], f"fast_response_wins {s4['fast_response_wins']}")
    check(s4["fast_response_loses"] >= ra["fast_response_loses_min"], f"fast_response_loses {s4['fast_response_loses']}")
    check(s4["slow_response_wins"] >= ra["slow_response_wins_min"], f"slow_response_wins {s4['slow_response_wins']}")
    check(s4["unsubmitted_raw_rejected"] >= ra["unsubmitted_raw_rejected_min"], f"unsubmitted_raw_rejected {s4['unsubmitted_raw_rejected']}")
    check(s4["expired_before_award_strict"] >= ra["expired_before_award_min"], f"expired_before_award_strict {s4['expired_before_award_strict']}")
    check(s4["cancelled_by_hotel_before_award_strict"] >= ra["cancelled_by_hotel_before_award_min"], f"cancelled_by_hotel_before_award_strict {s4['cancelled_by_hotel_before_award_strict']}")
    check(s4["manual_bid_resubmit_option_replaced"] >= ra["manual_bid_resubmit_option_replaced_min"], f"manual_resubmit {s4['manual_bid_resubmit_option_replaced']}")
    check(s4["single_offer_wins"] >= cn["single_offer_wins_min"], f"single_offer_wins {s4['single_offer_wins']}")
    check(s4["single_offer_no_winner"] >= cn["single_offer_no_winner_min"], f"single_offer_no_winner {s4['single_offer_no_winner']}")
    check(s4["ended_request_zero_submitted_offers"] >= cn["ended_request_zero_submitted_offers_min"], f"ended_zero_sub {s4['ended_request_zero_submitted_offers']}")
    check(s4["no_match_requests"] >= cn["no_match_requests_min"], f"no_match_requests {s4['no_match_requests']}")
    check(s4["winner_not_cheapest_in_multi_offer"] >= cn["winner_not_cheapest_in_multi_offer_min"], f"winner_not_cheapest {s4['winner_not_cheapest_in_multi_offer']}")

    # 6. Check Holiday Win-Up vs Win-Down Cohorts & Trajectories
    month_hol_map = {
        (m["month"], "VN"): m["is_holiday_vn"] for m in contract["monthly_bid_targets"]["months"]
    }
    month_hol_map.update({
        (m["month"], "KR"): m["is_holiday_kr"] for m in contract["monthly_bid_targets"]["months"]
    })
    hotel_hol_stats: dict[str, dict[str, Any]] = {}
    hol_up_ok = 0
    hol_down_ok = 0
    for h_cfg in contract["hotels"]:
        hid = h_cfg["be_record"]["id"]
        cc = h_cfg["be_record"]["countryCode"]
        beh = h_cfg["generator_profile"]["holiday_win_behavior"]
        traj = h_cfg["generator_profile"]["trajectory"]
        hbids = [b for b in hotel_bids if b["hotelBranch"] == hid and b["respondAt"] is not None]
        hol_b = [b for b in hbids if month_hol_map[(b["createdAt"][:7], cc)]]
        norm_b = [b for b in hbids if not month_hol_map[(b["createdAt"][:7], cc)]]
        hol_wr = sum(1 for b in hol_b if b["bidStatus"] == "accepted") / max(1, len(hol_b))
        norm_wr = sum(1 for b in norm_b if b["bidStatus"] == "accepted") / max(1, len(norm_b))
        if beh == "holiday_win_up" and hol_wr > norm_wr:
            hol_up_ok += 1
        if beh == "holiday_win_down" and hol_wr < norm_wr:
            hol_down_ok += 1
        # Volume share in first 3 months vs last 3 months
        first3_share = sum(hm_counts[hid][m] / mc_counts[m][cc] for m in months_ordered[:3]) / 3.0
        last3_share = sum(hm_counts[hid][m] / mc_counts[m][cc] for m in months_ordered[-3:]) / 3.0
        hotel_hol_stats[hid] = {
            "trajectory": traj,
            "holiday_win_behavior": beh,
            "normal_accept_share": round(norm_wr, 4),
            "holiday_accept_share": round(hol_wr, 4),
            "first3_country_share": round(first3_share, 4),
            "last3_country_share": round(last3_share, 4),
        }
    check(hol_up_ok == 10, f"Expected 10/10 holiday_win_up hotels with hol>norm accept share, got {hol_up_ok}")
    check(hol_down_ok == 10, f"Expected 10/10 holiday_win_down hotels with hol<norm accept share, got {hol_down_ok}")

    # 7. Check Class A exact counts
    nc = class_a_registry["non_comparable_price_or_currency"]
    ma = class_a_registry["missing_or_conflicting_award_evidence"]
    tr = class_a_registry["ambiguous_submission_trap"]
    class_a_counts = {
        "historical_room_option": len(class_a_registry["historical_room_option"]),
        "non_comparable_price_or_currency": sum(len(v) for v in nc.values()),
        "non_comparable_breakdown": {k: len(v) for k, v in nc.items()},
        "missing_or_conflicting_award_evidence": sum(len(v) for v in ma.values()),
        "missing_or_conflicting_breakdown": {k: len(v) for k, v in ma.items()},
        "ambiguous_submission_trap": sum(len(v) for v in tr.values()),
        "ambiguous_submission_breakdown": {k: len(v) for k, v in tr.items()},
    }
    check(class_a_counts["historical_room_option"] == 24, "Class A historical_room_option != 24")
    check(class_a_counts["non_comparable_price_or_currency"] == 60, "Class A non_comparable != 60")
    check(class_a_counts["missing_or_conflicting_award_evidence"] == 35, "Class A missing/conflicting award != 35")
    check(class_a_counts["ambiguous_submission_trap"] == 30, "Class A ambiguous_submission_trap != 30")
    # Also confirm exact count of comparable==False on hotel_bids == 24
    ota_nc_actual = sum(
        1 for b in hotel_bids if b["pricingCompareOTAs"] is not None and b["pricingCompareOTAs"].get("comparable") is False
    )
    check(ota_nc_actual == 24, f"Expected exact 24 hotel_bids with pricingCompareOTAs.comparable==False, got {ota_nc_actual}")

    # 8. Check Class B exact reserved IDs
    expected_be_qt_ids = set()
    for c_spec in contract["intentional_quality_test_case_registry"]["class_b_isolated_quality_test_files"]["cases"]:
        if c_spec["classification"] == "INTENTIONAL_FAULT_BE":
            expected_be_qt_ids.update(c_spec["reserved_ids"])
    actual_be_qt_ids = {r["id"] for r in qt_customer_requests} | {b["id"] for b in qt_hotel_bids} | {k["id"] for k in qt_accommodation_bookings}
    check(actual_be_qt_ids == expected_be_qt_ids, f"Class B BE IDs mismatch: diff={actual_be_qt_ids ^ expected_be_qt_ids}")
    class_b_counts = {
        "unique_reserved_ids": len(actual_be_qt_ids),
        "qt_customer_requests_rows": len(qt_customer_requests),
        "qt_hotel_bids_rows": len(qt_hotel_bids),
        "qt_accommodation_bookings_rows": len(qt_accommodation_bookings),
        "total_rows": len(qt_customer_requests) + len(qt_hotel_bids) + len(qt_accommodation_bookings),
    }

    # 9. Distributions
    sub_count = sum(1 for b in hotel_bids if b["respondAt"] is not None)
    sub_share = sub_count / len(hotel_bids)
    check(0.75 <= sub_share <= 0.85, f"Submitted offer share {sub_share:.4f} outside [0.75, 0.85]")

    req_status_counts = Counter(r["requestStatus"] for r in customer_requests)
    req_status_shares = {k: round(v / len(customer_requests), 4) for k, v in sorted(req_status_counts.items())}
    bid_status_counts = Counter(b["bidStatus"] for b in hotel_bids)
    bkg_status_counts = Counter(k["bookingStatus"] for k in accommodation_bookings)
    bids_per_matched = Counter(len(bids_by_req_map[r["id"]]) for r in customer_requests if not r["isNoMatchedHotel"])
    room_count_dist = Counter(r["roomCount"] for r in customer_requests)
    auto_submitted = sum(1 for b in hotel_bids if b["respondAt"] is not None and b["isAutoBid"])
    manual_submitted = sum(1 for b in hotel_bids if b["respondAt"] is not None and not b["isAutoBid"])

    check(set(bid_status_counts.keys()) == {"pending", "waiting", "accepted", "rejected", "expired", "cancelledByHotel"}, f"Missing bidStatus values: {bid_status_counts.keys()}")
    check(set(bkg_status_counts.keys()) == {"CONFIRMED", "CANCELLED", "REFUNDED"}, f"Missing bookingStatus values: {bkg_status_counts.keys()}")
    check(set(bids_per_matched.keys()) == {1, 2, 3, 4}, f"Expected bids/matched request spanning 1..4, got {set(bids_per_matched.keys())}")

    return {
        "all_passed": len(errors) == 0,
        "errors": errors,
        "monthly_country_bid_counts": {k: dict(v) for k, v in sorted(mc_counts.items())},
        "hotel_month_bid_counts": {k: dict(sorted(v.items())) for k, v in sorted(hm_counts.items())},
        "distributions": {
            "submitted_offers": sub_count,
            "unsubmitted_opportunities": len(hotel_bids) - sub_count,
            "submitted_offer_share": round(sub_share, 4),
            "auto_submitted_offers": auto_submitted,
            "manual_submitted_offers": manual_submitted,
            "request_status_counts": dict(sorted(req_status_counts.items())),
            "request_status_shares": req_status_shares,
            "bid_status_counts": dict(sorted(bid_status_counts.items())),
            "booking_status_counts": dict(sorted(bkg_status_counts.items())),
            "bids_per_matched_request": {str(k): v for k, v in sorted(bids_per_matched.items())},
            "room_count_distribution": {str(k): v for k, v in sorted(room_count_dist.items())},
        },
        "class_a_counts": class_a_counts,
        "class_b_counts": class_b_counts,
        "section4_be_counter_examples": s4,
        "holiday_and_trajectory_summary": {
            "holiday_win_up_verified": f"{hol_up_ok}/10",
            "holiday_win_down_verified": f"{hol_down_ok}/10",
            "per_hotel": hotel_hol_stats,
        },
    }


if __name__ == "__main__":
    generate_be_dataset()
