"""
s4_enrich_dates_from_incidents.py
Step 4: Enrich Missing Dates & Fire Causes from Incident Point REST Service
Runs on finalized, deduplicated perimeters. Spatially joins buffered perimeters
with the WFIGS Incident Points REST service and applies strict boolean matching
rules (Temporal Anchor + Name Similarity > 0.85 OR Exact StartDate) to backfill
missing StartDate, EndDate, and Fire_Cause attributes.
"""

import os
import re
import sys
from datetime import datetime as dt
from difflib import SequenceMatcher
from pathlib import Path
import arcpy

# Anchor workspace root (COLORADO_FIRE/) to import PATHS
WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.append(str(WORKSPACE_ROOT))

from PATHS import PerimeterPaths as SFP
from production_pipeline.fire_config import state_abbr

# Standard IRWIN / WFIGS domain mapping for FireCauseID integers
CAUSE_DOMAIN_MAP = {
    1: "Human",
    2: "Natural",
    3: "Undetermined",
    "1": "Human",
    "2": "Natural",
    "3": "Undetermined"
}

GENERIC_NAMES = {"", "UNKNOWN", "UNNAMED", "UNK", "NA", "NONE", "INCIDENT"}


def normalize_label(label_str):
    """Normalizes fire names identically to Step 2 (strips suffixes and non-alphanumerics)."""
    if not label_str:
        return ""
    label_new = str(label_str).strip()
    if label_new.upper() in GENERIC_NAMES:
        return ""
    # Strip trailing "wfu", "fire", or "wildfire"
    label_new = re.sub(r'\s+(wfu|(wild)?fire)$', '', label_new, flags=re.IGNORECASE)
    # Remove trailing prescribed fire unit numbers like "UNIT 2", "U2", "UNIT2"
    label_new = re.sub(r'\s+U(NIT)?[\s\w\-\\/]*$', '', label_new, flags=re.IGNORECASE)
    # Remove all non-alphanumeric characters
    label_new = re.sub(r'[^A-Za-z0-9]', '', label_new)
    return label_new.upper()


def label_similarity(a, b):
    """Returns string similarity ratio between two normalized labels."""
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def parse_to_date_obj(val):
    """Safely converts string, epoch ms, or datetime objects to a Python date object."""
    if val is None or val == "":
        return None
    if hasattr(val, "date"):
        return val.date()
    if isinstance(val, (int, float)) and val > 100000000:
        try:
            return dt.utcfromtimestamp(val / 1000.0).date()
        except Exception:
            return None

    val_str = str(val).strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%Y/%m/%d"):
        try:
            return dt.strptime(val_str[:10], fmt).date()
        except Exception:
            continue
    return None


def format_date_val(date_obj, as_datetime=False):
    """Formats date object as datetime (for DATE fields) or YYYY-MM-DD string (for TEXT fields)."""
    if not date_obj:
        return None
    if as_datetime:
        return dt(date_obj.year, date_obj.month, date_obj.day)
    return date_obj.strftime("%Y-%m-%d")


def validate_date_pair(start_val, end_val, perimeter_year=None, existing_start=None):
    """
    Validates candidate start/end dates against perimeter year and maximum duration.
    Prevents historical perimeters from inheriting dates from modern incidents.
    """
    start_dt = parse_to_date_obj(start_val)
    end_dt = parse_to_date_obj(end_val)
    cur_start_dt = parse_to_date_obj(existing_start)

    ref_year = perimeter_year or (cur_start_dt.year if cur_start_dt else None)

    # Candidate start date must match the reference fire year
    if start_dt and ref_year and start_dt.year != ref_year:
        start_dt = None

    effective_start = cur_start_dt or start_dt

    if end_dt:
        # Reject end dates preceding the start date
        if effective_start and end_dt < effective_start:
            end_dt = None
        # Reject end dates outside [ref_year, ref_year + 1] (allows Dec -> Jan winter rollover only)
        elif ref_year and (end_dt.year < ref_year or end_dt.year > ref_year + 1):
            end_dt = None
        # Reject implausible multi-year durations (> 365 days)
        elif effective_start and (end_dt - effective_start).days > 365:
            end_dt = None

    return start_dt, end_dt


