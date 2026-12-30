"""
Colorado Fire Perimeter Integration and Attribute Mapping Script
----------------------------------------------------------------

This script standardizes wildfire and prescribed fire perimeter datasets
from multiple local/cached sources into a unified geodatabase layer. It:
- Accepts a target state abbreviation (e.g., 'CO', 'WY', 'MT')
- Reads local cached REST layers or local GDB feature classes
- Standardizes fields and applies mapping rules
- Repairs geometry and filters spatially by state boundary and temporal range
- Merges outputs into a combined feature class for downstream processing
"""

import os
import sys
from collections import Counter
from pathlib import Path

# Anchor to workspace root (COLORADO_FIRE/)
WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.append(str(WORKSPACE_ROOT))

import arcpy
from PATHS import PerimeterPaths as SFP, STATES_LYR
from production_pipeline.fire_config import (
    FINAL_FIELDS,
    SOURCE_REGISTRY,
    dt_end,
    dt_start,
    state_abbr,
)

arcpy.env.workspace = SFP.SCRATCH_GDB
arcpy.env.overwriteOutput = True


def fc_fields(fc):
    """ Get a list of all field names in the feature class """
    return [f.name for f in arcpy.ListFields(fc)]


def add_new_fields(fc, final_field_list):
    """ Add final gdb fields to perimeter feature classes """
    existing_fields = fc_fields(fc)
    for field_name, field_type in final_field_list.items():
        if field_name not in existing_fields:
            arcpy.AddField_management(fc, field_name, field_type)


def apply_mapping(fc, mapping, final_field_list):
    """ Update new fields in the feature class using deterministic field ordering """
    existing = fc_fields(fc)
    mapping_target_fields = list(final_field_list.keys())

    cursor_fields = list(dict.fromkeys(mapping_target_fields + existing))

    with arcpy.da.UpdateCursor(fc, cursor_fields) as cursor:
        for row in cursor:
            # Create row dict mapping field names to current values
            row_dict = dict(zip(cursor_fields, row))
            row_list = list(row)

            for field_name in mapping_target_fields:
                map_func = mapping.get(field_name)
                if map_func:
                    try:
                        val = map_func(row_dict)
                        # Find precise index in cursor_fields
                        fld_idx = cursor_fields.index(field_name)
                        row_list[fld_idx] = val
                    except Exception as e:
                        print(f"Error processing field {field_name}: {e}", flush=True)

            cursor.updateRow(row_list)


def filter_perimeters(fc, state_layer, state_abbr, start_year, end_year, final_output):
    """ Intersect state boundary and preserve target year range (including NULL years for enrichment) """
    state_query = f"STATE_ABBR = '{state_abbr}'"
    arcpy.MakeFeatureLayer_management(state_layer, "temp_state_bndy", state_query)

    year_query = f"(n_Year >= {start_year} AND n_Year < {end_year}) OR n_Year IS NULL"
    arcpy.MakeFeatureLayer_management(fc, "temp_fires_perims", year_query)
    print(f"Selecting fires for {state_abbr} between {start_year} and {end_year} (plus missing dates)...", flush=True)

    arcpy.management.SelectLayerByLocation(
        in_layer="temp_fires_perims",
        overlap_type="INTERSECT",
        select_features="temp_state_bndy",
        selection_type="NEW_SELECTION"
    )

    count = int(arcpy.management.GetCount("temp_fires_perims")[0])
    print(f"Filter result: {count} fires found for {final_output}", flush=True)

    arcpy.CopyFeatures_management("temp_fires_perims", final_output)
    arcpy.Delete_management("temp_fires_perims")
    arcpy.Delete_management("temp_state_bndy")


