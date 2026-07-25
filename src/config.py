"""Paths, source pinning and warehouse conventions."""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

MODELS_DIR = PROJECT_ROOT / "models"
DATA_DIR = PROJECT_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
WAREHOUSE_DIR = PROJECT_ROOT / "warehouse"
REPORTS_DIR = PROJECT_ROOT / "reports"
TESTS_DIR = PROJECT_ROOT / "tests"

DUCKDB_PATH = WAREHOUSE_DIR / "retail.duckdb"
RAW_XLSX = RAW_DIR / "online_retail.xlsx"
RAW_PARQUET = RAW_DIR / "online_retail_raw.parquet"
SCHEMA_TESTS = TESTS_DIR / "schema_tests.yml"

# Same pinned extract as the upstream EDA project, so the two repositories are
# provably looking at the same bytes.
SOURCE_URL = (
    "https://raw.githubusercontent.com/eaintkyawthmu/"
    "UCI_Online_Retail_Dataset_Cleaned_Version/master/Online%20Retail.xlsx"
)
SOURCE_SHA256 = "43465a06f2ccf7c8b5bd2892bc7defb52f97487934fe93b16ae4c3936424676d"

# The name the raw extract is landed under. Everything downstream reads models,
# never this table directly — except the first staging model.
RAW_TABLE = "raw_online_retail"

# Model layers, executed in this order. Within a layer the dependency graph
# decides the order.
LAYERS = ("staging", "marts", "analytics")
