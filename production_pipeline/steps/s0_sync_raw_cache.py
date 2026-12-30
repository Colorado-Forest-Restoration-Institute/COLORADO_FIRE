import json
import os
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

# Anchor to workspace root (COLORADO_FIRE/) two levels up from steps/
WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.append(str(WORKSPACE_ROOT))

import arcpy
from PATHS import PerimeterPaths as SFP
from production_pipeline.fire_config import SOURCE_REGISTRY

arcpy.env.workspace = SFP.DWNLD_GDB
arcpy.env.overwriteOutput = True


def _fetch_rest_json(url, params=None, retries=3):
    """Posts URL-encoded query parameters to an ArcGIS REST endpoint with retry logic."""
    query_params = {"f": "json"}
    if params:
        query_params.update(params)
    data = urllib.parse.urlencode(query_params).encode("utf-8")

    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, data=data)
            with urllib.request.urlopen(req, timeout=180) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            if "error" in payload:
                raise RuntimeError(f"REST endpoint error: {payload['error']}")
            return payload
        except Exception as e:
            if attempt == retries:
                raise
            wait_sec = attempt * 10
            print(f"      ⚠ Attempt {attempt} failed ({e}). Retrying in {wait_sec}s...", flush=True)
            time.sleep(wait_sec)


def _download_paginated_rest(service_url, out_gdb, out_name, base_where="1=1"):
    """
    Downloads filtered features from an ArcGIS REST layer using server-side WHERE filtering,
    full maxRecordCount batch sizing, and buffered in-memory staging before single disk Append.
    """
    clean_url = service_url.rstrip("/")
    meta = _fetch_rest_json(clean_url)
    max_records = meta.get("maxRecordCount") or 1000
    batch_size = int(max_records)

    oid_field = next(
        (f["name"] for f in meta.get("fields", []) if f.get("type") == "esriFieldTypeOID"),
        "OBJECTID")

    # Query MIN and MAX OBJECTID matching the server-side WHERE filter
    stats_query = json.dumps([
        {"statisticType": "min", "onStatisticField": oid_field, "outStatisticFieldName": "min_oid"},
        {"statisticType": "max", "onStatisticField": oid_field, "outStatisticFieldName": "max_oid"}
    ])
    stats_res = _fetch_rest_json(f"{clean_url}/query", {
        "where": base_where,
        "outStatistics": stats_query
    })

    features = stats_res.get("features") or []
    if not features:
        raise RuntimeError(f"Service returned 0 matching records for filter: {base_where}")

    attrs_lower = {k.lower(): v for k, v in features[0]["attributes"].items()}
    min_oid = attrs_lower.get("min_oid")
    max_oid = attrs_lower.get("max_oid")

    if min_oid is None or max_oid is None:
        raise RuntimeError(f"Service returned no valid MIN/MAX ObjectIDs for filter: {base_where}")

    out_fc = os.path.join(out_gdb, out_name)
    temp_layer = f"lyr_{out_name}"
    mem_buffer = os.path.join("memory", f"buf_{out_name}")
    mem_chunk = os.path.join("memory", f"chunk_{out_name}")

    created_disk_fc = False
    buffer_has_rows = False
    buffer_count = 0
    total_downloaded = 0
    flush_threshold = 25000  # Flush memory buffer to disk every 25,000 records

    print(f"      Filter: {base_where}", flush=True)
    print(f"      Querying {oid_field} range {min_oid} to {max_oid} (batch size: {batch_size})...", flush=True)

    def _flush_buffer_to_disk():
        nonlocal created_disk_fc, buffer_has_rows, buffer_count
        if not buffer_has_rows:
            return
        if not created_disk_fc:
            arcpy.conversion.FeatureClassToFeatureClass(mem_buffer, out_gdb, out_name)
            created_disk_fc = True
        else:
            arcpy.management.Append(mem_buffer, out_fc, "NO_TEST")
        arcpy.Delete_management(mem_buffer)
        buffer_has_rows = False
        buffer_count = 0

    for start_oid in range(int(min_oid), int(max_oid) + 1, batch_size):
        end_oid = start_oid + batch_size - 1
        oid_range = f"{oid_field} >= {start_oid} AND {oid_field} <= {end_oid}"
        where_clause = oid_range if base_where.strip() == "1=1" else f"({base_where}) AND ({oid_range})"

        for attempt in range(1, 4):
            try:
                if arcpy.Exists(temp_layer):
                    arcpy.Delete_management(temp_layer)

                arcpy.management.MakeFeatureLayer(clean_url, temp_layer, where_clause)
                chunk_count = int(arcpy.management.GetCount(temp_layer)[0])

                if chunk_count > 0:
                    if not buffer_has_rows:
                        if arcpy.Exists(mem_buffer):
                            arcpy.Delete_management(mem_buffer)
                        arcpy.conversion.FeatureClassToFeatureClass(temp_layer, "memory", f"buf_{out_name}")
                        buffer_has_rows = True
                    else:
                        if arcpy.Exists(mem_chunk):
                            arcpy.Delete_management(mem_chunk)
                        arcpy.conversion.FeatureClassToFeatureClass(temp_layer, "memory", f"chunk_{out_name}")
                        arcpy.management.Append(mem_chunk, mem_buffer, "NO_TEST")
                        arcpy.Delete_management(mem_chunk)

                    buffer_count += chunk_count
                    total_downloaded += chunk_count

                arcpy.Delete_management(temp_layer)
                break

            except Exception as e:
                if attempt == 3:
                    raise RuntimeError(f"Failed batch {start_oid}-{end_oid} after 3 attempts: {e}") from e
                wait_sec = attempt * 10
                print(f"      ⚠ Batch {start_oid}-{end_oid} failed ({e}). Retrying in {wait_sec}s...", flush=True)
                time.sleep(wait_sec)

        # Flush memory buffer to File Geodatabase periodically to avoid thousands of disk locks
        if buffer_count >= flush_threshold:
            _flush_buffer_to_disk()

        if ((start_oid - int(min_oid)) // batch_size) % 10 == 0:
            print(f"      Progress: up to {oid_field} {end_oid}/{max_oid} ({total_downloaded} records saved)...", flush=True)

    # Flush any remaining records in memory
    _flush_buffer_to_disk()

    if not created_disk_fc:
        raise RuntimeError(f"No features written for '{out_name}' with filter: {base_where}")

    print(f"      Finished '{out_name}': {total_downloaded} total records downloaded.", flush=True)


def sync_raw_datasets(force_refresh=True):
    """Syncs live REST services into local DWNLD_GDB.
    Falls back to local cache if offline or force_refresh=False.
    """
    print("--> Checking / Syncing raw datasets...", flush=True)

    # 1. Download WFIGS Incident Locations using paginated downloader
    incidents_gdb = os.path.dirname(SFP.INCIDENTS_DWNLD)
    incidents_name = os.path.basename(SFP.INCIDENTS_DWNLD)

    if SFP.INCIDENTS.startswith(("http://", "https://")):
        if force_refresh or not arcpy.Exists(SFP.INCIDENTS_DWNLD):
            print("    Fetching REST service for 'wfigs_incidents'...", flush=True)
            try:
                _download_paginated_rest(SFP.INCIDENTS, incidents_gdb, incidents_name, base_where="1=1")
                print(f"    ✓ Updated: {SFP.INCIDENTS_DWNLD}", flush=True)
            except Exception as e:
                if arcpy.Exists(SFP.INCIDENTS_DWNLD):
                    print(f"    ⚠ Network failed ({e}). Using local cache: {SFP.INCIDENTS_DWNLD}", flush=True)
                else:
                    raise RuntimeError(f"CRITICAL: Failed download for wfigs_incidents with no local cache.") from e
        else:
            print("    ✓ Using existing local cache for 'wfigs_incidents'", flush=True)

    # 2. Download Perimeter Sources
    for source in SOURCE_REGISTRY:
        url_or_path = source["input"]
        out_name = f"raw_full_{source['name']}"
        raw_fc = os.path.join(SFP.DWNLD_GDB, out_name)
        base_where = source.get("where_clause") or "1=1"

        if url_or_path.startswith(("http://", "https://")):
            if force_refresh or not arcpy.Exists(raw_fc):
                print(f"    Fetching REST service for '{source['name']}'...", flush=True)
                try:
                    _download_paginated_rest(url_or_path, SFP.DWNLD_GDB, out_name, base_where=base_where)
                    print(f"    ✓ Updated: {raw_fc}", flush=True)
                except Exception as e:
                    if arcpy.Exists(raw_fc):
                        print(f"    ⚠ Network failed ({e}). Using local cache: {raw_fc}", flush=True)
                    else:
                        raise RuntimeError(f"CRITICAL: Failed download for {source['name']} with no local cache.") from e
            else:
                print(f"    ✓ Using existing local cache for '{source['name']}'", flush=True)

    return SFP.DWNLD_GDB


if __name__ == "__main__":
    sync_raw_datasets()
