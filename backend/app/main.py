import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.api.routes import generate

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
    logger.info("AutoDoc Agent API starting...")
    logger.info(f"LLM: {settings.llm_provider} / {settings.ollama_model if settings.llm_provider == 'ollama' else settings.openai_model}")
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


@app.get("/health")
async def health():
    return {
        "status":  "ok",
        "version": "0.1.0",
        "llm":     f"{settings.llm_provider}/{settings.ollama_model}",
    }