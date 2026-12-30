"""
Colorado / Multi-State Fire Perimeter Find Duplicate Perimeters & Provenance Script
-----------------------------------------------------------------------------------

Identifies duplicate or overlapping fire perimeter records across multiple datasets,
normalizes fire names, and assigns a common provenance ID to groups representing
the same fire event. Outputs a provenance tracking table.
"""

import sys
import os
import re
from pathlib import Path

# Anchor to workspace root (COLORADO_FIRE/)
WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.append(str(WORKSPACE_ROOT))

import arcpy
from collections import defaultdict
from difflib import SequenceMatcher
from PATHS import PerimeterPaths as SFP
from production_pipeline.fire_config import state_abbr

arcpy.env.workspace = SFP.SFP.SCRATCH_GDB
arcpy.env.overwriteOutput = True


def normalize_label(label_str):
    """Normalizes fire names by stripping common suffixes and non-alphanumeric characters."""
    if not label_str:
        return ""
    label_new = label_str.strip()
    # Strip trailing "wfu", "fire", or "wildfire"
    label_new = re.sub(r'\s+(wfu|(wild)?fire)$', '', label_new, flags=re.IGNORECASE)
    # Remove trailing prescribed fire unit numbers like "UNIT 2", "U2", "UNIT2"
    label_new = re.sub(r'\s+U(NIT)?[\s\w\-\\/]*$', '', label_new, flags=re.IGNORECASE)
    # Remove all non-alphanumeric characters
    label_new = re.sub(r'[^A-Za-z0-9]', '', label_new)
    return label_new.upper()


def label_similarity(a, b):
    """Returns string similarity ratio between two normalized labels."""
    return SequenceMatcher(None, a, b).ratio()


def find_root(node, parent):
    """Union-Find helper: Finds root parent of a node with path compression."""
    while parent[node] != node:
        parent[node] = parent[parent[node]]
        node = parent[node]
    return node


def union(a, b, parent):
    """Union-Find helper: Merges two components."""
    ra, rb = find_root(a, parent), find_root(b, parent)
    if ra != rb:
        parent[rb] = ra


def extract_month_day(val):
    """Safely extracts (month, day) integers from datetime or string formats."""
    if not val:
        return None, None
    if hasattr(val, 'month') and hasattr(val, 'day'):
        return val.month, val.day
    if isinstance(val, str) and '/' in val:
        try:
            parts = val.split('/')
            return int(parts[0]), int(parts[1])
        except (ValueError, IndexError):
            pass
    return None, None


