from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://insightflow:insightflow@localhost:5432/insightflow"
    data_dir: str = "./data"
    storage_backend: str = "local"  # "local" | "supabase"
    supabase_url: str = ""
    supabase_service_key: str = ""
    supabase_bucket: str = "datasets"
    max_upload_mb: int = 20
    max_rows: int = 1_000_000
    max_cols: int = 200
    dataset_ttl_hours: int = 24
    cors_origin: str = "http://localhost:5173"
    gemini_api_key: str = ""
    openrouter_api_key: str = ""
    model_fast: str = "gemini:gemini-3.1-flash-lite"
    model_mid: str = "gemini:gemini-3.6-flash"
    model_strong: str = "openrouter:z-ai/glm-5.3:free"
    llm_cache_dir: str = ""  # empty = cache off; eval/dev set it
    llm_timeout_s: float = 20.0


settings = Settings()
