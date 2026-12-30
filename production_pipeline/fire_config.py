from PATHS import INPUTS
from datetime import datetime, date

dt_start = 1984  # START DATE for filter (inclusive)
dt_end = 2026  # END DATE for filter (exclusive)

state_abbr = "WY"  # Perimeter intersect state
force_refresh = False  # Set True to re-download raw REST services into RAW_CACHE_GDB

# Pre-compiled lookup constants for fast filtering
UNNAMED_SET = {'UNNAMED', 'UNKNOWN', 'NONE', 'NULL', ''}
DATE_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%m/%d/%Y", "%Y/%m/%d", "%m/%d/%Y %H:%M:%S")


# --- Helper & Parsing Functions ---

def parse_to_datetime(val):
    """Internal helper: Parses input value to datetime object or returns None."""
    if val is None or val == "":
        return None
    if isinstance(val, (datetime, date)):
        return val if val.year > 1900 else None

    val_str = str(val).strip()
    for fmt in DATE_FORMATS:
        try:
            parsed = datetime.strptime(val_str, fmt)
            if parsed.year > 1900:
                return parsed
        except ValueError:
            continue
    return None


def safe_date(val):
    """Converts input (datetime, string, or Esri Date) to clean MM/DD/YYYY string."""
    dt_obj = parse_to_datetime(val)
    return f"{dt_obj.month:02d}/{dt_obj.day:02d}/{dt_obj.year}" if dt_obj else None


def extract_year(val):
    """Safely extracts integer year without throwing attribute errors."""
    if val is None or val == "":
        return None
    if hasattr(val, "year") and val.year > 1900:
        return int(val.year)

    dt_obj = parse_to_datetime(val)
    if dt_obj:
        return int(dt_obj.year)

    try:
        y = int(str(val).strip()[:4])
        return y if 1900 <= y <= 2100 else None
    except (ValueError, TypeError):
        return None


def parse_mtbs_date(month, day, year):
    """Constructs a clean MM/DD/YYYY string from MTBS integer fields safely."""
    try:
        if not month or not day or not year:
            return None
        m, d, y = int(month), int(day), int(year)
        if 1 <= m <= 12 and 1 <= d <= 31 and y > 1900:
            return f"{m:02d}/{d:02d}/{y}"
        return None
    except (ValueError, TypeError):
        return None


def resolve_end_date_and_type(containment_val, control_val):
    """Prioritizes Containment over Control for WILDFIRE sources."""
    dt_contain = safe_date(containment_val)
    if dt_contain:
        return dt_contain, "Containment"

    dt_control = safe_date(control_val)
    if dt_control:
        return dt_control, "Control"

    return None, None


def get_wfigs_end_info(row):
    dt_contain = row.get('attr_ContainmentDateTime') or row.get('ContainmentDateTime')
    dt_control = row.get('attr_ControlDateTime') or row.get('ControlDateTime')
    is_rx = (row.get('attr_IncidentTypeCategory') or row.get('IncidentTypeCategory')) == 'RX'

    if is_rx:
        end_dt = safe_date(dt_control or dt_contain)
        end_type = "Prescribed Fire" if end_dt else None
        return end_dt, end_type
    else:
        return resolve_end_date_and_type(dt_contain, dt_control)


def safe_title(val):
    """Returns title-cased string if valid text exists, otherwise returns None."""
    if isinstance(val, str):
        cleaned = val.strip()
        if cleaned and cleaned.upper() not in UNNAMED_SET:
            return cleaned.title()
    return None


# --- Schema Definition ---

FINAL_FIELDS = {
    "n_Fire_ID": "TEXT",
    "n_Fire_Name": "TEXT",
    "n_Fire_Label": "TEXT",
    "n_Year": "LONG",
    "n_StartDate": "DATE",
    "n_EndDate": "DATE",
    "n_EndType": "TEXT",
    "n_GIS_Acres": "FLOAT",
    "n_Fire_Type": "TEXT",
    "n_Fire_Cause": "TEXT",
    "n_Agency": "TEXT",
    "n_Source": "TEXT",
    "n_SourceID": "TEXT",
    "n_Priority": "SHORT"
}

# --- Optimized Dataset Mappings ---

