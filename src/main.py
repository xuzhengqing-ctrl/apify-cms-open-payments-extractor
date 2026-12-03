from __future__ import annotations

import asyncio
import re
from typing import Any
import httpx
from apify import Actor

METASTORE_URL = "https://openpaymentsdata.cms.gov/api/1/metastore/schemas/dataset/items"
DATASTORE_QUERY_BASE = "https://openpaymentsdata.cms.gov/api/1/datastore/query"

FALLBACK_DATASETS: dict[tuple[str, str], str] = {
    ("general", "2025"): "fb0b1734-1410-429d-92f6-3f4b35218e5e",
    ("general", "2024"): "e6b17c6a-2534-4207-a4a1-6746a14911ff",
    ("general", "2023"): "fb3a65aa-c901-4a38-a813-b04b00dfa2a9",
    ("general", "2022"): "df01c2f8-dc1f-4e79-96cb-8208beaf143c",
    ("research", "2024"): "2f15cb85-8887-4dcc-a318-1f8ec1d815b3",
    ("research", "2023"): "ec9521bf-9d97-4603-814c-f4132d34bc4f",
    ("research", "2022"): "fdc3c773-018a-412c-8a81-d7b8a13a037b",
}

TYPE_TITLE_PATTERNS = {
    "general": "general payment data",
    "research": "research payment data",
    "ownership": "ownership payment data",
}


def clean_str(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def to_float_opt(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        cleaned = value.strip().replace(",", "").replace("$", "")
        if not cleaned or cleaned.lower() in {"null", "none", "n/a", "-"}:
            return None
        try:
            return float(cleaned)
        except ValueError:
            return None
    return None


def to_int(value: Any, default: int = 0) -> int:
    num = to_float_opt(value)
    return int(round(num)) if num is not None else default


def normalize_date_ymd(value: Any) -> str:
    text = clean_str(value)
    if not text:
        return ""
    m_iso = re.match(r"^(\d{4})-(\d{2})-(\d{2})", text)
    if m_iso:
        return f"{m_iso.group(1)}-{m_iso.group(2)}-{m_iso.group(3)}"
    m_us = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})$", text)
    if m_us:
        return f"{int(m_us.group(3)):04d}-{int(m_us.group(1)):02d}-{int(m_us.group(2)):02d}"
    return text


def get_ci(low_row: dict[str, Any], *keys: str) -> str:
    for k in keys:
        val = low_row.get(k)
        if val is not None and str(val).strip() != "":
            return clean_str(val)
    return ""


async def resolve_dataset_id(
    client: httpx.AsyncClient,
    payment_type: str,
    requested_year: str,
) -> tuple[str, str, str]:
    target_phrase = TYPE_TITLE_PATTERNS.get(payment_type, "general payment data")
    try:
        resp = await client.get(METASTORE_URL, params={"show-reference-ids": "false"})
        resp.raise_for_status()
        items = resp.json()
        if isinstance(items, list):
            candidates: list[tuple[int, str, str]] = []
            for item in items:
                if not isinstance(item, dict):
                    continue
                title = clean_str(item.get("title"))
                low_title = title.lower()
                if target_phrase not in low_title:
                    continue
                if "archive" in low_title or "summary" in low_title or "supplemental" in low_title:
                    continue
                m_year = re.search(r"\b(20\d{2})\b", title)
                ident = clean_str(item.get("identifier"))
                if m_year and ident:
                    yr = int(m_year.group(1))
                    candidates.append((yr, ident, title))

            if candidates:
                candidates.sort(key=lambda x: x[0], reverse=True)
                if requested_year != "latest" and requested_year.isdigit():
                    req_yr = int(requested_year)
                    for yr, ident, title in candidates:
                        if yr == req_yr:
                            return ident, str(yr), title
                yr, ident, title = candidates[0]
                return ident, str(yr), title
    except Exception as exc:
        Actor.log.warning(f"Metastore lookup failed, falling back to pinned dataset IDs: {exc}")

    if requested_year != "latest" and (payment_type, requested_year) in FALLBACK_DATASETS:
        return FALLBACK_DATASETS[(payment_type, requested_year)], requested_year, f"{requested_year} {payment_type} payment data"

    for yr in ("2025", "2024", "2023", "2022"):
        if (payment_type, yr) in FALLBACK_DATASETS:
            return FALLBACK_DATASETS[(payment_type, yr)], yr, f"{yr} {payment_type} payment data"

    return "", requested_year, ""


