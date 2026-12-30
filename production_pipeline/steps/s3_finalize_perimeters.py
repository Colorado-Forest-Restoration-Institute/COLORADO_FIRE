"""
Finalize Colorado Fire Perimeter Updates

Purpose:
--------
This script finalizes the Colorado fire perimeter dataset by:
1. Selecting the "best" record for each set of duplicate fire perimeters
   using a defined field priority system.
2. Dissolving duplicates into a single perimeter with normalized attributes.
3. Assigning unique Fire IDs (MTBS-style IDs: CO + lat + lon + YYYYMMDD).
4. Calculating GIS Acres based on geometry.
5. Cleaning up fire names and labels.
6. Renaming/dropping fields to match the final schema.
7. Writing the cleaned dataset into the main geodatabase.

"""

import sys
import os
import re
from pathlib import Path
from collections import defaultdict
import arcpy

# Anchor workspace root (COLORADO_FIRE/) to import PATHS and fire_config
WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.append(str(WORKSPACE_ROOT))

from PATHS import PerimeterPaths as SFP
from production_pipeline.fire_config import FINAL_FIELDS, state_abbr

arcpy.env.overwriteOutput = True
arcpy.env.workspace = SFP.SCRATCH_GDB


def extract_month_day_str(start_val, fallback_counter):
    """
    Extracts 2-digit month and 2-digit day strings from n_StartDate.
    Falls back to zero-padded counter if date is missing or unparseable.
    Returns (month_str, day_str, updated_counter).
    """
    if start_val:
        if hasattr(start_val, 'month') and hasattr(start_val, 'day'):
            return f"{start_val.month:02d}", f"{start_val.day:02d}", fallback_counter

        if isinstance(start_val, str):
            if '-' in start_val:
                try:
                    parts = start_val[:10].split('-')
                    return f"{int(parts[1]):02d}", f"{int(parts[2]):02d}", fallback_counter
                except (ValueError, IndexError):
                    pass
            elif '/' in start_val:
                try:
                    parts = start_val.split('/')
                    return f"{int(parts[0]):02d}", f"{int(parts[1]):02d}", fallback_counter
                except (ValueError, IndexError):
                    pass

    m_str = f"{(fallback_counter % 100):02d}"
    d_str = f"{((fallback_counter + 1) % 100):02d}"
    return m_str, d_str, fallback_counter + 2


