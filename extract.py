import os
from pathlib import Path
def display(*args): pass
class NotebookProgress:
    def progress(self, *args, **kwargs): return self
    def empty(self): return self
    def caption(self, message): print(message)
class NotebookUI(NotebookProgress):
    session_state = {}
    def warning(self, message): print("WARNING:", message)
st = NotebookUI()
RENGY_IDENTIFIER = os.environ["RENGY_IDENTIFIER"].strip()
RENGY_PASSWORD = os.environ["RENGY_PASSWORD"]

import re

import hashlib

import html

import base64

from urllib.parse import quote

import time

import threading

import requests

from requests.adapters import HTTPAdapter

from urllib3.util.retry import Retry

from urllib.parse import urljoin

import pandas as pd

import numpy as np

from collections import OrderedDict

from concurrent.futures import ThreadPoolExecutor, as_completed

BASE_URL = "https://apiportal.rengy.in/api"

LOAN_URL = f"{BASE_URL}/loan"

LEAD_URL = f"{BASE_URL}/lead"

USERS_URL = f"{BASE_URL}/users"

LOAN_PAGE_LIMIT = 20000

MASTER_PAGE_LIMIT = 20000

REQUEST_TIMEOUT = 60

REQUEST_DELAY = 0.00

RENGY_LOGIN_URL = "https://apiportal.rengy.in/api/auth/login"

RENGY_USER_TYPE = "rengyStaff"

_AUTH_LOCK = threading.RLock()

_AUTH_STATE = {
    "access_token": "",
    "refresh_token": "",
}

def _normalize_token(value):
    token = str(value or "").strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    return token

def rengy_login(force=False):
    """
    Authenticate with the confirmed Rengy login API and keep the returned
    access/refresh tokens only in app memory.

    The password is read only from Streamlit Secrets.
    Tokens are never written to GitHub or a local file.
    """
    with _AUTH_LOCK:
        if _AUTH_STATE["access_token"] and not force:
            return _AUTH_STATE["access_token"]

        response = requests.post(
            RENGY_LOGIN_URL,
            json={
                "identifier": RENGY_IDENTIFIER,
                "password": RENGY_PASSWORD,
                "userType": RENGY_USER_TYPE,
            },
            headers={
                "Accept": "application/json, text/plain, */*",
                "Content-Type": "application/json",
                "Origin": "https://portal.rengy.in",
                "Referer": "https://portal.rengy.in/",
            },
            timeout=REQUEST_TIMEOUT,
        )

        try:
            payload = response.json()
        except Exception:
            payload = {}

        if not response.ok:
            message = ""
            if isinstance(payload, dict):
                message = str(
                    payload.get("message")
                    or payload.get("error")
                    or payload.get("detail")
                    or ""
                )[:300]

            raise PermissionError(
                "Rengy automatic login failed. "
                f"HTTP {response.status_code}"
                + (f" — {message}" if message else "")
            )

        data = payload.get("data", {}) if isinstance(payload, dict) else {}
        if not isinstance(data, dict):
            data = {}

        access_token = _normalize_token(data.get("accessToken"))
        refresh_token = _normalize_token(data.get("refreshToken"))

        if not access_token:
            raise PermissionError(
                "Rengy login returned HTTP 200 but data.accessToken was missing."
            )

        _AUTH_STATE["access_token"] = access_token
        _AUTH_STATE["refresh_token"] = refresh_token

        return access_token

