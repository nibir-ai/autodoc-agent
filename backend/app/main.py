import logging
import os
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.config import get_settings
from app.api.routes import generate, auth

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)s  %(name)s — %(message)s",
)
logger   = logging.getLogger(__name__)
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    import os
    os.makedirs(settings.output_dir, exist_ok=True)
    
    # Load settings from database on startup
    try:
        from app.utils.drive_storage import get_storage
        db = get_storage()
        state = db.load_db()
        db_settings = state.get("settings", {})
        if db_settings:
            logger.info("Loading saved settings from database...")
            for key, val in db_settings.items():
                if hasattr(settings, key) and val:
                    setattr(settings, key, val)
    except Exception as e:
        logger.warning(f"Failed to load settings from database on startup: {e}")

    logger.info("AutoDoc Agent API starting...")
    logger.info(f"LLM: {settings.llm_provider} / {settings.ollama_model if settings.llm_provider == 'ollama' else (settings.openai_model if settings.llm_provider == 'openai' else settings.gemini_model)}")
    logger.info(f"Output dir: {settings.output_dir}")
    yield
    logger.info("Shutting down.")


app = FastAPI(
    title        = "AutoDoc Agent",
    description  = "Multi-agent codebase documentation generator using LangGraph + MCP.",
    version      = "0.1.0",
    lifespan     = lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins  = ["*"],
    allow_methods  = ["*"],
    allow_headers  = ["*"],
)

app.include_router(generate.router, prefix="/api/v1")
app.include_router(auth.router, prefix="/api/v1")


@app.get("/health")
async def health():
    return {
        "status":  "ok",
        "version": "0.1.0",
        "llm":     f"{settings.llm_provider}/{settings.ollama_model}",
    }


# Serve frontend static files
static_dir = os.path.join(os.path.dirname(__file__), "..", "static")
os.makedirs(static_dir, exist_ok=True)
app.mount("/", StaticFiles(directory=static_dir, html=True), name="static")