def run_duplicate_tagging(input_fc=None, target_state=state_abbr):
    """
    Main execution function for Step 2.
    Accepts raw merged feature class path and returns path to tagged output feature class.
    """
    if input_fc is None:
        input_fc = os.path.join(SFP.SCRATCH_GDB, f'raw_{target_state}_Fire_Perimeters_duplicates')

    if not arcpy.Exists(input_fc):
        raise FileNotFoundError(f"Input feature class not found: {input_fc}")

    temp_copy = os.path.join(SFP.SCRATCH_GDB, f'wrk_fires_start_{target_state}')
    final_output = os.path.join(SFP.SCRATCH_GDB, f'duplication_check_output_{target_state}')

    print(f"Starting duplicate tagging on: {input_fc}...", flush=True)
    arcpy.CopyFeatures_management(input_fc, temp_copy)
    oid_field = [f.name for f in arcpy.ListFields(temp_copy) if f.type == "OID"][0]

    # Clean unnamed string attributes to NULL
    print("Replacing unnamed attributes with NULL...", flush=True)
    string_fields = [f.name for f in arcpy.ListFields(temp_copy) if f.type == "String"]
    with arcpy.da.UpdateCursor(temp_copy, string_fields) as cursor:
        for row in cursor:
            new_row = [
                None if isinstance(v, str) and v.strip().upper() in ["UNKNOWN", "UNNAMED", "UNK", "N/A"] else v
                for v in row
            ]
            cursor.updateRow(new_row)

    # Ensure grouping and provenance fields exist
    group_prox = "group_prox"
    group_name = "group_name"
    group_date = "group_date"
    true_duplicate_field = "True_Duplicate"
    norm_label = "Norm_Label"
    provenance_field = "Provenance_ID"

    add_fields = [
        (group_prox, "LONG"),
        (group_name, "LONG"),
        (group_date, "LONG"),
        (true_duplicate_field, "LONG"),
        (norm_label, "TEXT"),
        (provenance_field, "TEXT")
    ]

    existing = [f.name for f in arcpy.ListFields(temp_copy)]
    for fld, fld_type in add_fields:
        if fld not in existing:
            if fld_type == "TEXT":
                arcpy.AddField_management(temp_copy, fld, fld_type, field_length=100)
            else:
                arcpy.AddField_management(temp_copy, fld, fld_type)

    # Build proximity-based groups (500m near table within same year)
    near_table = os.path.join("in_memory", "near_table")
    arcpy.GenerateNearTable_analysis(temp_copy, temp_copy, near_table, "500 Meters", "NO_LOCATION", "NO_ANGLE", "ALL",
                                     0)
    print(f"Generated near table: {arcpy.GetCount_management(near_table)[0]} proximity pairs", flush=True)

    oid_to_year = {row[0]: row[1] for row in arcpy.da.SearchCursor(temp_copy, [oid_field, "n_Year"])}

    # Build adjacency list with same-year constraint
    adj = defaultdict(set)
    with arcpy.da.SearchCursor(near_table, ["IN_FID", "NEAR_FID"]) as cursor:
        for in_fid, near_fid in cursor:
            if in_fid != near_fid and oid_to_year.get(in_fid) == oid_to_year.get(near_fid):
                adj[in_fid].add(near_fid)
                adj[near_fid].add(in_fid)

    all_oids = set(adj.keys())
    parent = {oid: oid for oid in all_oids}
    for a in all_oids:
        for b in adj[a]:
            union(a, b, parent)

    root_to_group = {}
    group_counter = 1
    oid_to_group = {}

    for oid in all_oids:
        root = find_root(oid, parent)
        if root not in root_to_group:
            root_to_group[root] = group_counter
            group_counter += 1
        oid_to_group[oid] = root_to_group[root]

    with arcpy.da.UpdateCursor(temp_copy, [oid_field, group_prox]) as cursor:
        for row in cursor:
            group_id = oid_to_group.get(row[0])
            if group_id:
                row[1] = group_id
                cursor.updateRow(row)

    # Populate normalized labels & group by label similarity (> 0.85 ratio)
    with arcpy.da.UpdateCursor(temp_copy, ["n_Fire_Label", norm_label]) as cursor:
        for row in cursor:
            row[1] = normalize_label(row[0])
            cursor.updateRow(row)

    print("Grouping perimeters by proximity and normalized label...", flush=True)
    name_match_groups = defaultdict(list)
    with arcpy.da.SearchCursor(temp_copy, [oid_field, group_prox, norm_label]) as cursor:
        for oid, group, label in cursor:
            if group is not None and label:
                name_match_groups[group].append((oid, label))

    group_id_counter = 1
    name_match_dict = {}

    for key, oid_label_list in name_match_groups.items():
        clusters = []
        for oid, label in oid_label_list:
            placed = False
            for cluster in clusters:
                if label_similarity(label, cluster[0][1]) > 0.85:
                    cluster.append((oid, label))
                    placed = True
                    break
            if not placed:
                clusters.append([(oid, label)])

        for cluster in clusters:
            for oid, _ in cluster:
                name_match_dict[oid] = group_id_counter
            group_id_counter += 1

    with arcpy.da.UpdateCursor(temp_copy, [oid_field, group_name]) as cursor:
        for row in cursor:
            row[1] = name_match_dict.get(row[0])
            cursor.updateRow(row)

    # Group by proximity and matching start date (month and day from n_StartDate)
    print("Grouping perimeters by proximity and n_StartDate (month/day)...", flush=True)
    date_match_groups = defaultdict(list)
    with arcpy.da.SearchCursor(temp_copy, [oid_field, group_prox, "n_StartDate"]) as cursor:
        for oid, group, start_dt in cursor:
            if group is None or not start_dt:
                continue
            month, day = extract_month_day(start_dt)
            if month is not None and day is not None:
                date_match_groups[(group, month, day)].append(oid)

    oid_to_group_date = {}
    group_date_id_counter = 1

    for key, oid_list in date_match_groups.items():
        for oid in oid_list:
            oid_to_group_date[oid] = group_date_id_counter
        group_date_id_counter += 1

    with arcpy.da.UpdateCursor(temp_copy, [oid_field, group_date]) as cursor:
        for row in cursor:
            row[1] = oid_to_group_date.get(row[0])
            cursor.updateRow(row)

    print("Consolidating duplicate groups....", flush=True)
    duplicate_groups = defaultdict(list)
    with arcpy.da.SearchCursor(temp_copy, [oid_field, group_prox, group_name, group_date]) as cursor:
        for oid, group, name, date in cursor:
            if group is None:
                continue
            if name is not None:
                duplicate_groups[('name', group, name)].append(oid)
            if date is not None:
                duplicate_groups[('date', group, date)].append(oid)

    oid_to_dupl = {}
    dupl_id_counter = 1

    for key, oid_list in duplicate_groups.items():
        for oid in oid_list:
            if oid not in oid_to_dupl:
                oid_to_dupl[oid] = dupl_id_counter
        dupl_id_counter += 1

    with arcpy.da.UpdateCursor(temp_copy, [oid_field, true_duplicate_field]) as cursor:
        for row in cursor:
            dupl_val = oid_to_dupl.get(row[0])
            if dupl_val:
                row[1] = dupl_val
                cursor.updateRow(row)

    # Assign Provenance_ID (YYYY + 4-digit counter as STRING)
    print("Assigning numeric Provenance_IDs...", flush=True)
    dup_id_map = {}
    counter = 1
    with arcpy.da.UpdateCursor(temp_copy, [true_duplicate_field, "n_Year", provenance_field]) as cursor:
        for true_dup, year, prov_id in cursor:
            if prov_id:
                continue

            yr_str = str(year) if year else "9999"
            if true_dup is not None:
                if true_dup not in dup_id_map:
                    dup_id_map[true_dup] = counter
                    counter += 1
                new_prov_str = f"{yr_str}{dup_id_map[true_dup]:04d}"
            else:
                new_prov_str = f"{yr_str}{counter:04d}"
                counter += 1

            cursor.updateRow((true_dup, year, new_prov_str))

    # Build Master Provenance Table in SFP.FINAL_GDB
    target_prov_table = os.path.join(SFP.FINAL_GDB, f"Fire_Perimeter_Provenance_{target_state}")
    print(f"Creating provenance table at: {target_prov_table}...", flush=True)

    if arcpy.Exists(target_prov_table):
        arcpy.Delete_management(target_prov_table)

    arcpy.CreateTable_management(SFP.FINAL_GDB, os.path.basename(target_prov_table))
    arcpy.AddField_management(target_prov_table, "Provenance_ID", "TEXT", 25)
    arcpy.AddField_management(target_prov_table, "Original_ID", "TEXT", 100)
    arcpy.AddField_management(target_prov_table, "Source", "TEXT", 50)
    arcpy.AddField_management(target_prov_table, "Norm_Label", "TEXT", 100)
    arcpy.AddField_management(target_prov_table, "Fire_Year", "SHORT")

    with arcpy.da.SearchCursor(temp_copy,
                               [provenance_field, "n_SourceID", "n_Source", "n_Fire_Label", "n_Year"]) as search_cursor, \
            arcpy.da.InsertCursor(target_prov_table, ["Provenance_ID", "Original_ID", "Source", "Norm_Label",
                                                      "Fire_Year"]) as insert_cursor:
        for pid, sid, source, label, year in search_cursor:
            update_label = normalize_label(label)
            insert_cursor.insertRow((str(pid), str(sid), source, update_label, year))

    arcpy.CopyFeatures_management(temp_copy, final_output)
    arcpy.Delete_management(temp_copy)
    print(f"Saved duplicate-tagged output to: {final_output}", flush=True)

    return final_output


if __name__ == "__main__":
    run_duplicate_tagging()