def extract_products(low_row: dict[str, Any]) -> list[dict[str, str]]:
    products: list[dict[str, str]] = []
    for idx in range(1, 6):
        name = get_ci(low_row, f"name_of_drug_or_biological_or_device_or_medical_supply_{idx}")
        category = get_ci(low_row, f"product_category_or_therapeutic_area_{idx}")
        ptype = get_ci(low_row, f"indicate_drug_or_biological_or_device_or_medical_supply_{idx}")
        ndc = get_ci(low_row, f"associated_drug_or_biological_ndc_{idx}")
        pdi = get_ci(low_row, f"associated_device_or_medical_supply_pdi_{idx}")
        covered = get_ci(low_row, f"covered_or_noncovered_indicator_{idx}")
        if any((name, category, ndc, pdi)):
            products.append({
                "name": name,
                "type": ptype,
                "therapeuticArea": category,
                "coveredIndicator": covered,
                "ndcCode": ndc,
                "devicePdi": pdi,
            })
    return products


def transform_record(row: dict[str, Any], payment_type: str, resolved_year: str, dataset_id: str) -> dict[str, Any]:
    low = {str(k).lower(): v for k, v in row.items()}

    record_id = get_ci(low, "record_id")
    program_year = get_ci(low, "program_year") or resolved_year
    pub_date = normalize_date_ymd(get_ci(low, "payment_publication_date"))

    if payment_type == "ownership":
        rec_type = "Physician Owner / Investor"
        profile_id = get_ci(low, "physician_profile_id")
        npi = get_ci(low, "physician_npi")
        first_name = get_ci(low, "physician_first_name")
        middle_name = get_ci(low, "physician_middle_name")
        last_name = get_ci(low, "physician_last_name")
        suffix = get_ci(low, "physician_name_suffix")
        full_name = " ".join(p for p in [first_name, middle_name, last_name, suffix] if p)
        primary_type = get_ci(low, "physician_primary_type")
        specialty = get_ci(low, "physician_specialty")
        hospital_name = ""
        hospital_ccn = ""
        noncovered_entity = ""
        amount_usd = to_float_opt(get_ci(low, "total_amount_invested_usdollars", "value_of_interest"))
        investment_value = to_float_opt(get_ci(low, "value_of_interest"))
        pay_date = ""
        num_payments = 1
        form_of_payment = get_ci(low, "terms_of_interest")
        nature_of_payment = "Ownership / Investment Interest"
        interest_held_by = get_ci(low, "interest_held_by_physician_or_an_immediate_family_member")
    else:
        rec_type = get_ci(low, "covered_recipient_type")
        profile_id = get_ci(low, "covered_recipient_profile_id", "principal_investigator_1_profile_id")
        npi = get_ci(low, "covered_recipient_npi", "principal_investigator_1_npi")
        first_name = get_ci(low, "covered_recipient_first_name", "principal_investigator_1_first_name")
        middle_name = get_ci(low, "covered_recipient_middle_name", "principal_investigator_1_middle_name")
        last_name = get_ci(low, "covered_recipient_last_name", "principal_investigator_1_last_name")
        suffix = get_ci(low, "covered_recipient_name_suffix", "principal_investigator_1_name_suffix")
        hospital_name = get_ci(low, "teaching_hospital_name")
        hospital_ccn = get_ci(low, "teaching_hospital_ccn")
        noncovered_entity = get_ci(low, "noncovered_recipient_entity_name")
        person_name = " ".join(p for p in [first_name, middle_name, last_name, suffix] if p)
        full_name = person_name or hospital_name or noncovered_entity
        primary_type = get_ci(low, "covered_recipient_primary_type_1", "principal_investigator_1_primary_type_1")
        specialty = get_ci(low, "covered_recipient_specialty_1", "principal_investigator_1_specialty_1")
        amount_usd = to_float_opt(get_ci(low, "total_amount_of_payment_usdollars"))
        investment_value = None
        pay_date = normalize_date_ymd(get_ci(low, "date_of_payment"))
        num_payments = to_int(get_ci(low, "number_of_payments_included_in_total_amount"), 1)
        form_of_payment = get_ci(low, "form_of_payment_or_transfer_of_value")
        nature_of_payment = get_ci(low, "nature_of_payment_or_transfer_of_value")
        if not nature_of_payment and payment_type == "research":
            nature_of_payment = "Research Payment"
        interest_held_by = ""

    mfr_name = get_ci(
        low,
        "applicable_manufacturer_or_applicable_gpo_making_payment_name",
        "submitting_applicable_manufacturer_or_applicable_gpo_name",
    )
    mfr_id = get_ci(low, "applicable_manufacturer_or_applicable_gpo_making_payment_id")
    mfr_state = get_ci(low, "applicable_manufacturer_or_applicable_gpo_making_payment_state").upper()
    mfr_country = get_ci(low, "applicable_manufacturer_or_applicable_gpo_making_payment_country")

    addr1 = get_ci(low, "recipient_primary_business_street_address_line1")
    addr2 = get_ci(low, "recipient_primary_business_street_address_line2")
    city = get_ci(low, "recipient_city")
    state = get_ci(low, "recipient_state").upper()
    zip_code = get_ci(low, "recipient_zip_code")
    country = get_ci(low, "recipient_country")
    full_addr = ", ".join(p for p in [addr1, addr2, city, state, zip_code] if p)

    products = extract_products(low)
    primary_prod = products[0]["name"] if products else ""
    primary_area = products[0]["therapeuticArea"] if products else ""
    primary_ndc = products[0]["ndcCode"] if products else ""

    study_name = get_ci(low, "name_of_study")
    nct_id = get_ci(low, "clinicaltrials_gov_identifier")
    dispute_status = get_ci(low, "dispute_status_for_publication")
    contextual_info = get_ci(low, "contextual_information")

    profile_url = (
        f"https://openpaymentsdata.cms.gov/physician/{profile_id}"
        if profile_id and not hospital_name
        else f"https://openpaymentsdata.cms.gov/dataset/{dataset_id}"
    )

    return {
        "recordId": record_id,
        "programYear": program_year,
        "paymentType": payment_type,
        "paymentDate": pay_date,
        "publicationDate": pub_date,
        "amountUsd": round(amount_usd, 2) if amount_usd is not None else 0.0,
        "investmentValueUsd": round(investment_value, 2) if investment_value is not None else None,
        "numberOfPayments": num_payments,
        "manufacturerName": mfr_name,
        "manufacturerId": mfr_id,
        "manufacturerState": mfr_state,
        "manufacturerCountry": mfr_country,
        "recipientType": rec_type,
        "recipientName": full_name,
        "recipientProfileId": profile_id,
        "recipientNpi": npi,
        "recipientPrimaryType": primary_type,
        "specialty": specialty,
        "teachingHospitalName": hospital_name,
        "teachingHospitalCcn": hospital_ccn,
        "noncoveredRecipientEntity": noncovered_entity,
        "recipientAddress": full_addr,
        "recipientCity": city,
        "recipientState": state,
        "recipientZipCode": zip_code,
        "recipientCountry": country,
        "natureOfPayment": nature_of_payment,
        "formOfPayment": form_of_payment,
        "interestHeldBy": interest_held_by,
        "relatedProductIndicator": get_ci(low, "related_product_indicator"),
        "primaryProductName": primary_prod,
        "primaryTherapeuticArea": primary_area,
        "primaryNdcCode": primary_ndc,
        "products": products,
        "studyName": study_name,
        "clinicalTrialsNctId": nct_id,
        "clinicalTrialsUrl": f"https://clinicaltrials.gov/study/{nct_id}" if nct_id else "",
        "disputeStatus": dispute_status,
        "contextualInformation": contextual_info[:1000],
        "datasetId": dataset_id,
        "openPaymentsProfileUrl": profile_url,
    }


