"""
Centralized PATHS Configuration
Organizes paths into distinct project namespaces using pathlib.Path.
"""

from pathlib import Path

# ==============================================================================
# --- BASE DIRECTORIES ---
# ==============================================================================
ROOT_DIR  = Path(r'C:\Users\semue\Documents\CFRI_PROJECTS\COLORADO_FIRE')
BOX_DIR   = Path(r'C:\Users\semue\Box\CFRI\Geodatabase\Colorado_Fire')
DATA_REPO = Path(r'C:\Users\semue\Documents\CFRI_PROJECTS\DATA_REPOSITORY')

DATA_DIR = ROOT_DIR / '2_data'

# External / Shared Assets
STATES_LYR = str(DATA_REPO / r'ADMINISTRATIVE_BOUNDARIES\US_States')
BOX_PERIMETERS = str(BOX_DIR / 'Fire_Perimeters')


# ==============================================================================
# --- WORKFLOW NAMESPACES ---
# ==============================================================================

class PerimeterPaths:
    """Paths associated with Perimeter Processing Workflow."""
    DIR = DATA_DIR / 'fire_perimeter'
    _DWNLD_GDB_PATH = DIR / 'dwnld_perimeters.gdb'

    DWNLD_GDB = str(_DWNLD_GDB_PATH)
    SCRATCH_GDB = str(DIR / 'perimeter_update.gdb')
    FINAL_GDB = str(DIR / 'final_perimeter_update.gdb')

    INPUT_URL = {
        "mtbs": "https://apps.fs.usda.gov/arcx/rest/services/EDW/EDW_MTBS_01/MapServer/63",
        "nfpors": "https://gis.reshapewildfire.org/arcgis/rest/services/Hosted/nfpors/FeatureServer/0",
        "ifpers": "https://ifprs.firenet.gov/arcgis/rest/services/OpenData/IFPRS_Open_Data/FeatureServer/2",
        "usfs": "https://apps.fs.usda.gov/arcx/rest/services/EDW/EDW_ActivityFactsCommonAttributes_01/MapServer/0",
        "wfigs_inter": "https://services3.arcgis.com/T4QMspbfLg3qTGWY/arcgis/rest/services/WFIGS_Interagency_Perimeters/FeatureServer/0",
        "wfigs_hist": "https://services3.arcgis.com/T4QMspbfLg3qTGWY/arcgis/rest/services/InterAgencyFirePerimeterHistory_All_Years_View/FeatureServer/0",
        "geomac": "https://services3.arcgis.com/T4QMspbfLg3qTGWY/arcgis/rest/services/Historic_Geomac_Perimeters_Combined_2000_2018/FeatureServer/0"
    }

    INCIDENTS_URL = "https://services3.arcgis.com/T4QMspbfLg3qTGWY/arcgis/rest/services/WFIGS_Incident_Locations/FeatureServer/0"
    INCIDENT_DWNLD = str(_DWNLD_GDB_PATH / "incidents_rest_layer")


class SeverityPaths:
    """Paths associated with Fire Severity Classification Workflow."""
    DIR = DATA_DIR / 'fire_severity'
    UNCLASSIFIED_DIR_LOCAL = str(DIR / 'Unclassified')
    CLASSIFIED_DIR_LOCAL = str(DIR / 'Classified')
    CLASSIFIED_CLIP_LOCAL = str(DIR / 'Classified_Perimeter')
    UNCLASSIFIED_CLIP_LOCAL = str(DIR / 'Unclassified_Perimeter')


class CBIPaths:
    """Paths for CBI Threshold Calibration Workflow."""
    DIR = DATA_DIR / 'cbi'
    CBI_PLOTS_CSV = str(DIR / 'cbi_plot_data.csv')
    THRESH_OUTPUTS = str(DIR / 'CALIBRATION_RESULTS')