def run_finalization(input_fc=None, target_state=state_abbr):
    """
    Main execution function for Step 4.
    Consolidates attributes by duplicate priority, constructs Fire_ID, strips prefixes,
    and exports the final feature class to FINAL_PERIMETERS.
    """
    if input_fc is None:
        input_fc = os.path.join(SFP.SCRATCH_GDB, f'duplication_check_output_{target_state}')

    if not arcpy.Exists(input_fc):
        raise RuntimeError(f"ERROR: Input feature class {input_fc} does not exist!")

    final_output_fc = os.path.join(SFP.FINAL_GDB, f"Fire_Perimeters_{target_state}")

    dupl_lyr = 'true_dupl_lyr'
    if arcpy.Exists(dupl_lyr):
        arcpy.Delete_management(dupl_lyr)
    arcpy.MakeFeatureLayer_management(input_fc, dupl_lyr)

    print("Selecting best attribute data across duplicate groups...", flush=True)
    grouped_rows = defaultdict(list)
    fields_perimeters = list(FINAL_FIELDS.keys())
    all_fields = list(dict.fromkeys(["True_Duplicate", "n_Priority"] + fields_perimeters))

    with arcpy.da.SearchCursor(dupl_lyr, all_fields) as cursor:
        for row in cursor:
            flag_val = row[0]
            priority = row[1]
            field_values = dict(zip(all_fields[2:], row[2:]))

            if flag_val is not None:
                grouped_rows[flag_val].append({
                    "priority": priority,
                    **field_values
                })

    # Choose the best non_null source per intersect_group_field
    best_rows = []

    for intersect_group_field, rows in grouped_rows.items():
        sorted_rows = sorted(rows, key=lambda x: x["priority"] if x["priority"] is not None else float('inf'))
        chosen_values = {field: None for field in fields_perimeters}

        for field in fields_perimeters:
            for r in sorted_rows:
                n_value = r.get(field)
                if n_value not in [None, ""]:
                    chosen_values[field] = n_value
                    break

        merge_dict = {'True_Duplicate': intersect_group_field} | {'n_Priority': sorted_rows[0]['priority']} | chosen_values
        best_rows.append(merge_dict)

    update_lookup = {r["True_Duplicate"]: r for r in best_rows}
    fields_to_update = list(dict.fromkeys(["True_Duplicate", "n_Priority"] + fields_perimeters))

    # Use UpdateCursor to update the fields
    with arcpy.da.UpdateCursor(dupl_lyr, fields_to_update) as cursor:
        for row in cursor:
            print(f"Updating row True Duplicate: {row[0]}, {row[4]}, {row[5]}")
            intersect_group_field = row[0]
            if intersect_group_field not in update_lookup:
                continue

            update_row = update_lookup[intersect_group_field]
            try:
                for i, field in enumerate(fields_to_update[1:], start=1):
                    val = update_row.get(field)
                    if val in ["", ""]:
                        val = None

                    if val is None:
                        row[i] = None
                    elif field in ["n_Year", "n_Priority"]:
                        row[i] = int(val)
                    elif field == "n_GIS_Acres":
                        row[i] = float(val)
                    else:
                        row[i] = val

                cursor.updateRow(row)
            except Exception as e:
                print(f"⚠️ Error updating row with True_Duplicate = {intersect_group_field}: {e}")

    out_dissolve = os.path.join(SFP.SCRATCH_GDB, f"out_dissolve_{target_state}")
    print("Dissolving duplicate perimeters by Provenance_ID...", flush=True)
    dissolve_fields = list(dict.fromkeys(all_fields + ["Provenance_ID"]))
    arcpy.Dissolve_management(dupl_lyr, out_dissolve, dissolve_fields)

    oid_field = [f.name for f in arcpy.ListFields(out_dissolve) if f.type == "OID"][0]
    no_date_counter = 0

    print("Constructing 21-character Fire_IDs...", flush=True)
    with arcpy.da.UpdateCursor(out_dissolve, [oid_field, "SHAPE@", "n_Year", "n_StartDate", "n_Fire_ID"]) as cursor:
        for row in cursor:
            oid, shape, year, start_dt, fire_id = row

            if fire_id is not None and str(fire_id).strip() != "":
                continue    # Skip if MTBS ID exists

            centroid = shape.centroid
            lat_str = str(abs(centroid.Y)).replace(".", "")
            lon_str = str(abs(centroid.X)).replace(".", "")

            month_str, day_str, no_date_counter = extract_month_day_str(start_dt, no_date_counter)
            yr_str = str(year) if year else "9999"

            fire_id_str = f"{target_state}{lat_str[:6]}{lon_str[:5]}{yr_str}{month_str}{day_str}"
            row[4] = fire_id_str
            cursor.updateRow(row)

    print("Calculating GIS Acres...", flush=True)
    arcpy.CalculateField_management(out_dissolve, "n_GIS_Acres", "!shape.area@acres!", "PYTHON3")

    # Delete any rows without YEAR
    with arcpy.da.UpdateCursor(out_dissolve, ["n_Year"]) as cursor:
        for row in cursor:
            if row[0] is None:
                cursor.deleteRow()

    # Rename Fire NAME and LABEL
    print("Cleaning text labels and normalizing fire types...", flush=True)
    with arcpy.da.UpdateCursor(out_dissolve, ["n_Fire_Name", "n_Fire_Label", "n_Fire_Type"]) as cursor:
        for row in cursor:
            name, label, fire_type = row
            clean_name = re.sub(r'\s+U(NIT)?[\s\w\-\\/]*$', '', name, flags=re.IGNORECASE) if name else name
            clean_label = re.sub(r'\s+U(NIT)?[\s\w\-\\/]*$', '', label, flags=re.IGNORECASE) if label else label
            clean_type = "Wildfire" if fire_type == "Wildland Fire Use" else fire_type

            row[0] = clean_name
            row[1] = clean_label
            row[2] = clean_type
            cursor.updateRow(row)

    print("Renaming fields to strip 'n_' prefix...", flush=True)
    if arcpy.Exists(dupl_lyr):
        arcpy.Delete_management(dupl_lyr)
    arcpy.DeleteField_management(out_dissolve, 'n_Priority')
    fields = [f.name for f in arcpy.ListFields(out_dissolve)]
    keep_fields = ['objectid', 'shape', 'shape_length', 'shape_area', "provenance_id"]

    for old_field in fields:
        old_field_lower = old_field.lower()
        if old_field.startswith("n_"):
            new_field = old_field[2:]
            try:
                arcpy.AlterField_management(out_dissolve, old_field, new_field, new_field)
                print(f"Renamed {old_field} to {new_field}")
            except Exception as e:
                print(f"Failed to rename {old_field}: {e}")
        elif old_field_lower not in keep_fields and not any(old_field == f[2:] for f in fields if f.startswith("n_")):
            try:
                arcpy.DeleteField_management(out_dissolve, old_field)
                print(f"Deleted {old_field}")
            except:
                print(f"{old_field} not deleted")

    print(f"Exporting final perimeters to: {final_output_fc}...", flush=True)
    arcpy.CopyFeatures_management(out_dissolve, final_output_fc)
    arcpy.Delete_management(out_dissolve)

    print("Finalization Step Complete!", flush=True)
    return final_output_fc


if __name__ == "__main__":
    run_finalization()
