"""Centralized configuration: env vars, paths, constants, client factories."""

from pathlib import Path
import os

from dotenv import load_dotenv

load_dotenv()

# ── Paths ──────────────────────────────────────────────────────────────────
PROJECT_ROOT = Path(__file__).parent
DATA_DIR = PROJECT_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
CHROMA_DIR = PROJECT_ROOT / "chroma_db"
SCP_ID_LIST_PATH = DATA_DIR / "scp_id_list.json"
FAILED_IDS_PATH = DATA_DIR / "failed_ids.json"

# ── API Keys ───────────────────────────────────────────────────────────────
GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-2.5-flash-preview-05-20")
GEMINI_EMBEDDING_MODEL: str = os.getenv(
    "GEMINI_EMBEDDING_MODEL", "gemini-embedding-001"
)

# ── Pipeline Constants ─────────────────────────────────────────────────────
TOP_N: int = 2000
FETCH_DELAY_SECONDS: float = 1.5
FETCH_MAX_RETRIES: int = 3
FETCH_RETRY_WAIT_SECONDS: int = 5
EXTRACTOR_CONCURRENCY: int = 5
INGEST_BATCH_SIZE: int = 50
INGEST_BATCH_DELAY_SECONDS: float = 1.0
CHROMA_COLLECTION_NAME: str = "scp_visuals"

# ── Wikidot ────────────────────────────────────────────────────────────────
WIKIDOT_BASE_URL: str = "https://scp-wiki.wikidot.com"
WIKIDOT_AJAX_URL: str = f"{WIKIDOT_BASE_URL}/ajax-module-connector.php"


def get_genai_client():
    """Return a google.genai.Client configured with GEMINI_API_KEY."""
    from google import genai  # noqa: PLC0415 — lazy import

    if not GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY is not set in .env")
    return genai.Client(api_key=GEMINI_API_KEY)


def ensure_directories() -> None:
    """Create data/ and data/raw/ if they don't exist."""
    DATA_DIR.mkdir(exist_ok=True)
    RAW_DIR.mkdir(exist_ok=True)
