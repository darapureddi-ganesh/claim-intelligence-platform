"""Settings from DOCREVIEW_* environment variables (SPEC 3). All optional."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DOCREVIEW_")

    ollama_url: str = "http://localhost:11434"
    model: str = "qwen3-vl:4b-instruct"  # the plain qwen3-vl:4b tag is a thinking build that never answers
    fallback_model: str = "qwen3-vl:2b-instruct"
    max_image_side: int = 1280
    num_ctx: int = 4096
    timeout_s: float = 180
    fuzzy_threshold: float = 0.90
    db_path: str = "docreview.sqlite3"
    data_dir: str = "docreview_data"  # uploaded files
    synthetic_dir: str = "synthetic_claims"  # the only folder dev-load may read
    clauses_path: str = "synthetic_claims/answer_key.json"  # prototype policy source (SPEC 9)
    dev: bool = False  # enables POST /v1/claim-files/dev-load