mtbs_mapping = {
    "n_Fire_ID": lambda r: r.get('fire_id'),
    "n_Fire_Name": lambda r: 'Unknown' if r.get('fire_name') in UNNAMED_SET else r['fire_name'],
    "n_Fire_Label": lambda r: safe_title(r.get('fire_name')),
    "n_Year": lambda r: extract_year(r.get('year')),
    "n_StartDate": lambda r: parse_mtbs_date(r.get('startmonth'), r.get('startday'), r.get('year')),
    "n_EndDate": lambda r: None,
    "n_EndType": lambda r: None,
    "n_GIS_Acres": lambda r: None,
    "n_Fire_Type": lambda r: r.get('fire_type'),
    "n_Fire_Cause": lambda r: None,
    "n_Agency": lambda r: None,
    "n_Source": lambda r: 'MTBS',
    "n_SourceID": lambda r: r.get('fire_id'),
    "n_Priority": lambda r: 1
}

wfigs_interagency_mapping = {
    "n_Fire_ID": lambda r: None,
    "n_Fire_Name": lambda r: r.get('poly_IncidentName') or r.get('IncidentName') or 'Unknown',
    "n_Fire_Label": lambda r: safe_title(r.get('poly_IncidentName') or r.get('IncidentName')),
    "n_Year": lambda r: extract_year(r.get('attr_FireDiscoveryDateTime') or r.get('FireDiscoveryDateTime')),
    "n_StartDate": lambda r: safe_date(r.get('attr_FireDiscoveryDateTime') or r.get('FireDiscoveryDateTime')),
    "n_EndDate": lambda r: get_wfigs_end_info(r)[0],
    "n_EndType": lambda r: get_wfigs_end_info(r)[1],
    "n_GIS_Acres": lambda r: None,
    "n_Fire_Type": lambda r: 'Prescribed Fire' if (r.get('attr_IncidentTypeCategory') or r.get(
        'IncidentTypeCategory')) == 'RX' else 'Wildfire',
    "n_Fire_Cause": lambda r: r.get('attr_FireCause') or None,
    "n_Agency": lambda r: r.get('attr_POOProtectingAgency') or r.get('POOProtectingAgency'),
    "n_Source": lambda r: 'WFIGS Interagency',
    "n_SourceID": lambda r: r.get('attr_UniqueFireIdentifier') or r.get('UniqueFireIdentifier'),
    "n_Priority": lambda r: 2
}

wfigs_historical_mapping = {
    "n_Fire_ID": lambda r: None,
    "n_Fire_Name": lambda r: r.get('INCIDENT') or 'Unknown',
    "n_Fire_Label": lambda r: safe_title(r.get('INCIDENT')),
    "n_Year": lambda r: extract_year(r.get('FIRE_YEAR')),
    "n_StartDate": lambda r: None,
    "n_EndDate": lambda r: None,
    "n_EndType": lambda r: None,
    "n_GIS_Acres": lambda r: None,
    "n_Fire_Type": lambda r: 'Wildfire' if r.get('FEATURE_CA') and str(r['FEATURE_CA']).startswith(
        'Wildfire') else 'Prescribed Fire',
    "n_Fire_Cause": lambda r: None,
    "n_Agency": lambda r: r.get('AGENCY'),
    "n_Source": lambda r: 'WFIGS Historical',
    "n_SourceID": lambda r: r.get('UNQE_FIRE_ID'),
    "n_Priority": lambda r: 3
}

geomac_mapping = {
    "n_Fire_ID": lambda r: None,
    "n_Fire_Name": lambda r: r.get('incidentname') or 'Unknown',
    "n_Fire_Label": lambda r: safe_title(r.get('incidentname')),
    "n_Year": lambda r: extract_year(r.get('fireyear')),
    "n_StartDate": lambda r: safe_date(r.get('perimeterdatetime')),
    "n_EndDate": lambda r: None,
    "n_EndType": lambda r: None,
    "n_GIS_Acres": lambda r: None,
    "n_Fire_Type": lambda r: 'Wildfire',
    "n_Fire_Cause": lambda r: None,
    "n_Agency": lambda r: r.get('agency'),
    "n_Source": lambda r: 'Geomac',
    "n_SourceID": lambda r: r.get('uniquefireidentifier'),
    "n_Priority": lambda r: 4
}