def build_conditions(
    payment_type: str,
    manufacturer: str,
    state: str,
    city: str,
    last_name: str,
    hospital: str,
    specialty: str,
    product_name: str,
    nature: str,
    npi_numbers: list[str],
) -> list[dict[str, Any]]:
    conds: list[dict[str, Any]] = []

    if npi_numbers:
        npi_prop = (
            "physician_npi"
            if payment_type == "ownership"
            else ("principal_investigator_1_npi" if payment_type == "research" else "covered_recipient_npi")
        )
        if len(npi_numbers) == 1:
            conds.append({"property": npi_prop, "value": npi_numbers[0], "operator": "="})
        else:
            conds.append({"property": npi_prop, "value": npi_numbers, "operator": "in"})
        return conds

    if manufacturer:
        conds.append({
            "property": "applicable_manufacturer_or_applicable_gpo_making_payment_name",
            "value": manufacturer,
            "operator": "contains",
        })
    if state and len(state) == 2:
        conds.append({"property": "recipient_state", "value": state, "operator": "="})
    if city:
        conds.append({"property": "recipient_city", "value": city, "operator": "contains"})
    if last_name:
        ln_prop = (
            "physician_last_name"
            if payment_type == "ownership"
            else ("principal_investigator_1_last_name" if payment_type == "research" else "covered_recipient_last_name")
        )
        conds.append({"property": ln_prop, "value": last_name, "operator": "contains"})
    if hospital and payment_type != "ownership":
        conds.append({"property": "teaching_hospital_name", "value": hospital, "operator": "contains"})
    if specialty:
        sp_prop = (
            "physician_specialty"
            if payment_type == "ownership"
            else ("principal_investigator_1_specialty_1" if payment_type == "research" else "covered_recipient_specialty_1")
        )
        conds.append({"property": sp_prop, "value": specialty, "operator": "contains"})
    if product_name and payment_type != "ownership":
        conds.append({
            "property": "name_of_drug_or_biological_or_device_or_medical_supply_1",
            "value": product_name,
            "operator": "contains",
        })
    if nature and payment_type == "general":
        conds.append({
            "property": "nature_of_payment_or_transfer_of_value",
            "value": nature,
            "operator": "contains",
        })

    return conds