def process_fire_layer(
    input_fc,
    working_fc,
    mapping,
    final_field_list,
    state_layer,
    state_abbr,
    final_output,
    start_year,
    end_year,
):
    """ Full process: add fields, apply mapping, repair geometry, and filter """
    print(f"Processing {input_fc}...", flush=True)
    arcpy.CopyFeatures_management(input_fc, working_fc)
    add_new_fields(working_fc, final_field_list)
    apply_mapping(working_fc, mapping, final_field_list)
    arcpy.management.RepairGeometry(working_fc)
    filter_perimeters(working_fc, state_layer, state_abbr, start_year, end_year, final_output)
    arcpy.Delete_management(working_fc)
    print(f"Saved mapped output to {final_output}", flush=True)


def run_attribute_mapping(target_state=state_abbr):
    """Main execution function for Step 1. Returns path to combined perimeters feature class."""
    tmp_mapping = os.path.join(SFP.SCRATCH_GDB, f"tmp_mapping_{target_state}")
    combined_perimeters = os.path.join(SFP.SCRATCH_GDB, f"raw_{target_state}_Fire_Perimeters_duplicates")

    created_mapped_layers = []

    for source in SOURCE_REGISTRY:
        url_or_path = source['input']
        if url_or_path.startswith("http://") or url_or_path.startswith("https://"):
            input_data = os.path.join(SFP.DWNLD_GDB, f"raw_full_{source['name']}")
        else:
            input_data = url_or_path

        if not arcpy.Exists(input_data):
            print(f"WARNING: Feature class {input_data} does not exist. Skipping source '{source['name']}'...", flush=True)
            continue

        temp_lyr = None
        if source.get('where_clause'):
            print(f"Applying pre-filter to {source['name']}...", flush=True)
            temp_lyr = f"lyr_{source['name']}"
            arcpy.management.MakeFeatureLayer(input_data, temp_lyr, source['where_clause'])
            input_data = temp_lyr

        out_path = os.path.join(SFP.SCRATCH_GDB, f"mapping_{source['name']}_{target_state}")

        process_fire_layer(
            input_fc=input_data,
            working_fc=tmp_mapping,
            mapping=source['mapping'],
            final_field_list=FINAL_FIELDS,
            state_layer=STATES_LYR,
            state_abbr=target_state,
            final_output=out_path,
            start_year=dt_start,
            end_year=dt_end
        )

        if temp_lyr and arcpy.Exists(temp_lyr):
            arcpy.management.Delete(temp_lyr)

        created_mapped_layers.append(out_path)

    if not created_mapped_layers:
        raise RuntimeError(f"ERROR: No feature classes were found or created for state '{target_state}'.")

    first_fc = created_mapped_layers[0]
    arcpy.CreateFeatureclass_management(
        out_path=SFP.SCRATCH_GDB,
        out_name=os.path.basename(combined_perimeters),
        template=first_fc,
        spatial_reference=first_fc
    )

    print(f"Appending {len(created_mapped_layers)} layers into master container...", flush=True)
    arcpy.Append_management(
        inputs=created_mapped_layers,
        target=combined_perimeters,
        schema_type="NO_TEST"
    )

    arcpy.RepairGeometry_management(combined_perimeters)

    print("Cleaning up intermediate non-schema fields...", flush=True)
    perimeter_fields = set(FINAL_FIELDS.keys())
    merge_fields = fc_fields(combined_perimeters)
    to_delete = [
        fld for fld in merge_fields
        if fld not in perimeter_fields and fld.lower() not in ['objectid', 'shape', 'shape_length', 'shape_area']
    ]
    if to_delete:
        try:
            arcpy.DeleteField_management(combined_perimeters, to_delete)
        except Exception as e:
            print(f"Field cleanup warning: {e}", flush=True)

    with arcpy.da.SearchCursor(combined_perimeters, ["n_Source"]) as cursor:
        print(f"\n[{target_state}] Record count by source:", flush=True)
        print(Counter(row[0] for row in cursor))

    return combined_perimeters


if __name__ == "__main__":
    run_attribute_mapping(target_state="CO")
