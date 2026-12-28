import os
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    SUPABASE_URL: str = os.getenv("SUPABASE_URL", "https://your-project.supabase.co")
    SUPABASE_KEY: str = os.getenv("SUPABASE_KEY", "your-supabase-anon-key")
    SUPABASE_SERVICE_ROLE_KEY: str = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "your-supabase-service-role-key")

    # --- Primary AI provider: Google Gemini (free tier) -------------------
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
    # OpenAI-compatible endpoint, used for chat completions
    GEMINI_BASE_URL: str = os.getenv(
        "GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/"
    )
    # Native REST endpoint, used for embeddings and speech-to-text
    GEMINI_NATIVE_URL: str = os.getenv(
        "GEMINI_NATIVE_URL", "https://generativelanguage.googleapis.com/v1beta"
    )
    # Model names live in env vars on purpose: hosted catalogs retire models
    # within months, so changing one must never need a code change.
    CHAT_MODEL: str = os.getenv("CHAT_MODEL", "gemini-3.5-flash-lite")
    PLANNER_MODEL: str = os.getenv("PLANNER_MODEL", "gemini-3.5-flash-lite")
    EMBEDDING_MODEL: str = os.getenv("EMBEDDING_MODEL", "gemini-embedding-2")
    EMBEDDING_DIMS: int = int(os.getenv("EMBEDDING_DIMS", "768"))  # must match the vector size of the `documents` table
    STT_MODEL: str = os.getenv("STT_MODEL", "gemini-transcribe-1")

    # Minimum cosine similarity for a knowledge-base chunk to be used as context
    RAG_MATCH_THRESHOLD: float = float(os.getenv("RAG_MATCH_THRESHOLD", "0.6"))

    # --- Fallback provider: NVIDIA API Catalog (used if Gemini errors or is rate limited)
    NVIDIA_API_KEY: str = os.getenv("NVIDIA_API_KEY", "")
    NVIDIA_BASE_URL: str = os.getenv("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1")
    FALLBACK_MODEL: str = os.getenv("FALLBACK_MODEL", "thinkingmachines/inkling-2-mini")

    # Comma-separated browser origins allowed by CORS. The native app is not
    # subject to CORS; this only matters for the website and Expo web/dev.
    CORS_ORIGINS: str = os.getenv(
        "CORS_ORIGINS",
        "https://trysakhiai.vercel.app,http://localhost:8081,http://localhost:19006",
    )

    PORT: int = int(os.getenv("PORT", "8000"))
    HOST: str = os.getenv("HOST", "0.0.0.0")

    class Config:
        env_file = ".env"
        # Old/unknown variables in .env or the host's environment (for example the
        # retired NVIDIA_MODEL_* ones) must not stop the server from starting.
        extra = "ignore"

settings = Settings()
