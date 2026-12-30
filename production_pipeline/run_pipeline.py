import sys
import time
import argparse
from pathlib import Path

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.append(str(WORKSPACE_ROOT))

import arcpy
from production_pipeline.fire_config import state_abbr, force_refresh as cfg_force_refresh
from production_pipeline.steps.s0_sync_raw_cache import sync_raw_datasets
from production_pipeline.steps.s1_data_attribute_mapping import run_attribute_mapping
from production_pipeline.steps.s2_tag_duplicates import run_duplicate_tagging
from production_pipeline.steps.s3_finalize_perimeters import run_finalization
from production_pipeline.steps.s4_enrich_dates_from_incidents import run_date_enrichment


def main(target_state=state_abbr, force_refresh=cfg_force_refresh):
    pipeline_start = time.time()
    print("=" * 70, flush=True)
    print(f"      STARTING FIRE PERIMETER PIPELINE (STATE: {target_state})", flush=True)
    print("=" * 70, flush=True)

    try:
        # STEP 0: Download & Cache Raw REST Datasets
        s0_start = time.time()
        print("\n[STEP 0/4] Syncing Raw REST Datasets to Local Cache...", flush=True)
        sync_raw_datasets(force_refresh=force_refresh)
        print(f"✓ Step 0 Complete in {round((time.time() - s0_start) / 60, 2)} minutes.")

        # STEP 1: Schema Standardization & Spatial Filtering for State
        s1_start = time.time()
        print(f"\n[STEP 1/4] Running Data Attribute Mapping for {target_state}...", flush=True)
        raw_duplicates_fc = run_attribute_mapping(target_state=target_state)
        print(f"✓ Step 1 Complete in {round((time.time() - s1_start) / 60, 2)} minutes. Output: {raw_duplicates_fc}")

        # STEP 2: Duplicate Tagging
        s2_start = time.time()
        print("\n[STEP 2/4] Tagging Duplicate Perimeters & Building Provenance Table...", flush=True)
        tagged_duplicates_fc = run_duplicate_tagging(input_fc=raw_duplicates_fc, target_state=target_state)
        print(f"✓ Step 2 Complete in {round((time.time() - s2_start) / 60, 2)} minutes. Output: {tagged_duplicates_fc}")

        # STEP 3: Finalize Perimeters and Attributes
        s3_start = time.time()
        print("\n[STEP 3/4] Consolidating Attributes & Exporting Final Feature Class...", flush=True)
        final_output_fc = run_finalization(input_fc=tagged_duplicates_fc, target_state=target_state)
        print(f"✓ Step 3 Complete in {round((time.time() - s3_start) / 60, 2)} minutes. Final FC: {final_output_fc}")

        # STEP 4: Date & Cause Enrichment on Finalized Perimeters
        s4_start = time.time()
        print("\n[STEP 4/4] Backfilling Missing Dates & Causes from Incident Points...", flush=True)
        date_enriched_fc = run_date_enrichment(input_fc=final_output_fc, target_state=target_state)
        print(f"✓ Step 4 Complete in {round((time.time() - s4_start) / 60, 2)} minutes. Output: {date_enriched_fc}")

        total_elapsed = round((time.time() - pipeline_start) / 60, 2)
        total_count = int(arcpy.GetCount_management(date_enriched_fc)[0])

        print("\n" + "=" * 70, flush=True)
        print(f"      PIPELINE COMPLETED SUCCESSFULLY FOR {target_state}!", flush=True)
        print("=" * 70, flush=True)
        print(f" Total Execution Time : {total_elapsed} minutes")
        print(f" Final Feature Count  : {total_count} records")
        print(f" Master Dataset Path  : {date_enriched_fc}")
        print("=" * 70 + "\n", flush=True)

    except Exception as e:
        print("\n" + "!" * 70, flush=True)
        print(f"FATAL PIPELINE ERROR: {e}", flush=True)
        print("!" * 70 + "\n", flush=True)
        sys.exit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Fire Perimeter Harmonization Pipeline")
    parser.add_argument("--state", type=str, default=state_abbr, help="Two-letter State Abbreviation (e.g., CO, WY, MT)")
    parser.add_argument("--refresh", dest="force_refresh", action="store_true", help="Force re-download of raw REST data")
    parser.add_argument("--no-refresh", dest="force_refresh", action="store_false", help="Use existing local raw cache")
    parser.set_defaults(force_refresh=cfg_force_refresh)
    args = parser.parse_args()

    main(target_state=args.state.upper(), force_refresh=args.force_refresh)