async def query_cms_datastore(
    client: httpx.AsyncClient,
    dataset_id: str,
    conditions: list[dict[str, Any]],
    limit: int,
    offset: int,
) -> dict[str, Any] | None:
    url = f"{DATASTORE_QUERY_BASE}/{dataset_id}/0"
    body: dict[str, Any] = {
        "limit": limit,
        "offset": offset,
        "keys": True,
        "count": True,
        "results": True,
        "schema": False,
    }
    if conditions:
        body["conditions"] = conditions

    for attempt in range(1, 4):
        try:
            resp = await client.post(url, json=body)
            if resp.status_code in {429, 500, 502, 503, 504}:
                await asyncio.sleep(2.0 * attempt)
                continue
            if resp.status_code == 400:
                Actor.log.warning(f"CMS Open Payments returned 400 Bad Request: {resp.text[:350]}")
                return None
            resp.raise_for_status()
            payload = resp.json()
            return payload if isinstance(payload, dict) else None
        except Exception as exc:
            if attempt == 3:
                Actor.log.warning(f"CMS Open Payments datastore query failed: {exc}")
                return None
            await asyncio.sleep(1.5 * attempt)
    return None


async def main() -> None:
    async with Actor:
        actor_input = await Actor.get_input() or {}

        payment_type = clean_str(actor_input.get("paymentType")).lower() or "general"
        if payment_type not in {"general", "research", "ownership"}:
            payment_type = "general"

        program_year = clean_str(actor_input.get("programYear")).lower() or "latest"
        manufacturer = clean_str(actor_input.get("manufacturerName"))
        state = clean_str(actor_input.get("recipientState")).upper()
        city = clean_str(actor_input.get("recipientCity"))
        last_name = clean_str(actor_input.get("recipientLastName"))
        hospital = clean_str(actor_input.get("teachingHospitalName"))
        specialty = clean_str(actor_input.get("specialty"))
        product_name = clean_str(actor_input.get("productName"))
        nature = clean_str(actor_input.get("natureOfPayment"))
        min_amount = max(0.0, to_float_opt(actor_input.get("minAmountUsd")) or 0.0)

        raw_npis = actor_input.get("npiNumbers")
        npi_numbers: list[str] = []
        seen_npis: set[str] = set()
        if isinstance(raw_npis, list):
            for entry in raw_npis:
                digits = re.sub(r"\D", "", str(entry or ""))
                if len(digits) == 10 and digits not in seen_npis:
                    seen_npis.add(digits)
                    npi_numbers.append(digits)

        sort_by = clean_str(actor_input.get("sortBy")).lower() or "amount_desc"
        if sort_by not in {"amount_desc", "date_desc", "manufacturer_asc"}:
            sort_by = "amount_desc"

        max_items = max(1, min(to_int(actor_input.get("maxItems"), 100), 2000))

        headers = {
            "User-Agent": "US-CMS-Open-Payments-Extractor/1.0 (+https://apify.com)",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

        records: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        total_available = 0

        async with httpx.AsyncClient(timeout=45.0, follow_redirects=True, headers=headers) as client:
            dataset_id, resolved_year, dataset_title = await resolve_dataset_id(client, payment_type, program_year)
            if not dataset_id:
                Actor.log.error(f"Could not resolve CMS Open Payments dataset ID for type={payment_type}, year={program_year}.")
                return

            Actor.log.info(f"Resolved CMS Open Payments dataset: '{dataset_title}' (id={dataset_id}, year={resolved_year})")

            conditions = build_conditions(
                payment_type=payment_type,
                manufacturer=manufacturer,
                state=state,
                city=city,
                last_name=last_name,
                hospital=hospital,
                specialty=specialty,
                product_name=product_name,
                nature=nature,
                npi_numbers=npi_numbers[:50],
            )

            needs_wide_pool = bool(min_amount > 0 or sort_by in {"amount_desc", "date_desc"})
            target_pool = min(2000, max(max_items * 3, 300)) if needs_wide_pool else max_items
            page_size = min(500, max(100, target_pool))
            max_pages = min(8, (target_pool + page_size - 1) // page_size)

            for page_idx in range(max_pages):
                offset = page_idx * page_size
                payload = await query_cms_datastore(client, dataset_id, conditions, limit=page_size, offset=offset)
                if not payload:
                    break

                if page_idx == 0:
                    total_available = to_int(payload.get("count"), 0)

                rows = payload.get("results")
                if not isinstance(rows, list) or not rows:
                    break

                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    rec = transform_record(row, payment_type, resolved_year, dataset_id)
                    dedup_key = rec["recordId"] or f"{rec['recipientNpi']}:{rec['manufacturerName']}:{rec['paymentDate']}:{rec['amountUsd']}"
                    if dedup_key in seen_ids:
                        continue
                    seen_ids.add(dedup_key)
                    records.append(rec)

                if len(records) >= target_pool or len(rows) < page_size:
                    break
                await asyncio.sleep(0.35)

        filtered: list[dict[str, Any]] = []
        for rec in records:
            if min_amount > 0 and (rec.get("amountUsd") or 0.0) < min_amount:
                continue
            filtered.append(rec)

        if sort_by == "date_desc":
            filtered.sort(key=lambda r: (r.get("paymentDate") or "", r.get("amountUsd") or 0.0), reverse=True)
        elif sort_by == "manufacturer_asc":
            filtered.sort(key=lambda r: ((r.get("manufacturerName") or "").lower(), -(r.get("amountUsd") or 0.0)))
        else:
            filtered.sort(key=lambda r: (r.get("amountUsd") or 0.0, r.get("paymentDate") or ""), reverse=True)

        final_records = filtered[:max_items]

        chunk_size = 200
        for i in range(0, len(final_records), chunk_size):
            await Actor.push_data(final_records[i : i + chunk_size])

        Actor.log.info(
            f"Extraction complete: year={resolved_year}, type={payment_type}, total_matches={total_available}, scanned={len(records)}, matched={len(filtered)}, exported={len(final_records)} Open Payments records."
        )