def current_auth_headers(force_login=False):
    """
    Build request headers from the current automatically generated tokens.
    """
    token = rengy_login(force=force_login)

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json, text/plain, */*",
        "Origin": "https://portal.rengy.in",
        "Referer": "https://portal.rengy.in/",
    }

    refresh_token = _AUTH_STATE.get("refresh_token", "")
    if refresh_token:
        headers["x-refresh-token"] = refresh_token

    return headers

HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Origin": "https://portal.rengy.in",
    "Referer": "https://portal.rengy.in/",
}

def clean_text(value):
    """
    Convert values safely to clean strings.
    """

    if value is None:
        return ""

    try:
        if pd.isna(value):
            return ""
    except Exception:
        pass

    value = str(value).strip()

    if value.lower() in {
        "",
        "none",
        "null",
        "nan",
        "na",
        "n/a"
    }:
        return ""

    return value

def safe_dict(value):
    return value if isinstance(value, dict) else {}

def safe_list(value):
    return value if isinstance(value, list) else []

def first_nonblank(*values):
    """
    Return first genuinely populated value.
    """

    for value in values:

        if value is None:
            continue

        if isinstance(value, str):

            value = value.strip()

            if value:
                return value

            continue

        try:
            if pd.isna(value):
                continue
        except Exception:
            pass

        return value

    return ""

def numeric_or_blank(value):
    """
    Convert confirmed numeric fields to number.
    Unknown / invalid -> blank.
    """

    if value is None or value == "":
        return ""

    number = pd.to_numeric(
        value,
        errors="coerce"
    )

    if pd.isna(number):
        return ""

    number = float(number)

    if number.is_integer():
        return int(number)

    return number

def get_nested(data, path):
    """
    Example:
        get_nested(data, "rengyStaffOwnerId.fullName")
    """

    current = data

    for key in path.split("."):

        if not isinstance(current, dict):
            return None

        current = current.get(key)

    return current

def get_value(data, *paths):
    """
    Return first populated value from supplied paths.
    """

    for path in paths:

        value = get_nested(
            data,
            path
        )

        if value not in [
            None,
            "",
            [],
            {}
        ]:
            return value

    return None

def parse_date(value):

    if not value:
        return pd.NaT

    return pd.to_datetime(
        value,
        utc=True,
        errors="coerce"
    )

def format_date(value):

    dt = parse_date(value)

    if pd.isna(dt):
        return ""

    return (
        dt
        .tz_convert("Asia/Kolkata")
        .strftime("%d %b %Y")
    )

def format_datetime(value):

    dt = parse_date(value)

    if pd.isna(dt):
        return ""

    return (
        dt
        .tz_convert("Asia/Kolkata")
        .strftime("%d %b %Y %I:%M %p")
    )

_HTTP_SESSION = requests.Session()

def api_get(
    url,
    params=None,
    description="API request",
    session=None,
):
    """
    Shared GET helper.

    Keeps the existing authentication behavior, while also handling
    transient transport failures such as:
      - ChunkedEncodingError / IncompleteRead
      - ConnectionError
      - ReadTimeout / ConnectTimeout
      - temporary 429 / 5xx responses

    IMPORTANT:
      - No records are silently skipped.
      - The SAME request is retried.
      - 401/403 still triggers automatic Rengy re-login.
      - A real failure is raised after retries are exhausted.
    """
    client = session if session is not None else _HTTP_SESSION

    max_transport_attempts = 8
    auth_refreshed = False
    last_exc = None

    for attempt_no in range(1, max_transport_attempts + 1):

        try:
            headers = current_auth_headers(force_login=False)

            response = client.get(
                url,
                headers=headers,
                params=params,
                timeout=(15, REQUEST_TIMEOUT),
            )

            # Expired/invalid token -> refresh once, then retry same GET.
            if response.status_code in [401, 403] and not auth_refreshed:
                try:
                    headers = current_auth_headers(force_login=True)
                    auth_refreshed = True
                except Exception as exc:
                    raise PermissionError(
                        "Rengy access token expired and automatic re-login failed. "
                        f"{exc}"
                    ) from exc

                response = client.get(
                    url,
                    headers=headers,
                    params=params,
                    timeout=(15, REQUEST_TIMEOUT),
                )

            if response.status_code in [401, 403]:
                try:
                    message = response.json()
                    if isinstance(message, dict):
                        message = (
                            message.get("message")
                            or message.get("error")
                            or message.get("detail")
                            or "Unauthorized"
                        )
                    else:
                        message = "Unauthorized"
                except Exception:
                    message = "Unauthorized"

                raise PermissionError(
                    "Rengy API authentication failed even after automatic re-login. "
                    f"HTTP {response.status_code}: {str(message)[:300]}"
                )

            # Retry temporary upstream/server pressure responses.
            if response.status_code == 429 or 500 <= response.status_code <= 599:
                if attempt_no < max_transport_attempts:
                    wait_seconds = min(1.5 * (2 ** (attempt_no - 1)), 12.0)
                    print(
                        f"{description} | temporary HTTP {response.status_code} | "
                        f"retry {attempt_no}/{max_transport_attempts} "
                        f"after {wait_seconds:.2f}s"
                    )
                    time.sleep(wait_seconds)
                    continue

            if not response.ok:
                raise RuntimeError(
                    f"\n{description} failed\n"
                    f"URL: {response.url}\n"
                    f"Status: {response.status_code}\n"
                    f"Response: {response.text[:1000]}"
                )

            # Accessing .json() forces the full response body to be consumed.
            # ChunkedEncodingError can therefore occur here as well and is
            # caught by the requests exception handler below.
            try:
                return response.json()
            except requests.exceptions.ChunkedEncodingError:
                raise
            except Exception as exc:
                raise RuntimeError(
                    f"{description} returned non-JSON data.\n"
                    f"URL: {response.url}\n"
                    f"Response: {response.text[:1000]}"
                ) from exc

        except PermissionError:
            raise

        except (
            requests.exceptions.ChunkedEncodingError,
            requests.exceptions.ConnectionError,
            requests.exceptions.ReadTimeout,
            requests.exceptions.ConnectTimeout,
        ) as exc:
            last_exc = exc

            if attempt_no >= max_transport_attempts:
                break

            wait_seconds = min(1.5 * (2 ** (attempt_no - 1)), 12.0)

            print(
                f"{description} | transient connection problem "
                f"({type(exc).__name__}) | "
                f"retry {attempt_no}/{max_transport_attempts} "
                f"after {wait_seconds:.2f}s"
            )

            time.sleep(wait_seconds)

    raise RuntimeError(
        f"{description} could not be downloaded after "
        f"{max_transport_attempts} attempts. "
        "The upstream API/proxy closed the response before the complete "
        "payload arrived. No partial data was accepted."
    ) from last_exc

def find_record_list(
    payload,
    expected_keys=None
):

    expected_keys = expected_keys or [
        "data",
        "results",
        "records",
        "items",
        "loans",
        "leads",
        "users"
    ]

    if isinstance(payload, list):
        return payload

    if not isinstance(payload, dict):
        return []

    # Check expected keys first.
    for key in expected_keys:

        value = payload.get(key)

        if isinstance(value, list):
            return value

        if isinstance(value, dict):

            result = find_record_list(
                value,
                expected_keys
            )

            if result:
                return result

    # Check nested dictionaries.
    for value in payload.values():

        if isinstance(value, dict):

            result = find_record_list(
                value,
                expected_keys
            )

            if result:
                return result

    return []

def normalize_provider(name):

    name = clean_text(name)

    if not name:
        return ""

    upper = name.upper()

    if "ECOFY" in upper:
        return "ECOFY"

    if "SOLFIN" in upper:
        return "SOLFIN"

    if "FIBE" in upper:
        return "FIBE"

    if "BAJAJ" in upper:
        return "BAJAJ"

    if "NPS" in upper:
        return "NPS"

    if (
        "CREDIT FAIR" in upper
        or "CREDITFAIR" in upper
    ):
        return "CREDIT FAIR"

    if "CASH" in upper:
        return "CASH"

    if "HDFC" in upper:
        return "HDFC"

    if "IDFC" in upper:
        return "IDFC"

    if (
        "SBI" in upper
        or "STATE BANK" in upper
    ):
        return "SBI"

    return name

ROS_MAIN_STATUS = {
    0: "Documents Pending",
    1: "Documents Submitted",
    2: "Approved",
    3: "Close Lost",
    4: "Login Done",
    5: "Rejected",
}

ROS_SUB_STATUS = {
    "Approved": {
        0: "Full Approved",
        1: "Partial Approved (<100% LA)",
        2: "Risk Based Approved (>8.50% ROI)",
        3: "Disbursed",
        4: "E-NACH Pending",
        5: "NACH Done",
        6: "Co-Applicant Docs Pending",
        7: "Not Doable",
        8: "Pushed for Disbursal",
    },
    "Close Lost": {
        0: "Not Doable",
    },
    "Login Done": {
        0: "Bank Statement Pending",
        1: "E-NACH Pending",
        2: "Relook",
        3: "Not Doable",
    },
    "Rejected": {
        0: "Rejected",
        1: "Low CIBIL (>650)",
        2: "High DPD",
        3: "Overdue (CC/PL/BL/HL/AL/Others)",
        4: "Written Off (PL/BL/EL/Others)",
        5: "Written Off (HL/AL/GL/Others)",
        6: "Co-Applicant Rejected",
        7: "Relook",
        8: "Not Doable",
    },
}

def _numeric_code(value):
    """Return an integer ROS code when value is numeric, else None."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
        if number.is_integer():
            return int(number)
    except Exception:
        return None
    return None

def map_confirmed_main_status(value):
    """Decode loanMainStatus exactly like ROS, with a safe future-code fallback."""
    if value is None:
        return ""

    number = _numeric_code(value)
    if number is not None:
        return ROS_MAIN_STATUS.get(number, f"Unknown ROS Status ({number})")

    text = clean_text(value)
    return text

def map_ros_sub_status(main_status_value, sub_status_value):
    """Decode loanSubStatus using its ROS Current Status context."""
    if sub_status_value is None or sub_status_value == "":
        return "-"

    main_status = map_confirmed_main_status(main_status_value)
    sub_number = _numeric_code(sub_status_value)

    # ROS has no defined sub-status mapping for Documents Pending / Submitted.
    if sub_number is not None:
        status_map = ROS_SUB_STATUS.get(main_status)
        if status_map is None:
            return "-" if main_status in {"Documents Pending", "Documents Submitted"} else f"Unknown ROS Sub Status ({sub_number})"
        return status_map.get(sub_number, f"Unknown ROS Sub Status ({sub_number})")

    # Preserve an already-textual API value as-is.
    text = clean_text(sub_status_value)
    return text if text else "-"

LOAN_POPULATIONS = OrderedDict([
    (
        "Loan Request",
        "loanRequest"
    ),
    (
        "Loan Status",
        "loanStatus"
    ),
    (
        "Rejected Loan",
        "rejectedLoan"
    )
])

LOAN_EXTRACTION_WARNINGS = []

def fetch_loan_population(source_name, filter_status):
    """Fetch page-indexed loan records with bounded parallelism and ID auditing.

    The portal confirms skip is a PAGE NUMBER, not a row offset.
    Fetch page zero first to learn the server's effective page size.
    """
    import math
    records_by_id = OrderedDict()
    warnings = []
    requested_limit = 50

    def read_page(page):
        payload = api_get(
            LOAN_URL,
            params={"filterStatus": filter_status, "limit": requested_limit, "skip": page},
            description=f"{source_name} page {page + 1}",
            session=_get_worker_session(),
        )
        if not isinstance(payload, dict) or payload.get("success") is False:
            raise RuntimeError(f"{source_name} page {page}: invalid API response")
        batch = payload.get("data")
        if not isinstance(batch, list):
            raise RuntimeError(f"{source_name} page {page}: missing data array")
        return page, batch, payload.get("totalCount")

    first_page, first_batch, first_total = read_page(0)
    try:
        expected = int(first_total) if first_total is not None else None
    except (TypeError, ValueError):
        expected = None
    # Some APIs enforce a lower limit than requested. We must not assume
    # 50 records were returned when the server only gave us 10.
    effective_page_size = len(first_batch)
    if not effective_page_size:
        if expected:
            raise RuntimeError(f"{source_name}: empty first page but totalCount={expected}")
        return []

    def add_batch(page, batch):
        for item in batch:
            if not isinstance(item, dict) or not item.get("_id"):
                continue
            key = str(item["_id"])
            if key not in records_by_id:
                row = dict(item)
                row["_reportSource"] = source_name
                records_by_id[key] = row
        print(f"RAW PAGE | {source_name} | page={page} | returned={len(batch)} | "
              f"unique={len(records_by_id)}", flush=True)

    add_batch(0, first_batch)
    if expected is not None:
        page_count = math.ceil(expected / effective_page_size)
        if page_count > 1000:
            raise RuntimeError(f"{source_name}: unreasonable page count {page_count}")
        pages = range(1, page_count)
    else:
        # Without totalCount we cannot precompute pages; scan sequentially.
        pages = None

    if pages is not None:
        # Moderate concurrency speeds up loading without flooding the API.
        with ThreadPoolExecutor(max_workers=6) as pool:
            for page, batch, reported in pool.map(read_page, pages):
                add_batch(page, batch)
                if reported is not None and expected is not None:
                    try:
                        if int(reported) != expected:
                            warnings.append("API totalCount changed during extraction")
                    except (TypeError, ValueError):
                        pass
    else:
        for page in range(1, 1000):
            _, batch, _ = read_page(page)
            if not batch:
                break
            add_batch(page, batch)
            if len(batch) < effective_page_size:
                break

    actual = len(records_by_id)
    print(f"RAW EXTRACTION RESULT | {source_name} | actual_unique={actual} | "
          f"reported_total={expected} | page_size={effective_page_size}", flush=True)
    if expected is not None and actual != expected:
        warnings.append(f"actual unique {actual} differs from API totalCount {expected}")
    if warnings:
        LOAN_EXTRACTION_WARNINGS.append(f"{source_name}: " + "; ".join(dict.fromkeys(warnings)))
    return list(records_by_id.values())

def fetch_all_loan_records():

    all_rows = []

    # Three independent loan categories can be fetched simultaneously.
    with ThreadPoolExecutor(max_workers=3) as loan_pool:
        futures = {
            name: loan_pool.submit(fetch_loan_population, name, status)
            for name, status in LOAN_POPULATIONS.items()
        }
        for name in LOAN_POPULATIONS:
            all_rows.extend(futures[name].result())

    # ------------------------------------------
    # Deduplicate using INTERNAL loan _id.
    # ------------------------------------------

    combined = OrderedDict()

    for record in all_rows:

        internal_id = clean_text(
            record.get("_id")
        )

        if not internal_id:
            continue

        source = clean_text(
            record.get(
                "_reportSource"
            )
        )

        if internal_id not in combined:

            combined[
                internal_id
            ] = dict(record)

            combined[
                internal_id
            ][
                "_reportSources"
            ] = (
                [source]
                if source
                else []
            )

            if source == "Rejected Loan":
                combined[internal_id]["_rejectedLoanRecord"] = dict(record)

            # Keep the exact row returned by the Loan Status population.
            # This is the same population that powers the CRM Loan Status
            # table where "Disbursed At" is displayed.
            if source == "Loan Status":
                combined[
                    internal_id
                ][
                    "_loanStatusRecord"
                ] = dict(record)

        else:

            if (
                source
                and source not in
                combined[
                    internal_id
                ][
                    "_reportSources"
                ]
            ):

                combined[
                    internal_id
                ][
                    "_reportSources"
                ].append(source)

            # Preserve the rejected-list row for status and rejection evidence.
            if source == "Rejected Loan":
                combined[internal_id]["_rejectedLoanRecord"] = dict(record)
                # Retain latest rejected listing fields for a fallback if detail fails.
                for key, value in record.items():
                    if key not in {"_reportSource", "_reportSources", "_loanStatusRecord", "_rejectedLoanRecord"}:
                        combined[internal_id][key] = value

            # A loan can occur in more than one population. Do not lose
            # the Loan Status row just because Loan Request was seen first.
            if source == "Loan Status":
                combined[
                    internal_id
                ][
                    "_loanStatusRecord"
                ] = dict(record)

    result = list(
        combined.values()
    )

    # Reconciliation is based on population membership, not loanMainStatus,
    # because the same lead can have different lender applications.
    for population in LOAN_POPULATIONS:
        count = sum(population in r.get("_reportSources", []) for r in result)
        print(f"RECONCILIATION | {population}: {count:,} distinct loan IDs")

    print("\n" + "=" * 70)

    print(
        "TOTAL UNIQUE INTERNAL LOANS: "
        f"{len(result):,}"
    )

    print("=" * 70)

    return result

def fetch_user_master(user_type):

    print("\n" + "-" * 70)
    print(f"FETCHING USER MASTER: {user_type}")
    print("-" * 70)

    rows = []

    seen_ids = set()

    previous_page_ids = None

    skip = 0
    page_number = 1

    while True:

        params = {
            "userType": user_type,
            "limit": MASTER_PAGE_LIMIT,
            "skip": skip
        }

        payload = api_get(
            USERS_URL,
            params=params,
            description=(
                f"{user_type} users "
                f"page {page_number}"
            )
        )

        batch = find_record_list(
            payload,
            expected_keys=[
                "users",
                "vendors",
                "channelPartners",
                "data",
                "results",
                "records",
                "items"
            ]
        )

        print(
            f"{user_type} | "
            f"page={page_number} | "
            f"skip={skip} | "
            f"returned={len(batch)}"
        )

        if not batch:
            break

        current_page_ids = []

        new_records = 0

        for user in batch:

            if not isinstance(user, dict):
                continue

            internal_id = clean_text(
                get_value(
                    user,
                    "_id",
                    "id"
                )
            )

            if internal_id:

                current_page_ids.append(
                    internal_id
                )

                if internal_id in seen_ids:
                    continue

                seen_ids.add(
                    internal_id
                )

            rows.append(user)

            new_records += 1

        page_signature = tuple(
            current_page_ids
        )

        if (
            previous_page_ids is not None
            and page_signature
            and page_signature == previous_page_ids
        ):

            print(
                "Repeated user page detected. "
                "Stopping safely."
            )

            break

        previous_page_ids = page_signature

        if new_records == 0:
            break

        skip += len(batch)

        page_number += 1

    print(
        f"{user_type}: "
        f"{len(rows):,} users fetched"
    )

    return rows

def create_partner_master(
    records,
    entity_type
):

    master_rows = []

    for user in records:

        if not isinstance(user, dict):
            continue

        internal_id = clean_text(
            get_value(
                user,
                "_id",
                "id"
            )
        )

        user_code = clean_text(
            get_value(
                user,
                "userCode"
            )
        )

        # Main name.
        entity_name = clean_text(
            get_value(
                user,
                "fullName"
            )
        )

        # Confirmed relationship from the supplied
        # CP/vendor extraction structure:
        # rengyStaffOwnerId.fullName
        consultant_name = clean_text(
            get_value(
                user,
                "rengyStaffOwnerId.fullName"
            )
        )

        # Vendor/CP's own region. Never substitute the lead/customer region.
        partner_region = clean_text(
            first_nonblank(
                get_value(user, "region"),
                get_value(user, "region.name"),
                get_value(user, "assignedRegion"),
                get_value(user, "assignedRegion.name"),
                get_value(user, "regionName"),
            )
        )

        master_rows.append({
            "entityType": entity_type,
            "internalId": internal_id,
            "userCode": user_code,
            "entityName": entity_name,
            "consultantName": consultant_name,
            "partnerRegion": partner_region
        })

    return master_rows

# Confirm pagination against the API total; auto-detect overlapping pages.
LEAD_PAGE_SIZE = 100
LEAD_PAGE_AUDIT = []
def fetch_all_crm_leads():
    def page(skip):
        payload = api_get(f"{BASE_URL}/lead/", params={"userType":"rengyStaff","limit":LEAD_PAGE_SIZE,"skip":skip}, description=f"CRM leads skip={skip}")
        batch = find_record_list(payload, expected_keys=["data","leads","results","records","items"])
        total = payload.get("totalCount") if isinstance(payload,dict) else None
        return batch, int(total) if total is not None else None
    def ids(batch):
        result = [clean_text(get_value(x,"_id","id","leadCode")) for x in batch]
        if not all(result) or len(set(result)) != len(result):
            raise RuntimeError("Missing or duplicate lead IDs within API page")
        return set(result)
    first,total = page(0)
    if not first: raise RuntimeError("Empty Lead API")
    probe,_ = page(1)
    overlap = len(ids(first)&ids(probe))
    if not probe or overlap == 0: mode = "page"
    elif overlap == len(first)-1: mode = "offset"
    else: raise RuntimeError(f"Ambiguous pagination: overlap={overlap}; inspect API")
    print("Lead pagination:",mode,"API total:",total)
    rows=[]; seen=set(); skip=0
    for number in range(10000):
        batch,reported = (first,total) if number==0 else page(skip)
        if reported is not None and total is not None and reported != total: raise RuntimeError("Lead API total changed; rerun extraction")
        if not batch: break
        keys=ids(batch)
        if seen & keys: raise RuntimeError(f"Overlapping lead pages at skip={skip}")
        seen.update(keys); rows.extend(batch)
        LEAD_PAGE_AUDIT.append({"Page":number+1,"Skip":skip,"Rows":len(batch),"Cumulative":len(rows),"API Total":total,"Mode":mode})
        print("Lead page",number+1,"rows",len(batch),"cumulative",len(rows))
        if total is not None and len(rows)>=total: break
        skip += 1 if mode=="page" else len(batch)
    else: raise RuntimeError("Lead pagination safety limit reached")
    if total is not None and len(rows)!=total: raise RuntimeError(f"Lead count mismatch: {len(rows)} vs {total}")
    if total is None: print("WARNING: API total unavailable; completeness not independently verified")
    return rows

def build_master_indexes(master_rows):

    by_code = {}
    by_internal_id = {}

    for row in master_rows:

        code = clean_text(
            row.get("userCode")
        )

        internal_id = clean_text(
            row.get("internalId")
        )

        if code:

            by_code[
                code.casefold()
            ] = row

        if internal_id:

            by_internal_id[
                internal_id.casefold()
            ] = row

    return (
        by_code,
        by_internal_id
    )

def build_partner_lookup(
    crm_leads,
    cp_master,
    vendor_master
):

    (
        cp_by_code,
        cp_by_internal
    ) = build_master_indexes(
        cp_master
    )

    (
        vendor_by_code,
        vendor_by_internal
    ) = build_master_indexes(
        vendor_master
    )

    by_lead_code = {}
    by_internal_lead_id = {}

    for lead in crm_leads:

        if not isinstance(
            lead,
            dict
        ):
            continue

        # ------------------------------------------
        # Lead identity
        # ------------------------------------------

        lead_code = clean_text(
            get_value(
                lead,
                "leadCode"
            )
        )

        internal_lead_id = clean_text(
            get_value(
                lead,
                "_id",
                "id"
            )
        )

        source_type = clean_text(
            get_value(
                lead,
                "sourceType"
            )
        ).casefold()

        # ------------------------------------------
        # Confirmed relationship fields from
        # the supplied CP/vendor code.
        # ------------------------------------------

        partner_code = clean_text(
            get_value(
                lead,
                "partnerInfo.userCode"
            )
        )

        partner_internal_id = clean_text(
            get_value(
                lead,
                "partnerInfo._id"
            )
        )

        assigned_vendor_id = clean_text(
            get_value(
                lead,
                "assignedVendorId._id",
                "assignedVendorId"
            )
        )

        matched = None

        # ------------------------------------------
        # Vendor
        # ------------------------------------------

        if source_type == "vendor":

            if partner_code:

                matched = vendor_by_code.get(
                    partner_code.casefold()
                )

            if (
                matched is None
                and partner_internal_id
            ):

                matched = (
                    vendor_by_internal.get(
                        partner_internal_id.casefold()
                    )
                )

            if (
                matched is None
                and assigned_vendor_id
            ):

                matched = (
                    vendor_by_internal.get(
                        assigned_vendor_id.casefold()
                    )
                )

        # ------------------------------------------
        # Channel Partner
        # ------------------------------------------

        else:

            if partner_code:

                matched = cp_by_code.get(
                    partner_code.casefold()
                )

            if (
                matched is None
                and partner_internal_id
            ):

                matched = (
                    cp_by_internal.get(
                        partner_internal_id.casefold()
                    )
                )

            if (
                matched is None
                and assigned_vendor_id
            ):

                matched = (
                    cp_by_internal.get(
                        assigned_vendor_id.casefold()
                    )
                )

        # ------------------------------------------
        # Result
        # ------------------------------------------

        if matched is None:

            info = {
                "Vendor/Channel Partner Name": "",
                "Consultant Name": "",
                "Partner Region": ""
            }

        else:

            info = {
                "Vendor/Channel Partner Name":
                    clean_text(
                        matched.get(
                            "entityName"
                        )
                    ),

                "Consultant Name":
                    clean_text(
                        matched.get(
                            "consultantName"
                        )
                    ),

                "Partner Region":
                    clean_text(
                        matched.get(
                            "partnerRegion"
                        )
                    )
            }

        if lead_code:

            by_lead_code[
                lead_code.casefold()
            ] = info

        if internal_lead_id:

            by_internal_lead_id[
                internal_lead_id.casefold()
            ] = info

    return (
        by_lead_code,
        by_internal_lead_id
    )

loan_detail_cache = {}

def fetch_loan_detail(
    internal_loan_id
):

    internal_loan_id = clean_text(
        internal_loan_id
    )

    if not internal_loan_id:
        return {}

    if (
        internal_loan_id
        in loan_detail_cache
    ):
        return loan_detail_cache[
            internal_loan_id
        ]

    payload = api_get(
        f"{LOAN_URL}/{internal_loan_id}",
        description=(
            f"Loan detail "
            f"{internal_loan_id}"
        )
    )

    result = {}

    if isinstance(payload, dict):

        data = payload.get("data")

        if isinstance(data, dict):
            result = data
        else:
            result = payload

    loan_detail_cache[
        internal_loan_id
    ] = result

    if REQUEST_DELAY:
        time.sleep(
            REQUEST_DELAY
        )

    return result

lead_detail_cache = {}

def fetch_lead_detail(
    internal_lead_id
):

    internal_lead_id = clean_text(
        internal_lead_id
    )

    if not internal_lead_id:
        return {}

    if (
        internal_lead_id
        in lead_detail_cache
    ):
        return lead_detail_cache[
            internal_lead_id
        ]

    payload = api_get(
        f"{LEAD_URL}/{internal_lead_id}",
        description=(
            f"Lead detail "
            f"{internal_lead_id}"
        )
    )

    result = {}

    if isinstance(payload, dict):

        data = payload.get("data")

        if isinstance(data, dict):
            result = data
        else:
            result = payload

    lead_detail_cache[
        internal_lead_id
    ] = result

    if REQUEST_DELAY:
        time.sleep(
            REQUEST_DELAY
        )

    return result

def sorted_audit_logs(
    loan_data
):

    logs = safe_list(
        loan_data.get(
            "auditLogs"
        )
    )

    def sort_key(log):

        meta = safe_dict(
            log.get(
                "eventMeta"
            )
        )

        value = first_nonblank(
            meta.get(
                "eventDate"
            ),
            log.get(
                "createdAt"
            )
        )

        dt = parse_date(
            value
        )

        if pd.isna(dt):

            return pd.Timestamp(
                "1900-01-01",
                tz="UTC"
            )

        return dt

    return sorted(
        logs,
        key=sort_key
    )

def audit_event_datetime(
    log
):

    meta = safe_dict(
        log.get(
            "eventMeta"
        )
    )

    return first_nonblank(
        meta.get(
            "eventDate"
        ),
        log.get(
            "createdAt"
        )
    )

def audit_changed_keys(
    log
):

    snapshot = safe_dict(
        log.get(
            "snapShotDoc"
        )
    )

    changed = snapshot.get(
        "changedKeys",
        []
    )

    if not isinstance(
        changed,
        list
    ):
        return []

    return changed

def audit_old_snapshot(
    log
):

    snapshot = safe_dict(
        log.get(
            "snapShotDoc"
        )
    )

    return safe_dict(
        snapshot.get(
            "oldSnapShotDoc"
        )
    )

def audit_new_snapshot(
    log
):

    snapshot = safe_dict(
        log.get(
            "snapShotDoc"
        )
    )

    return safe_dict(
        snapshot.get(
            "newSnapShotDoc"
        )
    )

def stage_from_event(
    log
):

    meta = safe_dict(
        log.get(
            "eventMeta"
        )
    )

    new_snapshot = (
        audit_new_snapshot(log)
    )

    candidates = [
        meta.get(
            "loanMainStatusTo"
        ),
        new_snapshot.get(
            "loanMainStatus"
        )
    ]

    for candidate in candidates:

        mapped = (
            map_confirmed_main_status(
                candidate
            )
        )

        if mapped:
            return mapped

    # ------------------------------------------
    # Explicit textual audit descriptions
    # ------------------------------------------

    action = clean_text(
        log.get("action")
    )

    description = clean_text(
        log.get("description")
    )

    combined = (
        f"{action} {description}"
    ).lower()

    if "rejected" in combined:
        return "Rejected"

    if "approved" in combined:
        return "Approved"

    if "login done" in combined:
        return "Login Done"

    if "documents submitted" in combined:
        return "Documents Submitted"

    return ""

def substage_from_event(
    log
):

    changed_keys = audit_changed_keys(log)
    new_snapshot = audit_new_snapshot(log)

    if "loanSubStatus" not in changed_keys:
        return ""

    sub_value = new_snapshot.get("loanSubStatus")
    main_value = new_snapshot.get("loanMainStatus")

    # Decode numeric audit values using the same status-dependent ROS mapping.
    mapped = map_ros_sub_status(main_value, sub_value)
    if mapped and mapped != "-":
        return mapped

    return ""

def rejection_remark_from_event(
    log
):

    if stage_from_event(log) != "Rejected":
        return ""

    meta = safe_dict(
        log.get(
            "eventMeta"
        )
    )

    new_snapshot = (
        audit_new_snapshot(log)
    )

    candidates = [
        meta.get(
            "loanRejectedReason"
        ),
        meta.get(
            "rejectionReason"
        ),
        new_snapshot.get(
            "loanRejectedReason"
        ),
        new_snapshot.get(
            "rejectionReason"
        ),
        new_snapshot.get(
            "loanComments"
        )
    ]

    for candidate in candidates:

        text = clean_text(
            candidate
        )

        if text:
            return text

    # Description only for an actual
    # explicit rejection event.
    return clean_text(
        log.get(
            "description"
        )
    )

def reconstruct_attempts(
    loan_data
):

    logs = sorted_audit_logs(
        loan_data
    )

    attempts = []

    current_attempt = None

    for log in logs:

        changed_keys = (
            audit_changed_keys(log)
        )

        old_snapshot = (
            audit_old_snapshot(log)
        )

        new_snapshot = (
            audit_new_snapshot(log)
        )

        # ------------------------------------------
        # New attempt ONLY when provider is
        # explicitly changed/assigned.
        # ------------------------------------------

        if (
            "loanProviderName"
            in changed_keys
        ):

            old_provider = (
                normalize_provider(
                    old_snapshot.get(
                        "loanProviderName"
                    )
                )
            )

            new_provider = (
                normalize_provider(
                    new_snapshot.get(
                        "loanProviderName"
                    )
                )
            )

            if (
                new_provider
                and
                new_provider != old_provider
            ):

                if (
                    current_attempt
                    is not None
                ):
                    attempts.append(
                        current_attempt
                    )

                current_attempt = {
                    "date": format_date(
                        audit_event_datetime(
                            log
                        )
                    ),
                    "provider": new_provider,
                    "stage": "",
                    "substage": "",
                    "remark": ""
                }

        # ------------------------------------------
        # Update only current attempt.
        # ------------------------------------------

        if current_attempt is None:
            continue

        stage = stage_from_event(
            log
        )

        if stage:

            current_attempt[
                "stage"
            ] = stage

        substage = (
            substage_from_event(
                log
            )
        )

        if substage:

            current_attempt[
                "substage"
            ] = substage

        rejection_remark = (
            rejection_remark_from_event(
                log
            )
        )

        if rejection_remark:

            current_attempt[
                "remark"
            ] = rejection_remark

    if (
        current_attempt
        is not None
    ):

        attempts.append(
            current_attempt
        )

    return attempts

def get_requested_date(
    loan_data
):

    logs = sorted_audit_logs(
        loan_data
    )

    for log in logs:

        meta = safe_dict(
            log.get(
                "eventMeta"
            )
        )

        event_type = clean_text(
            meta.get(
                "eventType"
            )
        ).lower()

        action = clean_text(
            log.get(
                "action"
            )
        ).lower()

        if (
            event_type == "loan_created"
            or action == "loan_created"
            or "loan created" in action
        ):

            return format_date(
                audit_event_datetime(
                    log
                )
            )

    # Existing fallback.
    return format_date(
        loan_data.get(
            "createdAt"
        )
    )

def get_login_done_on(
    loan_data
):

    # Confirmed root field.
    root_value = clean_text(
        loan_data.get(
            "loginDoneAt"
        )
    )

    if root_value:

        return format_datetime(
            root_value
        )

    # Confirmed audit eventMeta fallback.
    for log in sorted_audit_logs(
        loan_data
    ):

        meta = safe_dict(
            log.get(
                "eventMeta"
            )
        )

        value = clean_text(
            meta.get(
                "loginDoneAt"
            )
        )

        if value:

            return format_datetime(
                value
            )

    return ""

def get_disbursed_at(
    list_record,
    loan_data
):
    """
    DISBURSED AT — CRM LOAN STATUS DATE FIRST

    Final source priority:

    1. Loan Status population/list row:
         disbursedAt
         firstDisbursedAt

       This is the population behind the CRM Loan Status table where
       "Disbursed At" is displayed.

    2. Individual /loan/{id} detail:
         firstDisbursedAt

    3. Exact audit fallback:
       timestamp of the event where loanSubStatus changes to Disbursed.

    Explicitly NOT used:
         secondDisbursedAt

    If none of the confirmed sources contains a date, return blank.
    """

    # --------------------------------------------------------
    # A. PRIMARY — exact Loan Status population row
    # --------------------------------------------------------
    loan_status_record = safe_dict(
        list_record.get(
            "_loanStatusRecord"
        )
    )

    # If this record itself came from Loan Status, it is also valid
    # even if it predates the _loanStatusRecord preservation change.
    report_sources = list_record.get(
        "_reportSources",
        []
    )

    if not isinstance(report_sources, list):
        report_sources = []

    if (
        not loan_status_record
        and (
            clean_text(
                list_record.get(
                    "_reportSource"
                )
            ) == "Loan Status"
            or "Loan Status" in report_sources
        )
    ):
        loan_status_record = safe_dict(
            list_record
        )

    # The CRM/list payload may expose the display date as either
    # disbursedAt or firstDisbursedAt depending on response shape.
    list_disbursed = clean_text(
        first_nonblank(
            get_value(
                loan_status_record,
                "disbursedAt"
            ),
            get_value(
                loan_status_record,
                "firstDisbursedAt"
            )
        )
    )

    if list_disbursed:
        return format_datetime(
            list_disbursed
        )

    # --------------------------------------------------------
    # B. FALLBACK — individual loan detail first tranche
    # --------------------------------------------------------
    first = clean_text(
        loan_data.get(
            "firstDisbursedAt"
        )
    )

    if first:
        return format_datetime(
            first
        )

    # --------------------------------------------------------
    # C. FINAL FALLBACK — exact substatus -> Disbursed transition
    # --------------------------------------------------------
    for log in sorted_audit_logs(
        loan_data
    ):

        changed_keys = audit_changed_keys(
            log
        )

        if "loanSubStatus" not in changed_keys:
            continue

        new_snapshot = audit_new_snapshot(
            log
        )

        new_substatus = clean_text(
            new_snapshot.get(
                "loanSubStatus"
            )
        )

        # Prefer an explicit textual transition.
        if new_substatus.casefold() == "disbursed":
            event_dt = audit_event_datetime(
                log
            )

            if event_dt:
                return format_datetime(
                    event_dt
                )

        # Some audit rows describe the transition textually even when
        # the snapshot value is not human-readable.
        description = clean_text(
            log.get(
                "description"
            )
        ).casefold()

        if "disbursed" in description:
            event_dt = audit_event_datetime(
                log
            )

            if event_dt:
                return format_datetime(
                    event_dt
                )

    return ""

def get_status_event_date(loan_data, target_status):
    """
    Returns the latest confirmed audit timestamp for the requested
    main-status transition. Used only for completed outcomes such as
    Approved / Rejected.

    We deliberately do not invent an approval/rejection date from
    unrelated fields.
    """
    target = clean_text(target_status)

    if target not in {"Approved", "Rejected"}:
        return ""

    matched_dt = None

    for log in sorted_audit_logs(loan_data):
        if stage_from_event(log) != target:
            continue

        event_dt = audit_event_datetime(log)

        if event_dt:
            matched_dt = event_dt

    return format_datetime(matched_dt) if matched_dt else ""

def get_current_status(
    loan_data
):

    root_status = (
        map_confirmed_main_status(
            loan_data.get(
                "loanMainStatus"
            )
        )
    )

    if root_status:
        return root_status

    # Explicit audit fallback.
    for log in reversed(
        sorted_audit_logs(
            loan_data
        )
    ):

        stage = stage_from_event(
            log
        )

        if stage:
            return stage

    return ""

def get_current_substage(
    loan_data
):

    # ROS derives Loan Sub Stage from BOTH loanMainStatus and loanSubStatus.
    # This is the same logic used by the ROS frontend NS(e, t) function.
    if "loanSubStatus" in loan_data:
        return map_ros_sub_status(
            loan_data.get("loanMainStatus"),
            loan_data.get("loanSubStatus"),
        )

    # Audit fallback only when the root field is genuinely absent.
    for log in reversed(sorted_audit_logs(loan_data)):
        substage = substage_from_event(log)
        if substage:
            return substage

    return "-"

def get_partner_info(
    lead_code,
    internal_lead_id,
    partner_by_lead_code,
    partner_by_internal_lead_id
):

    lead_code = clean_text(
        lead_code
    )

    internal_lead_id = clean_text(
        internal_lead_id
    )

    if lead_code:

        result = (
            partner_by_lead_code.get(
                lead_code.casefold()
            )
        )

        if result:
            return result

    if internal_lead_id:

        result = (
            partner_by_internal_lead_id.get(
                internal_lead_id.casefold()
            )
        )

        if result:
            return result

    return {
        "Vendor/Channel Partner Name": "",
        "Consultant Name": ""
    }

def build_report_row(
    list_record,
    loan_data,
    partner_by_lead_code,
    partner_by_internal_lead_id
):

    # ------------------------------------------
    # Embedded lead
    # ------------------------------------------

    embedded_lead = safe_dict(
        loan_data.get(
            "leadDetails"
        )
    )

    internal_lead_id = clean_text(
        loan_data.get(
            "leadId"
        )
    )

    # ------------------------------------------
    # Full lead detail
    # ------------------------------------------

    lead_detail = {}

    if internal_lead_id:

        try:

            lead_detail = (
                fetch_lead_detail(
                    internal_lead_id
                )
            )

        except Exception as exc:

            print(
                "  Lead detail failed "
                f"{internal_lead_id}: "
                f"{exc}"
            )

    # ------------------------------------------
    # Lead ID
    # ------------------------------------------

    lead_id = clean_text(
        first_nonblank(
            lead_detail.get(
                "leadCode"
            ),
            embedded_lead.get(
                "leadCode"
            )
        )
    )

    # ------------------------------------------
    # Lead name
    # ------------------------------------------

    lead_name = clean_text(
        first_nonblank(
            lead_detail.get(
                "fullName"
            ),
            embedded_lead.get(
                "fullName"
            )
        )
    )

    # ------------------------------------------
    # Region
    # ------------------------------------------

    region = clean_text(
        first_nonblank(
            lead_detail.get(
                "region"
            ),
            embedded_lead.get(
                "region"
            )
        )
    )

    # ------------------------------------------
    # District
    # ------------------------------------------

    lead_district = clean_text(
        first_nonblank(
            lead_detail.get(
                "district"
            ),
            embedded_lead.get(
                "district"
            )
        )
    )

    # ------------------------------------------
    # Comments
    # ------------------------------------------

    comments = clean_text(
        first_nonblank(
            lead_detail.get(
                "leadComments"
            ),
            embedded_lead.get(
                "leadComments"
            ),
            loan_data.get(
                "loanComments"
            )
        )
    )

    # ------------------------------------------
    # Vendor / CP + Consultant
    # ------------------------------------------

    partner_info = get_partner_info(
        lead_code=lead_id,
        internal_lead_id=internal_lead_id,
        partner_by_lead_code=(
            partner_by_lead_code
        ),
        partner_by_internal_lead_id=(
            partner_by_internal_lead_id
        )
    )

    vendor_cp_name = clean_text(
        partner_info.get(
            "Vendor/Channel Partner Name"
        )
    )

    consultant_name = clean_text(
        partner_info.get(
            "Consultant Name"
        )
    )

    partner_region = clean_text(
        partner_info.get(
            "Partner Region"
        )
    )

    # ------------------------------------------
    # Pricing
    # ------------------------------------------

    pricing = safe_dict(
        loan_data.get(
            "pricing"
        )
    )

    project_value = numeric_or_blank(
        first_nonblank(
            pricing.get(
                "projectValue"
            ),
            loan_data.get(
                "totalProjectValue"
            )
        )
    )

    dynamic_pricing = (
        numeric_or_blank(
            pricing.get(
                "dynamicPriceAmount"
            )
        )
    )

    # ------------------------------------------
    # Current lender
    # ------------------------------------------

    bank_nbfc = (
        normalize_provider(
            loan_data.get(
                "loanProviderName"
            )
        )
    )

    # ------------------------------------------
    # NPS bank information
    # ------------------------------------------

    nps_info = safe_dict(
        loan_data.get(
            "npsBankInfo"
        )
    )

    bank_name = clean_text(
        nps_info.get(
            "npsBankName"
        )
    )

    ifsc_code = clean_text(
        nps_info.get(
            "npsIfscCode"
        )
    )

    branch = clean_text(
        nps_info.get(
            "npsBranch"
        )
    )

    nps_comments = clean_text(
        nps_info.get(
            "npsComments"
        )
    )

    if (
        not comments
        and nps_comments
    ):
        comments = nps_comments

    # ------------------------------------------
    # Loan values
    # ------------------------------------------

    approved_amount = (
        numeric_or_blank(
            loan_data.get(
                "totalApprovedAmount"
            )
        )
    )

    disbursed_amount = (
        numeric_or_blank(
            loan_data.get(
                "totalDisbursedAmount"
            )
        )
    )

    credit_officer = clean_text(
        loan_data.get(
            "creditOfficerName"
        )
    )

    fintech_id = clean_text(
        loan_data.get(
            "fintechId"
        )
    )

    # ------------------------------------------
    # Confirmed financial mappings
    # ------------------------------------------

    subvention_amount = (
        numeric_or_blank(
            loan_data.get(
                "subventionAmount"
            )
        )
    )

    subvention_paid_by = clean_text(
        loan_data.get(
            "subventionAmountHandledBy"
        )
    )

    additional_charges = (
        numeric_or_blank(
            loan_data.get(
                "additionalDocChargesPaid"
            )
        )
    )

    add_charges_paid_by = clean_text(
        loan_data.get(
            "additionalDocChargesHandledBy"
        )
    )

    roi = numeric_or_blank(
        loan_data.get(
            "roiPercent"
        )
    )

    pf = numeric_or_blank(
        loan_data.get(
            "processingFeePercent"
        )
    )

    tenure = numeric_or_blank(
        loan_data.get(
            "tenureMonths"
        )
    )

    advance_emi_count = (
        numeric_or_blank(
            loan_data.get(
                "advanceEmiCount"
            )
        )
    )

    advance_emi_amount = (
        numeric_or_blank(
            loan_data.get(
                "advanceEmiAmount"
            )
        )
    )

    emi_paid_by = clean_text(
        loan_data.get(
            "advanceEmiAmountHandledBy"
        )
    )

    customer_paying_emi = (
        numeric_or_blank(
            loan_data.get(
                "customerPayingEmi"
            )
        )
    )

    loan_pending_amount = (
        numeric_or_blank(
            loan_data.get(
                "loanBalanceAmount"
            )
        )
    )

    # ------------------------------------------
    # NOT CONFIRMED.
    #
    # Do not manufacture these values.
    # ------------------------------------------

    emi_amount = ""
    total_advance_emi = ""

    # ------------------------------------------
    # Dates / statuses
    # ------------------------------------------

    requested_date = (
        get_requested_date(
            loan_data
        )
    )

    login_done_on = (
        get_login_done_on(
            loan_data
        )
    )

    disbursed_at = (
        get_disbursed_at(
            list_record,
            loan_data
        )
    )

    # ------------------------------------------------------
    # ROS CURRENT STATUS / LOAN SUB STAGE
    # ------------------------------------------------------
    # IMPORTANT: These two display fields come DIRECTLY from the
    # /loan listing record used by the ROS Loan Status screen.
    # Do not use /loan/{id} detail values for these columns.
    #
    # When the same loan appears in multiple report populations,
    # prefer the exact Loan Status population row retained during
    # deduplication. Otherwise use the listing row itself.
    ros_status_record = list_record.get("_rejectedLoanRecord")
    if not isinstance(ros_status_record, dict):
        ros_status_record = list_record.get("_loanStatusRecord")
    if not isinstance(ros_status_record, dict):
        ros_status_record = list_record

    raw_main_status = ros_status_record.get("loanMainStatus")
    raw_sub_status = ros_status_record.get("loanSubStatus")

    current_status = map_confirmed_main_status(raw_main_status)
    loan_sub_stage = map_ros_sub_status(raw_main_status, raw_sub_status)

    status_event_date = (
        get_status_event_date(
            loan_data,
            current_status
        )
    )

    # ------------------------------------------
    # Source population(s)
    # ------------------------------------------

    sources = list_record.get(
        "_reportSources",
        []
    )

    if not isinstance(
        sources,
        list
    ):
        sources = []

    if not sources:

        source_value = clean_text(
            list_record.get(
                "_reportSource"
            )
        )

        if source_value:
            sources = [
                source_value
            ]

    source = " | ".join(
        [
            clean_text(x)
            for x in sources
            if clean_text(x)
        ]
    )

    # ------------------------------------------
    # Attempts
    # ------------------------------------------

    attempts = reconstruct_attempts(
        loan_data
    )

    login_attempts = len(
        attempts
    )

    # ------------------------------------------
    # Output row
    # ------------------------------------------

    row = OrderedDict()

    row["LEAD ID"] = lead_id

    # NEW COLUMNS
    row[
        "Vendor/Channel Partner Name"
    ] = vendor_cp_name

    row[
        "Consultant Name"
    ] = consultant_name

    row["Lead Name"] = lead_name

    row["Region"] = region
    row["Partner Region"] = partner_region

    row[
        "Requested Date"
    ] = requested_date

    row[
        "Project Value"
    ] = project_value

    row[
        "Bank/NBFC"
    ] = bank_nbfc

    row[
        "Credit Officer"
    ] = credit_officer

    row[
        "Fintech ID"
    ] = fintech_id

    row[
        "Bank Name"
    ] = bank_name

    row[
        "IFSC Code"
    ] = ifsc_code

    row[
        "Branch"
    ] = branch

    row[
        "Comments"
    ] = comments

    row[
        "Dynamic Pricing"
    ] = dynamic_pricing

    row[
        "Approved Amount"
    ] = approved_amount

    row[
        "Lead District"
    ] = lead_district

    row[
        "Disbursed Amount"
    ] = disbursed_amount

    row[
        "Login Done On"
    ] = login_done_on

    row[
        "Disbursed At"
    ] = disbursed_at

    row[
        "Current Status"
    ] = current_status

    row[
        "Status Event Date"
    ] = status_event_date

    row[
        "Loan Sub Stage"
    ] = loan_sub_stage

    row[
        "Subvention Amount"
    ] = subvention_amount

    row[
        "Subvention Paid By"
    ] = subvention_paid_by

    row[
        "Additional Charges"
    ] = additional_charges

    row[
        "Add Charges Paid By"
    ] = add_charges_paid_by

    row["ROI"] = roi

    row["PF"] = pf

    row[
        "Tenure"
    ] = tenure

    row[
        "Advance EMI Count"
    ] = advance_emi_count

    row[
        "Advance EMI Amount"
    ] = advance_emi_amount

    row[
        "EMI Amount"
    ] = emi_amount

    row[
        "EMI Paid By"
    ] = emi_paid_by

    row[
        "Total Advance EMI"
    ] = total_advance_emi

    row[
        "Customer Paying EMI"
    ] = customer_paying_emi

    row[
        "Loan Pending Amount"
    ] = loan_pending_amount

    row[
        "Source"
    ] = source

    row[
        "Login Attempts"
    ] = login_attempts

    # ------------------------------------------
    # Horizontal attempt columns
    # ------------------------------------------

    ordinal_names = {
        1: "1st",
        2: "2nd",
        3: "3rd",
        4: "4th",
        5: "5th"
    }

    # Keep at least six groups, matching the requested master export.
    output_attempt_count = max(
        6,
        len(attempts)
    )

    for attempt_number in range(
        1,
        output_attempt_count + 1
    ):

        suffix = ordinal_names.get(
            attempt_number,
            f"{attempt_number}th"
        )

        if (
            attempt_number
            <= len(attempts)
        ):

            attempt = attempts[
                attempt_number - 1
            ]

            row[
                f"{suffix} Date"
            ] = clean_text(
                attempt.get(
                    "date"
                )
            )

            row[
                f"{suffix} Provider"
            ] = clean_text(
                attempt.get(
                    "provider"
                )
            )

            row[
                f"{suffix} Stage"
            ] = clean_text(
                attempt.get(
                    "stage"
                )
            )

            row[
                f"{suffix} Substage"
            ] = clean_text(
                attempt.get(
                    "substage"
                )
            )

            row[
                f"{suffix} Remark"
            ] = clean_text(
                attempt.get(
                    "remark"
                )
            )

        else:

            row[
                f"{suffix} Date"
            ] = ""

            row[
                f"{suffix} Provider"
            ] = ""

            row[
                f"{suffix} Stage"
            ] = ""

            row[
                f"{suffix} Substage"
            ] = ""

            row[
                f"{suffix} Remark"
            ] = ""

    return row

MAX_DETAIL_WORKERS = 32

_thread_local = threading.local()

def _build_worker_session():
    retry = Retry(
        total=5,
        connect=5,
        read=5,
        status=5,
        backoff_factor=0.35,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=frozenset(["GET"]),
        raise_on_status=False,
        respect_retry_after_header=True,
    )

    adapter = HTTPAdapter(
        max_retries=retry,
        pool_connections=MAX_DETAIL_WORKERS,
        pool_maxsize=MAX_DETAIL_WORKERS * 2,
    )

    session = requests.Session()
    session.headers.update(HEADERS)
    session.mount("https://", adapter)
    session.mount("http://", adapter)

    return session

def _get_worker_session():
    session = getattr(_thread_local, "session", None)

    if session is None:
        session = _build_worker_session()
        _thread_local.session = session

    return session

def _extract_payload_dict(payload):
    if not isinstance(payload, dict):
        return {}

    data = payload.get("data")

    if isinstance(data, dict):
        return data

    return payload

def _cached_loan_detail(internal_loan_id, extraction_version="ros_listing_status_v3"):
    """
    Cache ONE loan detail independently.

    This is important because rebuilding the master dataframe no longer
    means downloading every unchanged loan detail again.
    """
    internal_loan_id = clean_text(internal_loan_id)

    if not internal_loan_id:
        return {}

    session = _get_worker_session()

    payload = api_get(
        f"{LOAN_URL}/{internal_loan_id}",
        description=f"Loan detail {internal_loan_id}",
        session=session,
    )

    return _extract_payload_dict(payload)

def _cached_lead_detail(internal_lead_id):
    internal_lead_id = clean_text(internal_lead_id)

    if not internal_lead_id:
        return {}

    session = _get_worker_session()

    payload = api_get(
        f"{LEAD_URL}/{internal_lead_id}",
        description=f"Lead detail {internal_lead_id}",
        session=session,
    )

    return _extract_payload_dict(payload)

def fetch_one_loan_detail_fast(internal_loan_id):
    internal_loan_id = clean_text(internal_loan_id)

    if not internal_loan_id:
        return internal_loan_id, {}

    return (
        internal_loan_id,
        _cached_loan_detail(internal_loan_id),
    )

def fetch_one_lead_detail_fast(internal_lead_id):
    internal_lead_id = clean_text(internal_lead_id)

    if not internal_lead_id:
        return internal_lead_id, {}

    return (
        internal_lead_id,
        _cached_lead_detail(internal_lead_id),
    )

def fetch_many_details(
    ids,
    worker,
    label,
    max_workers=MAX_DETAIL_WORKERS,
):
    """
    Fetch unique IDs concurrently.

    Correctness rule:
    A failed request is NEVER silently converted into a valid empty row.
    Failed concurrent requests are retried once more in a conservative
    sequential recovery pass.
    """
    unique_ids = list(
        dict.fromkeys(
            clean_text(x)
            for x in ids
            if clean_text(x)
        )
    )

    if not unique_ids:
        return {}

    results = {}
    failed_ids = []
    total = len(unique_ids)

    progress = st.progress(0, text=label)
    status = st.empty()

    with ThreadPoolExecutor(
        max_workers=min(max_workers, total)
    ) as executor:

        futures = {
            executor.submit(worker, item_id): item_id
            for item_id in unique_ids
        }

        completed = 0

        for future in as_completed(futures):
            item_id = futures[future]

            try:
                returned_id, detail = future.result()

                if isinstance(detail, dict) and detail:
                    results[returned_id] = detail
                else:
                    failed_ids.append(item_id)

            except Exception:
                failed_ids.append(item_id)

            completed += 1

            # Updating Streamlit itself is surprisingly expensive.
            # Repaint only every 100 completions.
            if (
                completed == 1
                or completed % 100 == 0
                or completed == total
            ):
                progress.progress(
                    completed / total,
                    text=label,
                )
                status.caption(
                    f"{completed:,} / {total:,}"
                )

    # Final correctness recovery.
    if failed_ids:
        status.caption(
            f"Recovering {len(failed_ids):,} API records..."
        )

        still_failed = []

        for position, item_id in enumerate(
            failed_ids,
            start=1,
        ):
            try:
                returned_id, detail = worker(item_id)

                if isinstance(detail, dict) and detail:
                    results[returned_id] = detail
                else:
                    still_failed.append(item_id)

            except Exception:
                still_failed.append(item_id)

            if position % 25 == 0:
                time.sleep(0.20)

        if still_failed:
            st.warning(
                f"{len(still_failed):,} API detail records could not be "
                "loaded after retry/recovery. Listing-response fallback "
                "will be used where possible; detail-only fields may be unavailable."
            )

    progress.empty()
    status.empty()

    return results

def build_credit_master_optimized(
    loan_list_records,
    partner_by_lead_code,
    partner_by_internal_lead_id,
):
    """
    Optimized master builder.

    Old behavior:
        loan 1 detail -> lead 1 detail -> loan 2 detail -> lead 2 detail...

    New behavior:
        1. fetch all loan details concurrently
        2. discover unique lead IDs
        3. fetch all required lead details concurrently
        4. populate the existing caches
        5. run the SAME build_report_row() business logic locally

    This preserves the original report-row rules while removing the
    sequential network wait from the processing loop.
    """

    loan_ids = [
        clean_text(record.get("_id"))
        for record in loan_list_records
        if clean_text(record.get("_id"))
    ]

    # -------- Phase 1: loan details --------
    all_loan_details = fetch_many_details(
        loan_ids,
        fetch_one_loan_detail_fast,
        "Fetching required loan details...",
    )

    # Populate the existing cache used by build_report_row().
    loan_detail_cache.clear()
    loan_detail_cache.update(all_loan_details)

    # -------- Phase 2: unique lead details --------
    lead_ids = []

    for loan_data in all_loan_details.values():
        if not isinstance(loan_data, dict):
            continue

        internal_lead_id = clean_text(
            loan_data.get("leadId")
        )

        if internal_lead_id:
            lead_ids.append(internal_lead_id)

    # PERFORMANCE FIX:
    # CRM leads were already fetched in bulk before this function.
    # Their records are injected into lead_detail_cache by load_credit_data().
    # Only lead IDs genuinely missing from that bulk master are fetched here.
    missing_lead_ids = [
        lead_id
        for lead_id in dict.fromkeys(lead_ids)
        if lead_id not in lead_detail_cache
    ]

    if missing_lead_ids:
        missing_lead_details = fetch_many_details(
            missing_lead_ids,
            fetch_one_lead_detail_fast,
            "Fetching only missing lead details...",
        )
        lead_detail_cache.update(missing_lead_details)

    # -------- Phase 3: local CPU processing only --------
    report_rows = []
    total = len(loan_list_records)

    progress = st.progress(
        0,
        text="Building credit master database...",
    )

    for index, list_record in enumerate(
        loan_list_records,
        start=1,
    ):
        internal_loan_id = clean_text(
            list_record.get("_id")
        )

        loan_data = all_loan_details.get(
            internal_loan_id,
            {},
        )

        # The listing API already contains valid loan data. Do not discard
        # the loan merely because the separate detail endpoint failed.
        used_listing_fallback = not bool(loan_data)
        if used_listing_fallback:
            loan_data = dict(list_record)
            st.session_state.setdefault("_credit_detail_fallback_ids", []).append(internal_loan_id)
        try:
            built_row = build_report_row(
                list_record=list_record,
                loan_data=loan_data,
                partner_by_lead_code=partner_by_lead_code,
                partner_by_internal_lead_id=partner_by_internal_lead_id,
            )
            built_row["Extraction Source"] = ("Listing fallback" if used_listing_fallback else "Loan detail")
            built_row["Internal Loan ID"] = internal_loan_id
            source_names = list_record.get("_reportSources", [])
            built_row["API Loan Request"] = "Loan Request" in source_names
            built_row["API Loan Status"] = "Loan Status" in source_names
            built_row["API Rejected Loan"] = "Rejected Loan" in source_names
            built_row["API Populations"] = ", ".join(source_names)
            report_rows.append(built_row)
        except Exception as exc:
            st.session_state.setdefault("_credit_row_build_errors", []).append(
                f"{internal_loan_id}: {type(exc).__name__}: {str(exc)[:160]}"
            )

        if (
            index == 1
            or index % 250 == 0
            or index == total
        ):
            progress.progress(
                min(index / max(total, 1), 1.0),
                text="Building credit master database...",
            )

    progress.empty()
    if len(report_rows) != len(loan_list_records):
        missing = len(loan_list_records) - len(report_rows)
        raise RuntimeError(
            f"Credit master is incomplete: {missing} of {len(loan_list_records)} "
            "fetched loans could not be converted to dashboard rows. "
            "Check _credit_row_build_errors. Refusing to show a partial dataset."
        )
    return pd.DataFrame(report_rows)

partner_ns={"pd":pd,"np":np,"re":re}
exec('def clean_text(value):\n    if value is None:\n        return ""\n\n    try:\n        if pd.isna(value):\n            return ""\n    except Exception:\n        pass\n\n    return str(value).strip()\n\ndef get_nested_value(\n    obj,\n    path\n):\n    current = obj\n\n    for part in path.split("."):\n\n        if not isinstance(\n            current,\n            dict\n        ):\n            return None\n\n        if part not in current:\n            return None\n\n        current = current.get(part)\n\n    return current\n\ndef get_value(\n    obj,\n    *paths,\n    default=None\n):\n    for path in paths:\n\n        value = get_nested_value(\n            obj,\n            path\n        )\n\n        if value is None:\n            continue\n\n        if isinstance(\n            value,\n            str\n        ):\n            if value.strip():\n                return value\n            continue\n\n        return value\n\n    return default\n\ndef normalize_region(value):\n    raw = clean_text(value)\n\n    return (\n        raw\n        if raw\n        else "Unknown"\n    )\n\ndef normalize_key(value):\n    return re.sub(\n        r"[^a-z0-9]+",\n        "",\n        clean_text(value).casefold()\n    )\n\ndef normalize_datetime(value):\n    dt = pd.to_datetime(\n        value,\n        errors="coerce",\n        utc=True\n    )\n\n    if pd.isna(dt):\n        return pd.NaT\n\n    try:\n        return (\n            dt\n            .tz_convert("Asia/Kolkata")\n            .tz_localize(None)\n        )\n    except Exception:\n        try:\n            return dt.tz_localize(None)\n        except Exception:\n            return dt\n\ndef normalize_onboarded_at(value):\n    """Convert /users onboardedAt to timezone-naive Asia/Kolkata datetime."""\n    if value is None or str(value).strip() in {"", "None", "nan", "NaT"}:\n        return pd.NaT\n    ts = pd.to_datetime(value, errors="coerce", utc=True)\n    if pd.isna(ts):\n        return pd.NaT\n    try:\n        return ts.tz_convert("Asia/Kolkata").tz_localize(None)\n    except Exception:\n        return pd.to_datetime(ts, errors="coerce")\n\ndef build_partner_master(\n    raw_users,\n    partner_type\n):\n    rows = []\n\n    for user in raw_users:\n\n        if not isinstance(\n            user,\n            dict\n        ):\n            continue\n\n        internal_id = get_value(\n            user,\n            "_id",\n            "id"\n        )\n\n        code = get_value(\n            user,\n            "userCode",\n            "vendorCode",\n            "vendorId",\n            "code"\n        )\n\n        name = get_value(\n            user,\n            "fullName",\n            "vendorName",\n            "partnerName",\n            "businessName",\n            "name"\n        )\n\n        region = get_value(\n            user,\n            "region",\n            "regionName",\n            "address.region"\n        )\n\n        owner_name = get_value(\n            user,\n            "rengyStaffOwnerId.fullName",\n            "ownerName",\n            "owner.fullName",\n            "owner.name",\n            "assignedOwner.fullName",\n            "assignedOwner.name",\n        )\n\n        onboarded_at = get_value(\n            user,\n            "onboardedAt"\n        )\n\n        updated_at = get_value(\n            user,\n            "updatedAt",\n            "createdAt"\n        )\n\n        rows.append(\n            {\n                "Type":\n                    partner_type,\n                "_internalId":\n                    clean_text(\n                        internal_id\n                    ),\n                "Code":\n                    clean_text(code),\n                "Name":\n                    clean_text(name),\n                "Vendor Region":\n                    normalize_region(\n                        region\n                    ),\n                "Owner Name":\n                    clean_text(owner_name)\n                    or "Unassigned",\n                "Onboarded At":\n                    normalize_onboarded_at(\n                        onboarded_at\n                    ),\n                "_updatedAt":\n                    normalize_datetime(\n                        updated_at\n                    ),\n            }\n        )\n\n    df = pd.DataFrame(rows)\n\n    if df.empty:\n        return pd.DataFrame(\n            columns=[\n                "Type",\n                "_internalId",\n                "Code",\n                "Name",\n                "Vendor Region",\n                "Owner Name",\n                "Onboarded At",\n                "_updatedAt",\n            ]\n        )\n\n    # Keep latest master row.\n    has_code = (\n        df["Code"]\n        .fillna("")\n        .astype(str)\n        .str.strip()\n        .ne("")\n    )\n\n    with_code = (\n        df.loc[has_code]\n        .sort_values(\n            "_updatedAt",\n            ascending=False,\n            na_position="last"\n        )\n        .drop_duplicates(\n            "Code",\n            keep="first"\n        )\n    )\n\n    without_code = (\n        df.loc[~has_code]\n        .sort_values(\n            "_updatedAt",\n            ascending=False,\n            na_position="last"\n        )\n        .drop_duplicates(\n            "_internalId",\n            keep="first"\n        )\n    )\n\n    return pd.concat(\n        [\n            with_code,\n            without_code\n        ],\n        ignore_index=True\n    )\n\ndef make_lookup(master):\n\n    code_lookup = {}\n    id_lookup = {}\n\n    for row in master.to_dict(\n        "records"\n    ):\n\n        code = clean_text(\n            row.get(\n                "Code",\n                ""\n            )\n        )\n\n        internal_id = clean_text(\n            row.get(\n                "_internalId",\n                ""\n            )\n        )\n\n        if code:\n            code_lookup[\n                code.casefold()\n            ] = row\n\n        if internal_id:\n            id_lookup[\n                internal_id.casefold()\n            ] = row\n\n    return (\n        code_lookup,\n        id_lookup\n    )\n\ndef match_partner(\n    lead,\n    cp_code_lookup,\n    cp_id_lookup,\n    vendor_code_lookup,\n    vendor_id_lookup,\n):\n\n    source_type = normalize_key(\n        get_value(\n            lead,\n            "sourceType",\n            default=""\n        )\n    )\n\n    partner_code = get_value(\n        lead,\n        "partnerInfo.userCode",\n        "partnerInfo.vendorCode",\n        "partnerInfo.vendorId",\n        "channelPartner.userCode",\n        "channelPartnerCode",\n        "vendorInfo.userCode"\n    )\n\n    partner_internal_id = get_value(\n        lead,\n        "partnerInfo._id",\n        "partnerInfo.id",\n        "channelPartner._id",\n        "channelPartner.id",\n        "vendorInfo._id"\n    )\n\n    assigned_vendor_id = get_value(\n        lead,\n        "assignedVendorId._id",\n        "assignedVendorId",\n        "vendorId._id",\n        "vendorId"\n    )\n\n    code_key = (\n        clean_text(\n            partner_code\n        ).casefold()\n    )\n\n    partner_id_key = (\n        clean_text(\n            partner_internal_id\n        ).casefold()\n    )\n\n    assigned_key = (\n        clean_text(\n            assigned_vendor_id\n        ).casefold()\n    )\n\n    # ----------------------------------------\n    # Explicit sourceType first.\n    # ----------------------------------------\n\n    if source_type == "vendor":\n\n        if code_key:\n            match = (\n                vendor_code_lookup\n                .get(code_key)\n            )\n\n            if match is not None:\n                return match\n\n        if partner_id_key:\n            match = (\n                vendor_id_lookup\n                .get(partner_id_key)\n            )\n\n            if match is not None:\n                return match\n\n        if assigned_key:\n            match = (\n                vendor_id_lookup\n                .get(assigned_key)\n            )\n\n            if match is not None:\n                return match\n\n        return None\n\n    if source_type in {\n        "channelpartner",\n        "partner",\n        "cp",\n    }:\n\n        if code_key:\n            match = (\n                cp_code_lookup\n                .get(code_key)\n            )\n\n            if match is not None:\n                return match\n\n        if partner_id_key:\n            match = (\n                cp_id_lookup\n                .get(partner_id_key)\n            )\n\n            if match is not None:\n                return match\n\n        if assigned_key:\n            match = (\n                cp_id_lookup\n                .get(assigned_key)\n            )\n\n            if match is not None:\n                return match\n\n        return None\n\n    # ----------------------------------------\n    # Fallback for older CRM records where\n    # sourceType may be blank.\n    # CP first because partnerInfo historically\n    # represented channel partners.\n    # ----------------------------------------\n\n    if code_key:\n\n        match = cp_code_lookup.get(\n            code_key\n        )\n\n        if match is not None:\n            return match\n\n        match = vendor_code_lookup.get(\n            code_key\n        )\n\n        if match is not None:\n            return match\n\n    if partner_id_key:\n\n        match = cp_id_lookup.get(\n            partner_id_key\n        )\n\n        if match is not None:\n            return match\n\n        match = vendor_id_lookup.get(\n            partner_id_key\n        )\n\n        if match is not None:\n            return match\n\n    if assigned_key:\n\n        match = vendor_id_lookup.get(\n            assigned_key\n        )\n\n        if match is not None:\n            return match\n\n        match = cp_id_lookup.get(\n            assigned_key\n        )\n\n        if match is not None:\n            return match\n\n    return None',partner_ns)
PARTNER_DISTRICT_TO_REGION = {'adilabad': 'Nizamabad', 'nirmal': 'Nizamabad', 'medak': 'Nizamabad', 'sangareddy': 'Nizamabad', 'siddipet': 'Nizamabad', 'nizamabad': 'Nizamabad', 'kamareddy': 'Nizamabad', 'mancherial': 'Nizamabad', 'komuram bheem': 'Nizamabad', 'khammam': 'Warangal', 'bhadradri kothagudem': 'Warangal', 'mahabubabad': 'Warangal', 'warangal': 'Warangal', 'jangaon': 'Warangal', 'hanumakonda': 'Warangal', 'mulugu': 'Warangal', 'karimnagar': 'Warangal', 'jagtial': 'Warangal', 'peddapalli': 'Warangal', 'rajanna sircilla': 'Warangal', 'jayashankar': 'Warangal', 'medchal malkajgiri': 'Secunderabad', 'hyderabad': 'Secunderabad', 'rangareddy': 'Secunderabad', 'vikarabad': 'Secunderabad', 'nalgonda': 'Secunderabad', 'yadadri bhuvanagiri': 'Secunderabad', 'suryapet': 'Secunderabad', 'jogulamba gadwal': 'Secunderabad', 'wanaparthy': 'Secunderabad', 'narayanpet': 'Secunderabad', 'mahabubnagar': 'Secunderabad', 'nagarkurnool': 'Secunderabad', 'anakapalli': 'Vizag', 'alluri sitharama raju': 'Vizag', 'srikakulam': 'Vizag', 'visakhapatnam': 'Vizag', 'vizianagaram': 'Vizag', 'parvathipuram manyam': 'Vizag', 'eluru': 'Vijayawada', 'west godavari': 'Vijayawada', 'konaseema': 'Vijayawada', 'east godavari': 'Vijayawada', 'kakinada': 'Vijayawada', 'polavaram': 'Vijayawada', 'ntr': 'Vijayawada', 'krishna': 'Vijayawada', 'guntur': 'Vijayawada', 'palnadu': 'Vijayawada', 'bapatla': 'Vijayawada', 'markapuram': 'Nellore', 'prakasham': 'Nellore', 'nellore': 'Nellore', 'tirupati': 'Nellore', 'chittoor': 'Nellore', 'annamayya': 'Nellore', 'ysr kadapa': 'Kadapa', 'nandyal': 'Kadapa', 'anantapur': 'Kadapa', 'kurnool': 'Kadapa', 'sri sathya sai': 'Kadapa', 'angul': 'Bhubaneswar', 'balangir': 'Bhubaneswar', 'balasore': 'Bhubaneswar', 'bargarh': 'Bhubaneswar', 'bhadrak': 'Bhubaneswar', 'boudh': 'Bhubaneswar', 'cuttack': 'Bhubaneswar', 'deogarh': 'Bhubaneswar', 'dhenkanal': 'Bhubaneswar', 'gajapati': 'Bhubaneswar', 'ganjam': 'Bhubaneswar', 'jagatsinghpur': 'Bhubaneswar', 'jajpur': 'Bhubaneswar', 'jharsuguda': 'Bhubaneswar', 'kalahandi': 'Bhubaneswar', 'kandhamal': 'Bhubaneswar', 'kendrapara': 'Bhubaneswar', 'keonjhar': 'Bhubaneswar', 'khordha': 'Bhubaneswar', 'koraput': 'Bhubaneswar', 'malkangiri': 'Bhubaneswar', 'mayurbhanj': 'Bhubaneswar', 'nabarangpur': 'Bhubaneswar', 'nayagarh': 'Bhubaneswar', 'nuapada': 'Bhubaneswar', 'puri': 'Bhubaneswar', 'rayagada': 'Bhubaneswar', 'sambalpur': 'Bhubaneswar', 'sonepur': 'Bhubaneswar', 'sundargarh': 'Bhubaneswar', 'ariyalur': 'Coimbatore', 'chengalpattu': 'Coimbatore', 'chennai': 'Coimbatore', 'coimbatore': 'Coimbatore', 'cuddalore': 'Coimbatore', 'dharmapuri': 'Coimbatore', 'dindigul': 'Coimbatore', 'erode': 'Coimbatore', 'kallakurichi': 'Coimbatore', 'kancheepuram': 'Coimbatore', 'karur': 'Coimbatore', 'krishnagiri': 'Coimbatore', 'madurai': 'Coimbatore', 'mayiladuthurai': 'Coimbatore', 'nagapattinam': 'Coimbatore', 'kanyakumari': 'Coimbatore', 'namakkal': 'Coimbatore', 'perambalur': 'Coimbatore', 'pudukottai': 'Coimbatore', 'ramanathapuram': 'Coimbatore', 'ranipet': 'Coimbatore', 'salem': 'Coimbatore', 'sivaganga': 'Coimbatore', 'tenkasi': 'Coimbatore', 'thanjavur': 'Coimbatore', 'theni': 'Coimbatore', 'thiruvallur': 'Coimbatore', 'thiruvarur': 'Coimbatore', 'thoothukudi': 'Coimbatore', 'tiruchirappalli': 'Coimbatore', 'tirunelveli': 'Coimbatore', 'tirupathur': 'Coimbatore', 'tiruppur': 'Coimbatore', 'tiruvannamalai': 'Coimbatore', 'the nilgiris': 'Coimbatore', 'vellore': 'Coimbatore', 'viluppuram': 'Coimbatore', 'virudhunagar': 'Coimbatore', 'agra': 'Varanasi', 'aligarh': 'Varanasi', 'prayagraj': 'Varanasi', 'ambedkar nagar': 'Varanasi', 'amethi': 'Varanasi', 'amroha': 'Varanasi', 'auraiya': 'Varanasi', 'azamgarh': 'Varanasi', 'baghpat': 'Varanasi', 'bahraich': 'Varanasi', 'ballia': 'Varanasi', 'balrampur': 'Varanasi', 'banda': 'Varanasi', 'barabanki': 'Varanasi', 'bareilly': 'Varanasi', 'basti': 'Varanasi', 'bijnor': 'Varanasi', 'badaun': 'Varanasi', 'bulandshahar': 'Varanasi', 'chandauli': 'Varanasi', 'chitrakoot': 'Varanasi', 'deoria': 'Varanasi', 'etah': 'Varanasi', 'etawah': 'Varanasi', 'ayodhya': 'Varanasi', 'farrukhabad': 'Varanasi', 'fatehpur': 'Varanasi', 'firozabad': 'Varanasi', 'gautam buddha nagar': 'Varanasi', 'ghaziabad': 'Varanasi', 'ghazipur': 'Varanasi', 'gonda': 'Varanasi', 'gorakhpur': 'Varanasi', 'hamirpur': 'Varanasi', 'hapur': 'Varanasi', 'hardoi': 'Varanasi', 'hathras': 'Varanasi', 'jalaun': 'Varanasi', 'jaunpur': 'Varanasi', 'jhansi': 'Varanasi', 'kannauj': 'Varanasi', 'kanpur dehat': 'Varanasi', 'kanpur nagar': 'Varanasi', 'kasganj': 'Varanasi', 'kaushambi': 'Varanasi', 'kushinagar': 'Varanasi', 'lakhimpur kheri': 'Varanasi', 'lalitpur': 'Varanasi', 'lucknow': 'Varanasi', 'maharajganj': 'Varanasi', 'mahoba': 'Varanasi', 'mainpuri': 'Varanasi', 'mathura': 'Varanasi', 'mau': 'Varanasi', 'meerut': 'Varanasi', 'mirzapur': 'Varanasi', 'moradabad': 'Varanasi', 'muzaffarnagar': 'Varanasi', 'pilibhit': 'Varanasi', 'pratapgarh': 'Varanasi', 'raebareli': 'Varanasi', 'rampur': 'Varanasi', 'saharanpur': 'Varanasi', 'sambhal': 'Varanasi', 'sant kabir nagar': 'Varanasi', 'sant ravidas nagar': 'Varanasi', 'shahjahanpur': 'Varanasi', 'shamli': 'Varanasi', 'shravasti': 'Varanasi', 'siddharthnagar': 'Varanasi', 'sitapur': 'Varanasi', 'sonbhadra': 'Varanasi', 'sultanpur': 'Varanasi', 'unnao': 'Varanasi', 'varanasi': 'Varanasi', 'bidar': 'Bidar'}
def resolve_partner_region(explicit_region, partner_district):
    if pd.notna(explicit_region) and str(explicit_region).strip() and str(explicit_region).strip().lower() not in ("nan", "none", "null"):
        return str(explicit_region).strip()
    if pd.isna(partner_district):
        return ""
    return PARTNER_DISTRICT_TO_REGION.get(str(partner_district).strip().casefold(), "")


# Bulk extraction: one lead population, all three loan populations.
# Use only an account authorized to access these records.
MAX_DETAIL_WORKERS = 8
with ThreadPoolExecutor(max_workers=4) as pool:
    jobs = [pool.submit(fetch_user_master, "channelPartner"), pool.submit(fetch_user_master, "vendor"), pool.submit(fetch_all_crm_leads), pool.submit(fetch_all_loan_records)]
    cp_users, vendor_users, crm_leads, loan_records = [j.result() for j in jobs]
if not crm_leads: raise RuntimeError("No CRM leads returned")
for warning in LOAN_EXTRACTION_WARNINGS: print("WARNING:", warning)
cp_master = partner_ns['build_partner_master'](cp_users, 'Channel Partner')
vendor_master = partner_ns['build_partner_master'](vendor_users, 'Vendor')
cp_code, cp_id = partner_ns['make_lookup'](cp_master)
v_code, v_id = partner_ns['make_lookup'](vendor_master)
# Pricing fields from Code 2; preserve missing values as blank.
def extract_positive_price(record, *paths):
    for path in paths:
        value = get_value(record, path)
        if isinstance(value, bool):
            continue
        if isinstance(value, str):
            value = value.replace(',', '').replace('₹', '').strip()
        value = pd.to_numeric(value, errors='coerce')
        if pd.notna(value) and np.isfinite(value) and value > 0:
            return float(value)
    return np.nan

lead_rows = []
for lead in crm_leads:
    if str(lead.get('isArchived', False)).lower() == 'true': continue
    key = clean_text(get_value(lead, 'leadCode'))
    if not key: continue
    p = partner_ns['match_partner'](lead, cp_code, cp_id, v_code, v_id)
    if p is None: p = {}
    region = clean_text(p.get('Vendor Region'))
    if region.lower() in ('unknown', 'none', 'nan', ''):
        region = resolve_partner_region(get_value(lead,'partnerInfo.region','partnerInfo.partnerRegion','partnerRegion','partner.region','assignedVendor.region','assignedCp.region'), get_value(lead,'partnerInfo.district'))
    lead_rows.append(dict(leadCode=key, createdAt=get_value(lead,'createdAt','created_at'), leadStage=get_value(lead,'leadStage','stage'), leadSubStage=get_value(lead,'leadSubStage','subStage'), loanSubStage=get_value(lead,'loanSubStage'), **{'Partner Region':region,'Customer Name':get_value(lead,'fullName','leadName','customerName','name','leadDetails.fullName','leadDetails.customerName'), 'Vendor / CP':p.get('Name',''), 'Owner Name':p.get('Owner Name',''), '_updated':get_value(lead,'updatedAt'), 'Project Value':extract_positive_price(lead,'projectValue','siteProjectValue','dynamicPrice.projectValue','pricingQuotation.projectValue','quotation.projectValue','leadDetails.projectValue'), 'Dynamic Pricing':extract_positive_price(lead,'dynamicPriceAmount','dynamicPriceValue','dynamicPrice.amount','dynamicPrice.value','dynamicPrice.total','pricingQuotation.dynamicPriceAmount','pricingQuotation.dynamicPriceValue','quotation.dynamicPriceAmount','leadDetails.dynamicPriceAmount')}))
    internal = clean_text(get_value(lead,'_id','id'))
    if internal: lead_detail_cache[internal] = lead
base = pd.DataFrame(lead_rows)
base['_updated'] = pd.to_datetime(base['_updated'],errors='coerce',utc=True)
base = base.sort_values('_updated',ascending=False,na_position='last').drop_duplicates('leadCode').drop(columns='_updated')
by_code, by_id = build_partner_lookup(crm_leads,create_partner_master(cp_users,'Channel Partner'),create_partner_master(vendor_users,'Vendor'))
df_loans = build_credit_master_optimized(loan_records,by_code,by_id) if loan_records else pd.DataFrame()
if len(df_loans) != len(loan_records): raise RuntimeError('Loan row count mismatch; inspect extraction errors before exporting')



# Consolidate all loan records per lead; preserve all distinct recorded attempts.
credit_rows = []
for key, group in df_loans.groupby('LEAD ID') if not df_loans.empty else []:
    group = group.copy()
    for c in ['Requested Date','Login Done On','Disbursed At','Status Event Date']:
        group['_'+c] = pd.to_datetime(group[c],format='mixed',errors='coerce',dayfirst=True) if c in group else pd.NaT
    group['_disbursed'] = group['Loan Sub Stage'].eq('Disbursed')
    group['_event'] = group[['_Requested Date','_Login Done On','_Disbursed At','_Status Event Date']].max(axis=1)
    # Prefer confirmed disbursed record, otherwise most recent recorded event.
    current = group.sort_values(['_disbursed','_event'],ascending=False,na_position='last').iloc[0]
    attempts = []
    for _, row in group.iterrows():
        for col in group.columns:
            if not re.fullmatch(r'\d+(?:st|nd|rd|th) Provider',col): continue
            prefix = col.split()[0]
            a = tuple(clean_text(row.get(prefix+' '+field)) for field in ['Date','Provider','Stage','Substage','Remark'])
            if a[1] and a not in attempts: attempts.append(a)
    attempts.sort(key=lambda a: pd.to_datetime(a[0],dayfirst=True,errors='coerce') if pd.notna(pd.to_datetime(a[0],dayfirst=True,errors='coerce')) else pd.Timestamp.max)
    progress = []
    for i,(date,provider,stage,sub,remark) in enumerate(attempts,1):
        lines = [f'{i})',f'Date - {date}',f'NBFC - {provider}',f'Status - {stage}']
        if sub and sub != '-': lines.append(f'Sub-stage - {sub}')
        if remark: lines.append(f'Reason - {remark}')
        progress.append('\n'.join(lines))
    credit_rows.append({'leadCode':clean_text(key),'Credit Requested Date':group['_Requested Date'].min(),'Credit Login Date':current['_Login Done On'],'Disbursed Date':current['_Disbursed At'],'NBFC':current.get('Bank/NBFC',''),'Login Attempts':len(attempts) if attempts else pd.NA,'Present Status':'\n'.join(f'{label} - {clean_text(current.get(field)) or "-"}' for label,field in [('NBFC','Bank/NBFC'),('Officer','Credit Officer'),('Status','Current Status'),('Sub-stage','Loan Sub Stage')]),'Progress':'\n\n'.join(progress), '_credit_main':clean_text(current.get('Current Status')), '_credit_sub':clean_text(current.get('Loan Sub Stage'))})
credit_cols=['leadCode','Credit Requested Date','Credit Login Date','Disbursed Date','NBFC','Login Attempts','Present Status','Progress','_credit_main','_credit_sub']
df_credit = pd.DataFrame(credit_rows,columns=credit_cols)
columns=['leadCode','createdAt','leadStage','leadSubStage','loanSubStage','Partner Region','Credit Requested Date','Credit Login Date','Disbursed Date','NBFC','Customer Name','Vendor / CP','Owner Name','Login Attempts','Present Status','Progress','Project Value','Dynamic Pricing']
# CHANGE 01: synchronize only Payment-stage rows with confirmed credit status.
df_master = base.merge(df_credit,on='leadCode',how='left',validate='one_to_one')
payment_mask = df_master['leadStage'].fillna('').astype(str).str.strip().str.casefold().eq('payment')
credit_mask = df_master['_credit_main'].isin(ROS_MAIN_STATUS.values())
update_mask = payment_mask & credit_mask
for target, source in [('leadSubStage','_credit_main'),('loanSubStage','_credit_sub')]:
    df_master[target] = df_master[target].astype(object)
    df_master.loc[update_mask,target] = df_master.loc[update_mask,source]
print('Payment synchronization | Payment leads:', int(payment_mask.sum()), '| Updated from credit:', int(update_mask.sum()), '| No confirmed credit status (unchanged):', int((payment_mask & ~credit_mask).sum()))

# CHANGE 02: reuse existing authentication; independent design helpers.
DESIGN_URL = f"{BASE_URL}/initialDesign"
DESIGN_PAGE_LIMIT = 100
DESIGN_REQUEST_DELAY = 0.2

def design_fetch_design_page(skip):

    payload = api_get(
        DESIGN_URL,
        params={
            "limit": DESIGN_PAGE_LIMIT,
            "skip": skip
        }
    )

    if payload.get("success") is False:
        raise RuntimeError("Initial Design API returned failure")
    records = payload.get("data")
    total = payload.get("totalCount")

    if not isinstance(records, list):

        raise RuntimeError(
            "Invalid Initial Design API response."
        )

    total = int(total) if total is not None else None

    return records, total

def design_get_record_ids(records):

    ids = [
        str(record.get("_id") or "")
        for record in records
    ]

    if not all(ids):

        raise RuntimeError(
            "Missing Initial Design record ID."
        )

    if len(ids) != len(set(ids)):

        raise RuntimeError(
            "Duplicate record IDs within API page."
        )

    return set(ids)

def design_detect_pagination(first_batch, total):

    if total is not None and total <= len(first_batch):
        return "single"

    second_batch, second_total = design_fetch_design_page(1)

    if (
        total is not None
        and second_total is not None
        and total != second_total
    ):

        raise RuntimeError(
            "API total changed during pagination detection."
        )

    first_ids = design_get_record_ids(first_batch)
    second_ids = design_get_record_ids(second_batch)

    overlap = len(first_ids & second_ids)

    if overlap == 0 and second_batch:

        mode = "page"

    elif overlap == len(first_batch) - 1 and second_batch:

        mode = "offset"

    else:

        raise RuntimeError(
            f"Unable to confirm pagination. "
            f"Overlapping records: {overlap}"
        )

    print(f"Pagination detected: {mode.upper()}")

    return mode

def design_fetch_all_initial_designs():

    print("\n" + "=" * 65)
    print("FETCHING INITIAL DESIGN DATA")
    print("=" * 65)

    first_batch, expected_total = design_fetch_design_page(0)

    if not first_batch:

        if expected_total:

            raise RuntimeError(
                "Empty first page despite nonzero API total."
            )

        return []

    print(f"API total records: {expected_total}")
    print(f"Effective page size: {len(first_batch)}")

    mode = design_detect_pagination(
        first_batch,
        expected_total
    )

    all_records = []
    seen_ids = set()

    skip = 0
    page_number = 1

    for _ in range(10000):

        if page_number == 1:

            batch = first_batch
            reported_total = expected_total

        else:

            batch, reported_total = design_fetch_design_page(skip)

        if (
            expected_total is not None
            and reported_total is not None
            and reported_total != expected_total
        ):

            raise RuntimeError(
                "API total changed during extraction."
            )

        if not batch:
            break

        batch_ids = design_get_record_ids(batch)

        if seen_ids & batch_ids:

            raise RuntimeError(
                f"Overlapping page detected at skip={skip}"
            )

        seen_ids.update(batch_ids)

        all_records.extend(batch)

        print(
            f"Page: {page_number:03d} | "
            f"Skip: {skip:05d} | "
            f"Fetched: {len(batch):03d} | "
            f"Total: {len(all_records):,}/{expected_total}"
        )

        if (
            expected_total is not None
            and len(all_records) >= expected_total
        ):
            break

        if mode == "single":
            break

        if mode == "page":
            skip += 1
        else:
            skip += len(batch)

        page_number += 1

        time.sleep(DESIGN_REQUEST_DELAY)

    else:

        raise RuntimeError(
            "Pagination safety limit reached."
        )

    if (
        expected_total is not None
        and len(all_records) != expected_total
    ):

        raise RuntimeError(
            f"COUNT MISMATCH: "
            f"Fetched {len(all_records)} "
            f"but API reports {expected_total}."
        )

    print("\n" + "=" * 65)
    print(f"API REPORTED TOTAL : {expected_total}")
    print(f"EXTRACTED RECORDS  : {len(all_records):,}")
    print(f"UNIQUE RECORD IDS  : {len(seen_ids):,}")

    if expected_total is not None:
        print("RECONCILIATION     : PASSED")
    else:
        print("RECONCILIATION     : TOTAL UNAVAILABLE")

    print("=" * 65)

    return all_records

design_STATUS_MAPPING = {

    "generated3ddesign": "Generated 3D Design",

    "manualdesign": "Manual Design",

    "rejected": "Rejected",

    "expired": "Expired",

    "pending": "Pending"

}

def design_map_design_status(outcome, default="Unknown"):

    if outcome is None:
        return default

    text = str(outcome).strip()

    if text.lower() in ("", "null", "none", "nan"):
        return default

    # Preserve unrecognized API statuses.

    return design_STATUS_MAPPING.get(
        text.casefold(),
        text
    )

def design_cycle_number(cycle):

    number = pd.to_numeric(
        cycle.get("cycleNo"),
        errors="coerce"
    )

    if pd.isna(number):

        raise ValueError(
            "Invalid design cycle number."
        )

    if number < 1 or number % 1 != 0:

        raise ValueError(
            "Invalid design cycle number."
        )

    return int(number)

def design_date_key(value):

    date = pd.to_datetime(
        value,
        utc=True,
        errors="coerce"
    )

    if pd.isna(date):
        return -1

    return date.value

def design_get_highest_cycle(record):

    cycles = record.get("designCycles") or []

    if not cycles:
        return None

    if not isinstance(cycles, list):

        raise ValueError(
            "Invalid designCycles structure."
        )

    return max(
        cycles,
        key=lambda cycle: (
            design_cycle_number(cycle),
            design_date_key(cycle.get("requestedAt")),
            design_date_key(cycle.get("completedAt"))
        )
    )

def design_get_current_status(record, highest_cycle):

    # ------------------------------------------------------
    # PRIORITY 1:
    # Design cycles are available.
    # Always use the highest cycle's outcome.
    # ------------------------------------------------------

    if highest_cycle is not None:

        outcome = highest_cycle.get("outcome")

        return design_map_design_status(
            outcome,
            default="Pending"
        )

    # ------------------------------------------------------
    # PRIORITY 2:
    # No design cycles are available.
    # Use pricing.isInitialDesignApproved.
    # ------------------------------------------------------

    pricing = record.get("pricing") or {}

    outcome = pricing.get(
        "isInitialDesignApproved"
    )

    return design_map_design_status(
        outcome,
        default="Unknown"
    )

def design_build_initial_design_dataframe(records):

    rows = []

    cycle_source_count = 0
    pricing_source_count = 0

    for record in records:

        # --------------------------------------------------
        # Lead information
        # --------------------------------------------------

        lead = record.get("lead") or {}

        lead_code = str(
            lead.get("leadCode") or ""
        ).strip()

        lead_id = str(
            record.get("leadId")
            or lead.get("_id")
            or lead_code
            or record.get("_id")
        )

        # --------------------------------------------------
        # Current assignment
        # --------------------------------------------------

        assigned_to = str(
            record.get("assignedToName") or ""
        ).strip()

        if not assigned_to:

            if record.get("assignedToId"):

                assigned_to = "Assigned - Name Missing"

            else:

                assigned_to = "Unassigned"

        # --------------------------------------------------
        # Highest design cycle
        # --------------------------------------------------

        highest_cycle = design_get_highest_cycle(record)

        if highest_cycle is not None:

            highest_cycle_no = design_cycle_number(
                highest_cycle
            )

            cycle_source_count += 1

        else:

            highest_cycle_no = None

            pricing_source_count += 1

        # --------------------------------------------------
        # UPDATED CURRENT STATUS
        # --------------------------------------------------

        current_status = design_get_current_status(
            record,
            highest_cycle
        )

        # --------------------------------------------------
        # Final row
        # --------------------------------------------------

        rows.append({

            "Lead": lead_code or "Lead Code Missing",

            "Assigned To": assigned_to,

            "Highest Cycle": highest_cycle_no,

            "Current Status": current_status,

            # Internal fields for deduplication.

            "_leadId": lead_id,

            "_updatedAt": record.get("updatedAt"),

            "_requestedAt": (
                highest_cycle.get("requestedAt")
                if highest_cycle is not None
                else None
            )

        })

    columns = [
        "Lead",
        "Assigned To",
        "Highest Cycle",
        "Current Status"
    ]

    if not rows:
        return pd.DataFrame(columns=columns)

    df = pd.DataFrame(rows)

    # ------------------------------------------------------
    # Convert timestamps
    # ------------------------------------------------------

    for column in ["_updatedAt", "_requestedAt"]:

        df[column] = pd.to_datetime(
            df[column],
            utc=True,
            errors="coerce"
        )

    # ------------------------------------------------------
    # Highest cycle and latest timestamp receive priority.
    # ------------------------------------------------------

    df = df.sort_values(
        by=[
            "Highest Cycle",
            "_requestedAt",
            "_updatedAt"
        ],
        ascending=[False, False, False],
        na_position="last"
    )

    # ------------------------------------------------------
    # Remove duplicate leads
    # ------------------------------------------------------

    df = df.drop_duplicates(
        subset=["_leadId"],
        keep="first"
    )

    # ------------------------------------------------------
    # Sort lead codes numerically
    # ------------------------------------------------------

    df["_leadNumber"] = pd.to_numeric(
        df["Lead"].str.extract(
            r"(\d+)",
            expand=False
        ),
        errors="coerce"
    )

    df = df.sort_values(
        "_leadNumber",
        ascending=False,
        na_position="last"
    )

    # ------------------------------------------------------
    # Retain only required output columns
    # ------------------------------------------------------

    df = df[columns].reset_index(drop=True)

    df["Highest Cycle"] = (
        df["Highest Cycle"].astype("Int64")
    )

    print("\n" + "=" * 65)
    print("STATUS EXTRACTION AUDIT - RAW RECORDS")
    print("=" * 65)

    print(
        f"Records using design cycles : "
        f"{cycle_source_count:,}"
    )

    print(
        f"Records using pricing fallback : "
        f"{pricing_source_count:,}"
    )

    print("=" * 65)

    return df

# Apply only to current eligible leads; rebuild on every extraction.
def apply_change02(master, design_df):
    result = master.copy()
    result['loanSubStage'] = result['loanSubStage'].replace({
        'Unknown ROS Sub Status (4)': '-',
        'Unknown ROS Sub Status (6)': '-'
    })
    eligible = result['leadStage'].eq('pricingQuotation') & result['leadSubStage'].eq('initialDesignRequested')
    lookup = design_df.loc[design_df['Lead'].ne('Lead Code Missing'), ['Lead','Current Status']].copy()
    lookup['Lead'] = lookup['Lead'].astype(str).str.strip()
    if lookup['Lead'].duplicated().any():
        raise ValueError('Duplicate lead codes in Initial Design data; review before merging.')
    result['Initial Design status'] = ''
    result.loc[eligible, 'Initial Design status'] = result.loc[eligible, 'leadCode'].map(lookup.set_index('Lead')['Current Status']).fillna('')
    assert len(result) == len(master)
    assert result.loc[~eligible, 'Initial Design status'].eq('').all()
    return result

all_design_records = design_fetch_all_initial_designs()
df_initial_design = design_build_initial_design_dataframe(all_design_records)
unknown_cleanup_count = df_master['loanSubStage'].isin(['Unknown ROS Sub Status (4)', 'Unknown ROS Sub Status (6)']).sum()
df_master = apply_change02(df_master, df_initial_design)
columns.append('Initial Design status')
design_mask = df_master['leadStage'].eq('pricingQuotation') & df_master['leadSubStage'].eq('initialDesignRequested')
print('Loan substage values cleaned:', int(unknown_cleanup_count))
print('Initial Design eligible leads:', int(design_mask.sum()))
print('Initial Design unmatched leads:', int((design_mask & df_master['Initial Design status'].eq('')).sum()))
display(df_master.loc[design_mask].groupby('Initial Design status', dropna=False).size().reset_index(name='Leads'))

df_master = df_master[columns]
df_master['createdAt']=pd.to_datetime(df_master['createdAt'],format='mixed',errors='coerce',utc=True).dt.tz_convert('Asia/Kolkata').dt.tz_localize(None)
for c in ['Credit Requested Date','Credit Login Date','Disbursed Date']: df_master[c]=pd.to_datetime(df_master[c],errors='coerce')
df_master=df_master.sort_values(['createdAt','leadCode'],ascending=False).reset_index(drop=True)
validation=pd.DataFrame({'Column':columns,'Filled':[df_master[c].notna().mul(df_master[c].astype(str).str.strip().ne('')).sum() for c in columns]})
validation['Missing']=len(df_master)-validation['Filled']
print('Unique leads:',len(df_master),'Loan records:',len(df_loans),'Unmatched loan leads:',len(set(df_credit.leadCode)-set(base.leadCode)))
display(validation)
# Audit raw API dates, active lead dates and final master dates independently.
raw_audit = pd.DataFrame([{'createdAt':get_value(x,'createdAt','created_at'),'Archived':str(x.get('isArchived',False)).lower()=='true'} for x in crm_leads])
raw_audit['Month'] = pd.to_datetime(raw_audit.createdAt,format='mixed',errors='coerce',utc=True).dt.tz_convert('Asia/Kolkata').dt.strftime('%Y-%m').fillna('INVALID DATE')
monthly = pd.concat([raw_audit.groupby('Month').size().rename('API Rows'),raw_audit.loc[~raw_audit.Archived].groupby('Month').size().rename('Non Archived Rows'),df_master.groupby(df_master.createdAt.dt.strftime('%Y-%m').fillna('INVALID DATE')).size().rename('Master Leads')],axis=1).fillna(0).astype(int).reset_index(names='Month')
print('Monthly extraction audit:'); display(monthly)

from snapshot import publish
publish(df_master, len(st.session_state.get("_credit_detail_fallback_ids", [])), len(LOAN_EXTRACTION_WARNINGS))