def run_date_enrichment(input_fc=None, incident_fc=SFP.INCIDENTS_DWNLD, buffer_meters=2500, target_state=state_abbr):
    """
    Spatially joins buffered finalized perimeters with the WFIGS incident point REST service
    and backfills missing StartDate, EndDate, and Fire_Cause attributes using strict match gates.
    """
    target_fc = input_fc or os.path.join(SFP.FINAL_GDB, f"Fire_Perimeters_{target_state}")

    print("--> Starting incident REST service date and cause enrichment...", flush=True)

    if not target_fc or not arcpy.Exists(target_fc):
        print(f"--> [Warning] Target perimeter feature class '{target_fc}' does not exist. Skipping.", flush=True)
        return target_fc

    if not incident_fc or not arcpy.Exists(incident_fc):
        print(f"--> [Warning] Cached incident feature class '{incident_fc}' does not exist. Skipping enrichment.",
              flush=True)
        return target_fc

    # Determine primary key OID field
    desc = arcpy.Describe(target_fc)
    oid_field = desc.OIDFieldName
    field_types = {f.name: f.type for f in desc.fields}
    start_is_date = field_types.get("StartDate") == "Date"
    end_is_date = field_types.get("EndDate") == "Date"

    # Create temporary buffered perimeter layer for spatial join
    buffered_perims = r"memory\buffered_perims"
    spatial_join_fc = r"memory\spatial_join_incidents"

    arcpy.analysis.Buffer(target_fc, buffered_perims, f"{buffer_meters} Meters")
    arcpy.analysis.SpatialJoin(
        target_features=buffered_perims,
        join_features=incident_fc,
        out_feature_class=spatial_join_fc,
        join_operation="JOIN_ONE_TO_MANY",
        join_type="KEEP_COMMON",
        match_option="INTERSECTS"
    )

    sj_fields = [f.name for f in arcpy.ListFields(spatial_join_fc)]

    # Identify joined incident fields dynamically
    sj_lower = {f.lower(): f for f in sj_fields}
    point_name_fld = next((sj_lower[c] for c in ["incidentname", "fire_name"] if c in sj_lower), None)
    point_cause_fld = next((sj_lower[c] for c in ["firecause", "firecauseid"] if c in sj_lower), None)
    point_start_fld = next((sj_lower[c] for c in ["firediscoverydatetime", "poly_incid", "startdate"] if c in sj_lower), None)
    point_contain_fld = next((sj_lower[c] for c in ["containmentdatetime"] if c in sj_lower), None)
    point_control_fld = next((sj_lower[c] for c in ["controldatetime"] if c in sj_lower), None)
    point_fireout_fld = next((sj_lower[c] for c in ["fireoutdatetime"] if c in sj_lower), None)

    # Read joined candidates using dynamic field index dict (f_idx)
    target_oid_fld = "TARGET_FID" if "TARGET_FID" in sj_fields else (
        "JOIN_FID" if "JOIN_FID" in sj_fields else oid_field
    )

    read_fields = [target_oid_fld, "Fire_Label", "Fire_Cause", "Year", "StartDate", "EndDate"]
    for fld in [point_name_fld, point_cause_fld, point_start_fld, point_contain_fld, point_control_fld, point_fireout_fld]:
        if fld:
            read_fields.append(fld)

    candidates_by_oid = {}

    with arcpy.da.SearchCursor(spatial_join_fc, read_fields) as cursor:
        f_idx = {name: i for i, name in enumerate(cursor.fields)}

        for row in cursor:
            target_oid = row[0]
            if target_oid is None:
                continue

            inc_name = row[f_idx[point_name_fld]] if point_name_fld else None
            raw_cause = row[f_idx[point_cause_fld]] if point_cause_fld else None
            inc_cause = CAUSE_DOMAIN_MAP.get(raw_cause, raw_cause) if raw_cause is not None else None

            inc_start = row[f_idx[point_start_fld]] if point_start_fld else None
            inc_contain = row[f_idx[point_contain_fld]] if point_contain_fld else None
            inc_control = row[f_idx[point_control_fld]] if point_control_fld else None
            inc_fireout = row[f_idx[point_fireout_fld]] if point_fireout_fld else None

            if target_oid not in candidates_by_oid:
                candidates_by_oid[target_oid] = []

            if inc_contain:
                choose_end = inc_contain
                chosen_end_type = "Containment"
            elif inc_control:
                choose_end = inc_control
                chosen_end_type = "Control"
            elif inc_fireout:
                choose_end = inc_fireout
                chosen_end_type = "Control"
            else:
                choose_end = None
                chosen_end_type = None

            candidates_by_oid[target_oid].append({
                "inc_name": inc_name,
                "inc_cause": inc_cause,
                "inc_start": inc_start,
                "inc_end": choose_end,
                "inc_end_type": chosen_end_type
            })

    # Clean up intermediate layers
    arcpy.Delete_management(buffered_perims)
    arcpy.Delete_management(spatial_join_fc)

    # Perform UpdateCursor backfilling on target_fc
    enriched_start_count = 0
    enriched_end_count = 0
    enriched_cause_count = 0

    update_fields = [
        oid_field,      # 0
        "Fire_Label",   # 1
        "Fire_Cause",   # 2
        "Year",         # 3
        "StartDate",    # 4
        "EndDate",      # 5
        "EndType",      # 6
        "Fire_Type"     # 7
    ]

    with arcpy.da.UpdateCursor(target_fc, update_fields) as cursor:
        for row in cursor:
            oid, perim_label, perim_cause, perim_year, cur_start, cur_end, cur_end_type, fire_type = row

            # Skip if all fields are already populated
            if cur_start and cur_end and perim_cause:
                continue

            candidates = candidates_by_oid.get(oid, [])
            if not candidates:
                continue

            cur_start_dt = parse_to_date_obj(cur_start)
            ref_year = perim_year or (cur_start_dt.year if cur_start_dt else None)
            norm_perim_name = normalize_label(perim_label)

            qualified_matches = []

            for cand in candidates:
                cand_start_dt = parse_to_date_obj(cand["inc_start"])
                cand_end_dt = parse_to_date_obj(cand["inc_end"])
                cand_year = cand_start_dt.year if cand_start_dt else (cand_end_dt.year if cand_end_dt else None)

                # GATE 1: Mandatory Temporal Anchor
                # If perimeter has a known year, candidate incident MUST belong to that fire year
                if ref_year is not None:
                    if cand_year is None or cand_year != ref_year:
                        continue

                # GATE 2: Identity Gate (Step 2 Rule: Name Similarity > 0.85 OR Exact StartDate Match)
                norm_inc_name = normalize_label(cand["inc_name"])
                sim_ratio = label_similarity(norm_perim_name, norm_inc_name)
                name_match = (norm_perim_name != "" and norm_inc_name != "" and sim_ratio > 0.85)

                date_match = (
                    cur_start_dt is not None
                    and cand_start_dt is not None
                    and cur_start_dt == cand_start_dt
                )

                if not (name_match or date_match):
                    continue

                # GATE 3: Validate date pair integrity and max 365-day duration
                valid_start, valid_end = validate_date_pair(
                    start_val=cand["inc_start"],
                    end_val=cand["inc_end"],
                    perimeter_year=ref_year,
                    existing_start=cur_start
                )

                # Keep candidate only if it actually provides at least one valid new attribute
                provides_start = (cur_start is None or cur_start == "") and valid_start is not None
                provides_end = (cur_end is None or cur_end == "") and valid_end is not None
                provides_cause = (perim_cause is None or perim_cause == "") and bool(cand.get("inc_cause"))

                if provides_start or provides_end or provides_cause:
                    qualified_matches.append({
                        "sim_ratio": sim_ratio,
                        "date_match": date_match,
                        "valid_start": valid_start,
                        "valid_end": valid_end,
                        "inc_end_type": cand.get("inc_end_type"),
                        "inc_cause": cand.get("inc_cause")
                    })

            if not qualified_matches:
                continue

            # Rank qualified matches by name similarity first, then exact date match
            qualified_matches.sort(key=lambda m: (m["sim_ratio"], m["date_match"]), reverse=True)
            best = qualified_matches[0]

            updated = False

            if (cur_start is None or cur_start == "") and best["valid_start"]:
                row[4] = format_date_val(best["valid_start"], as_datetime=start_is_date)
                if not perim_year:
                    row[3] = best["valid_start"].year
                enriched_start_count += 1
                updated = True

            if (cur_end is None or cur_end == "") and best["valid_end"]:
                row[5] = format_date_val(best["valid_end"], as_datetime=end_is_date)
                if cur_end_type is None or cur_end_type == "":
                    row[6] = "Prescribed Fire" if fire_type == "Prescribed Fire" else (
                                best.get("inc_end_type") or "Containment")
                enriched_end_count += 1
                updated = True

            if (perim_cause is None or perim_cause == "") and best["inc_cause"]:
                row[2] = str(best["inc_cause"])
                enriched_cause_count += 1
                updated = True

            if updated:
                cursor.updateRow(row)

    print(f"--> [Complete] Backfilled {enriched_start_count} start dates, "
          f"{enriched_end_count} end dates, and {enriched_cause_count} fire causes.", flush=True)

    return target_fc


if __name__ == "__main__":
    run_date_enrichment(target_state=state_abbr)
