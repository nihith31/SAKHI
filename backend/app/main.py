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
    description="Multi-agent backend running Google Gemini models (NVIDIA fallback), backed by Supabase.",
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
    return {
        "status": "healthy",
        "database": "Supabase configured",
        "ai_agent_engine": f"Gemini (Chat: {settings.CHAT_MODEL} | Planner: {settings.PLANNER_MODEL})",
        "ai_configured": bool(settings.GEMINI_API_KEY),
        "fallback_configured": bool(settings.NVIDIA_API_KEY)
    }

