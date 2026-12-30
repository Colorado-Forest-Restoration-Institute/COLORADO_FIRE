# Multi-State Fire Perimeter Processing Pipeline

Automated **ArcPy pipeline** for downloading, harmonizing, deduplicating, and enriching wildfire and prescribed fire perimeter datasets across multiple states. The workflow shifts data collection from manual downloads to a reproducible production process backed by a local geodatabase cache.

---

## Data Sources (Priority Order)

Perimeters are compiled from seven authoritative federal sources and ranked by priority during deduplication, with an eighth operational point layer used for post-consolidation attribute enrichment:

| Priority | Source | Description & Key Filtering |
| :---: | :--- | :--- |
| **1** | **MTBS** | Monitoring Trends in Burn Severity large fire perimeters (≥404 ha in the western U.S., 1984–present). |
| **2** | **WFIGS Interagency** | Current interagency fire perimeters (2021–present) from NIFC. |
| **3** | **WFIGS Historical** | Interagency wildland fire perimeter history aggregated across federal agencies. |
| **4** | **GeoMAC** | Historic combined fire perimeters (2000–2018). |
| **5** | **IFPERS Open Data** | DOI/USDA Forest Service Interior Fuels and Post-Fire Reporting System. Filtered to `Class = 'Actual Treatment'` and `Type IN ('Broadcast', 'Underburn')`. |
| **6** | **USFS FACTS** | Forest Activity Tracking System. Filtered to completed `Broadcast Burning` and `Underburn - Low Intensity` activities (`DATE_COMPLETED IS NOT NULL`). |
| **7** | **NFPORS** | Legacy DOI fuels reporting system retaining records not yet migrated to IFPERS. Filtered to `Broadcast Burn` treatments, excluding pile burns and wildfire/fire-use entries. |
| *Enrich* | **WFIGS Incident Locations** | Operational IRWIN incident points used in Step 4 to backfill missing dates and fire causes. |

---

## Workflow Overview

0. **Sync Raw Cache (`s0_sync_raw_cache.py`)**
   - Downloads live REST services into a local cache (`dwnld_perimeters.gdb`) using paginated `OBJECTID` range queries to bypass `maxRecordCount` limits and server timeouts.
   - Applies server-side SQL `WHERE` clause pre-filtering (e.g., prescribed burn filters on IFPERS, USFS FACTS, and NFPORS) to minimize download volume.
   - Caches the WFIGS Incident Locations point layer (`incidents_rest_layer`) locally for Step 4.
   - Supports `force_refresh=False` to reuse the existing local cache during multi-state runs.

1. **Attribute Mapping (`s1_data_attribute_mapping.py`)**
   - Standardizes schemas across all seven perimeter sources into a unified attribute structure (`n_Fire_ID`, `n_Fire_Name`, `n_Fire_Label`, `n_Year`, `n_StartDate`, `n_EndDate`, `n_EndType`, `n_Fire_Type`, `n_Fire_Cause`, `n_Agency`, `n_Source`, `n_SourceID`, `n_Priority`).

2. **Duplicate Check (`s2_tag_duplicates.py`)**
   - Identifies overlapping/duplicate perimeters across sources using spatial proximity, date/year alignment, and name similarity.
   - Flags duplicates and assigns priority rankings in `perimeter_update.gdb`.

3. **Finalize Perimeters (`s3_finalize_perimeters.py`)**
   - Selects the highest-priority record per duplicate group, merges attributes, and dissolves geometry.
   - Constructs consistent **Fire IDs** (MTBS-style) where missing, standardizes names/labels, calculates acres, and writes state outputs (`Fire_Perimeters_{STATE}`) to `final_perimeter_update.gdb`.

4. **Enrich Dates & Fire Cause (`s4_enrich_dates_from_incidents.py`)**
   - Spatially joins buffered finalized perimeters to the locally cached `incidents_rest_layer` points (2,500 m buffer).
   - Backfills missing `StartDate`, `EndDate`, `EndType`, and `Fire_Cause` for matches sharing the same start date (or year) and >85% name similarity.
   - Prioritizes **Containment** date when available, followed by **Control** and **Fire Out** dates (both labeled `Control`).

---

## Project Structure

```text
production_pipeline/
├── PATHS.py                              # Centralized paths & REST endpoints (PerimeterPaths, etc.)
├── fire_config.py                        # Source registry, SQL filters, & attribute mappings
├── steps/
│   ├── s0_sync_raw_cache.py
│   ├── s1_data_attribute_mapping.py
│   ├── s2_tag_duplicates.py
│   ├── s3_finalize_perimeters.py
│   └── s4_enrich_dates_from_incidents.py
└── README.md

2_data/fire_perimeter/
├── dwnld_perimeters.gdb                  # Cached raw REST downloads & incidents_rest_layer
├── perimeter_update.gdb                  # Intermediate scratch & deduplication outputs
└── final_perimeter_update.gdb            # Final harmonized outputs (Fire_Perimeters_{STATE})

```
---

**Requirements** 
* **ArcGIS Pro** (with arcpy)
* **Python 3.x** (ArcGIS Pro conda environment)
* Standard/scientific packages: pandas, numpy, requests, pathlib, re

**Usage**
1. **Sync raw REST services to local cache** (run with `force_refresh=True` for an annual refresh, or `force_refresh=False` to reuse existing cache):

```text
Bash
python steps/s0_sync_raw_cache.py
```

2. **Run processing steps** for your target state(s):

```text
Bash
python steps/s1_data_attribute_mapping.py
python steps/s2_tag_duplicates.py
python steps/s3_finalize_perimeters.py
python steps/s4_enrich_dates_from_incidents.py
```

3. **Final output** is written per state to:

```text
Plaintext
2_data/fire_perimeter/final_perimeter_update.gdb/Fire_Perimeters_{STATE}
```

Note: If `s1–s3` are already complete for a state and only incident attributes need updating, you can re-run `s4_enrich_dates_from_incidents.py` standalone against the existing `Fire_Perimeters_{STATE}` feature class.