ifpers_mapping = {
    "n_Fire_ID": lambda r: None,
    "n_Fire_Name": lambda r: r.get('Name') or 'Unknown',
    "n_Fire_Label": lambda r: safe_title(r.get('Name')),
    "n_Year": lambda r: extract_year(r.get('InitiationDate')),
    "n_StartDate": lambda r: safe_date(r.get('InitiationDate')),
    "n_EndDate": lambda r: safe_date(r.get('CompletionDate')),
    "n_EndType": lambda r: 'Prescribed Fire' if safe_date(r.get('CompletionDate')) else None,
    "n_GIS_Acres": lambda r: None,
    "n_Fire_Type": lambda r: 'Prescribed Fire',
    "n_Fire_Cause": lambda r: 'Prescribed Fire',
    "n_Agency": lambda r: r.get('Agency'),
    "n_Source": lambda r: 'IFPERS Open Data',
    "n_SourceID": lambda r: r.get('ID'),
    "n_Priority": lambda r: 5
}

usfs_mapping = {
    "n_Fire_ID": lambda r: None,
    "n_Fire_Name": lambda r: r.get('name') or 'Unknown',
    "n_Fire_Label": lambda r: safe_title(r.get('name')),
    "n_Year": lambda r: extract_year(r.get('date_completed')),
    "n_StartDate": lambda r: safe_date(r.get('date_completed')),
    "n_EndDate": lambda r: safe_date(r.get('date_completed')),
    "n_EndType": lambda r: 'Prescribed Fire' if safe_date(r.get('date_completed')) else None,
    "n_GIS_Acres": lambda r: None,
    "n_Fire_Type": lambda r: 'Prescribed Fire',
    "n_Fire_Cause": lambda r: 'Prescribed Fire',
    "n_Agency": lambda r: 'USFS',
    "n_Source": lambda r: 'USFS FACTS',
    "n_SourceID": lambda r: r.get('event_cn'),
    "n_Priority": lambda r: 6
}

nfpors_mapping = {
    "n_Fire_ID": lambda r: None,
    "n_Fire_Name": lambda r: r.get('trt_nm') or 'Unknown',
    "n_Fire_Label": lambda r: safe_title(r.get('trt_nm')),
    "n_Year": lambda r: extract_year(r.get('act_comp_dt')),
    "n_StartDate": lambda r: safe_date(r.get('act_init_dt')),
    "n_EndDate": lambda r: safe_date(r.get('act_comp_dt')),
    "n_EndType": lambda r: 'Prescribed Fire',
    "n_GIS_Acres": lambda r: None,
    "n_Fire_Type": lambda r: 'Prescribed Fire',
    "n_Fire_Cause": lambda r: 'Prescribed Fire',
    "n_Agency": lambda r: r.get("agency") or "Unknown",
    "n_Source": lambda r: 'NFPORS',
    "n_SourceID": lambda r: r.get('trt_id'),
    "n_Priority": lambda r: 7
}

# --- Data Filters ---

nfpors_filter = (
    "type_name = 'Broadcast Burn' AND "
    "UPPER(trt_nm) NOT LIKE '%PILE%' AND "
    "UPPER(trt_nm) NOT LIKE '%PILING%' AND "
    "UPPER(trt_nm) NOT LIKE '%WILDFIRE%' AND "
    "UPPER(trt_nm) NOT LIKE '%FIRE USE%'"
)

ifpers_filter = (
    "Class = 'Actual Treatment' AND "
    "(Type = 'Broadcast' OR Type = 'Underburn')"
)

usfs_filter = (
    "DATE_COMPLETED IS NOT NULL AND "
    "ACTIVITY IN ("
    "'Broadcast Burning - Covers a majority of the unit', "
    "'Underburn - Low Intensity (Majority of Unit)'"
    ")"
)

# --- Source Registry ---

SOURCE_REGISTRY = [
    {"name": "mtbs", "input": INPUTS["mtbs"], "mapping": mtbs_mapping, "where_clause": None},
    {"name": "wfigs_interagency", "input": INPUTS["wfigs_inter"], "mapping": wfigs_interagency_mapping,
     "where_clause": None},
    {"name": "wfigs_historical", "input": INPUTS["wfigs_hist"], "mapping": wfigs_historical_mapping,
     "where_clause": None},
    {"name": "geomac", "input": INPUTS["geomac"], "mapping": geomac_mapping, "where_clause": None},
    {"name": "nfpors", "input": INPUTS["nfpors"], "mapping": nfpors_mapping, "where_clause": nfpors_filter},
    {"name": "ifpers", "input": INPUTS["ifpers"], "mapping": ifpers_mapping, "where_clause": ifpers_filter},
    {"name": "usfs", "input": INPUTS["usfs"], "mapping": usfs_mapping, "where_clause": usfs_filter}
]
