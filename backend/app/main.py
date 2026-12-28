from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.config import settings
from app.routers.chat import router as chat_router
from app.routers.tracker import router as tracker_router
from app.routers.nutrition import router as nutrition_router
from app.routers.lab_reports import router as lab_reports_router
from app.routers.audio import router as audio_router
from app.routers.notifications import router as notifications_router

app = FastAPI(
    title="Sakhi Backend API",
    description="Multi-agent backend running Llama-3.1 models via NVIDIA API, backed by Supabase.",
    version="1.0.0"
)




# CORS: only the listed browser origins. Auth uses a Bearer header, not
# cookies, so credentials stay off (wildcard + credentials is also invalid).
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.CORS_ORIGINS.split(",") if o.strip()],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register Routers
app.include_router(chat_router)
app.include_router(tracker_router)
app.include_router(nutrition_router)
app.include_router(lab_reports_router)
app.include_router(audio_router)
app.include_router(notifications_router)

@app.get("/")
def read_root():
    return {"message": "Welcome to Sakhi API 🌸. Everything is running."}

@app.get("/health")
async def health_check():
    # Public endpoint: must stay cheap. It only inspects local config and
    # never calls the NVIDIA API (that would let anyone burn the quota).
    key = settings.NVIDIA_API_KEY
    ai_configured = bool(key) and "YOUR_NVIDIA_API_KEY" not in key
    return {
        "status": "healthy",
        "database": "Supabase configured",
        "ai_agent_engine": f"NVIDIA (Chat: {settings.NVIDIA_MODEL_CHAT} | Planner: {settings.NVIDIA_MODEL_PLANNER})",
        "ai_configured": ai_configured
    }

