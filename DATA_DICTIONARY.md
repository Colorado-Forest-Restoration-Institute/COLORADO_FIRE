# Small Fires Data Dictionary


---

## 1. Pipeline Lineage Overview

| File | Produced By | Output Path | Scope / Key | Feeds Into |
| :--- | :--- | :--- | :--- | :--- |
| `candidate_fires_list.csv` |	`01_compile_research_dataset.py` |	`02_interim` |	All 5–1,000 ha fires (2000–2025); keyed by `Fire_ID` |	`02_orchestrate_gee_exports.py`, `fire_population_statistics.R` |
| `fire_severity_summary.csv` |	`03_classify_and_extract_severity_data.py` |	`03_gee_exports/tables/` |	Fires with FRG 1 assets; keyed by `Fire_ID`	| R analysis (`left_join` by `Fire_ID`) |
| `fire_weather_summary.csv` |	`04_extract_gridmet_weather.py` |	`03_gee_exports/tables/` |	All small fires with valid Start_Date; keyed by `Fire_ID`	| R analysis (`left_join` by `Fire_ID`) |

---

## 2. Column Definitions: `fire_severity_summary.csv`

* **Source Assets:** `fire_severity_cbi_bc` & `fire_severity_rbr_offset` (Parks et al. 2019 GEE workflow), masked with `LANDFIRE_FRG_ASSET == 1` for `_FRG1_` columns.
* **Thresholds:**
  * `CBI_bc` (0–3 scale): Low `< 1.25` | Mod `1.25 – 2.25` | High `>= 2.25`
  * `RBR_offset` (×1000 scale): Low `< 38` | Mod `38 – 114` | High `>= 114`

| Column |	Type |	Units |	Description |
| :--- | :--- | :--- | :--- |
| `Fire_ID` |	string |	— |	Unique fire perimeter identifier (primary join key) | 
| `CBI_BC_FRG1_Low_ha` | float | ha |	Unburned/Low severity area (`CBI_bc < 1.25`), **FRG 1 pixels only** | 
| `CBI_BC_FRG1_Mod_ha` | float | ha |	Moderate severity area (`1.25 <= CBI_bc < 2.25`), **FRG 1 pixels only** | 
| `CBI_BC_FRG1_High_ha` | float |	ha |	High severity area (`CBI_bc >= 2.25`), **FRG 1 pixels only** | 
| `RBR_OFF_FRG1_Low_ha` |	float |	ha |	Unburned/Low severity area (`RBR < 38`), **FRG 1 pixels only** | 
| `RBR_OFF_FRG1_Mod_ha` |	float |	ha |	Moderate severity area (`38 <= RBR < 114`), **FRG 1 pixels only** | 
| `RBR_OFF_FRG1_High_ha` | float | ha |	High severity area (`RBR >= 114`), **FRG 1 pixels only** | 
| `FRG1_Total_ha` |	float |	ha | Total FRG 1 area evaluated within perimeter (`Low + Mod + High`) | 
| `CBI_BC_ALL_Low_ha` | float |	ha |	Unburned/Low severity area, **entire perimeter (unmasked)** | 
| `CBI_BC_ALL_Mod_ha` |	float |	ha |	Moderate severity area, **entire perimeter (unmasked)** | 
| `CBI_BC_ALL_High_ha` | float | ha |	High severity area, **entire perimeter (unmasked)** | 
| `RBR_OFF_ALL_Low_ha` | float | ha |	Unburned/Low severity area, **entire perimeter (unmasked)** | 
| `RBR_OFF_ALL_Mod_ha` | float | ha |	Moderate severity area, **entire perimeter (unmasked)** | 
| `RBR_OFF_ALL_High_ha` |	float |	ha |	High severity area, **entire perimeter (unmasked)** | 
| `ALL_Total_ha` | float | ha | Total evaluated area within entire perimeter (`Low + Mod + High`) | 

---

## 3. Column Definitions: `fire_weather_summary.csv`

* **Source Asset:** `IDAHO_EPSCOR/GRIDMET` (~4 km daily grid), reduced via area-weighted perimeter mean (`ee.Reducer.mean()`).
*  **Missing Data Sentinel:** -9999 if no gridMET image exists in the requested window.

| Column |	Type |	Units |	Description |
| :--- | :--- | :--- | :--- |
| `Fire_ID` | string | — | Unique fire perimeter identifier (primary join key) |
| `Start_Date_parsed` | date | `YYYY-MM-DD` | Fire ignition / discovery date used as `Day 0` |
| `End_Date_parsed` | date | `YYYY-MM-DD` | Effective end date (defaults to `Start_Date` if missing or `< Start_Date`) |
| `Duration_Days` | int | days | Inclusive span from `Start_Date` to `End_Date_parsed` (`>= 1`) |
| `Used_End_Date` | int | `0 / 1` | Flag: `1` = valid `End_Date` used; `0` = defaulted to `Day 0` |
| `vs_day0_mean` | float | m/s | Mean wind speed on `Day 0` |
| `vs_2d_mean` | float | m/s | Mean wind speed over fixed 2-day window (`Day 0` + `Day 1`) |
| `vs_2d_max` | float | m/s | Max wind speed over fixed 2-day window (`Day 0` + `Day 1`) |
| `vs_dur_mean` | float | m/s | Mean wind speed over fire duration (`Start` to `End_Date_parsed`) |
| `vs_dur_max` | float | m/s | Max wind speed over fire duration (`Start` to `End_Date_parsed`) |
| `vpd_day0_mean` | float | kPa | Mean vapor pressure deficit on `Day 0` |
| `vpd_2d_mean` | float | kPa | Mean VPD over fixed 2-day window (`Day 0` + `Day 1`) |
| `vpd_2d_max` | float | kPa | Max VPD over fixed 2-day window (`Day 0` + `Day 1`) |
| `vpd_dur_mean` | float | kPa | Mean VPD over fire duration (`Start` to `End_Date_parsed`) |
| `vpd_dur_max` | float | kPa | Max VPD over fire duration (`Start` to `End_Date_parsed`) |
| `fm1000_day0_mean` | float | % | Mean 1000-hr dead fuel moisture on `Day 0` |
| `fm1000_2d_mean` | float | % | Mean 1000-hr fuel moisture over fixed 2-day window |
| `fm1000_2d_max` | float | % | Max 1000-hr fuel moisture over fixed 2-day window |
| `fm1000_dur_mean` | float | % | Mean 1000-hr fuel moisture over fire duration |
| `fm1000_dur_max` | float | % | Max 1000-hr fuel moisture over fire duration |
| `def_day0_mean` | float | mm | Mean climate water deficit (derived using a one-dimensional soil water balance model) on `Day 0` |
| `def_2d_mean` | float | mm | Mean climate water deficit (derived using a one-dimensional soil water balance model) over fixed 2-day window |
| `def_2d_max` | float | mm | Max climate water deficit (derived using a one-dimensional soil water balance model) over fixed 2-day window |
| `def_dur_mean` | float | mm | Mean climate water deficit (derived using a one-dimensional soil water balance model) over fire duration |
| `def_dur_max` | float | mm | Max climate water deficit (derived using a one-dimensional soil water balance model) over fire duration |
