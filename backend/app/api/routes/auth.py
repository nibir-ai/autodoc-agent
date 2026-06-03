import logging
from fastapi import APIRouter, HTTPException, Depends
from app.models.schemas import LoginRequest, LoginResponse, LinkProviderRequest, SettingsUpdateRequest
from app.utils.drive_storage import get_storage, DriveStorage

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=LoginResponse)
async def login(request: LoginRequest, db: DriveStorage = Depends(get_storage)):
    """Authenticate username and password."""
    state = db.load_db()
    users = state.get("users", {})
    
    if request.username not in users or users[request.username]["password"] != request.password:
        raise HTTPException(status_code=401, detail="Invalid username or password.")
        
    return LoginResponse(
        username=request.username,
        status="success",
        message="Authentication successful"
    )


@router.get("/me")
async def get_me(username: str = "admin", db: DriveStorage = Depends(get_storage)):
    """Get details of the currently logged-in user session."""
    state = db.load_db()
    users = state.get("users", {})
    
    if username not in users:
        raise HTTPException(status_code=404, detail="User session not found.")
        
    user_info = users[username]
    return {
        "username": username,
        "linked_providers": user_info.get("linked_providers", {
            "gemini": None,
            "chatgpt": None,
            "github": None,
            "gitlab": None
        }),
        "gdrive_connected": db.use_drive
    }


@router.post("/link-provider")
async def link_provider(
    request: LinkProviderRequest, 
    username: str = "admin", 
    db: DriveStorage = Depends(get_storage)
):
    """Link a provider (GitHub, GitLab, ChatGPT, Gemini) account identity."""
    state = db.load_db()
    users = state.get("users", {})
    
    if username not in users:
        raise HTTPException(status_code=404, detail="User session not found.")
        
    if "linked_providers" not in users[username]:
        users[username]["linked_providers"] = {}
        
    users[username]["linked_providers"][request.provider] = request.identity
    db.save_db(state)
    
    logger.info(f"Linked provider '{request.provider}' with identity '{request.identity}' for user '{username}'")
    return {"status": "success", "linked_providers": users[username]["linked_providers"]}


@router.post("/settings")
async def update_settings(
    request: SettingsUpdateRequest,
    username: str = "admin",
    db: DriveStorage = Depends(get_storage)
):
    """Update global settings and credentials."""
    from app.config import get_settings
    config = get_settings()
    
    # 1. Update backend config (in memory)
    if request.llm_provider:
        config.llm_provider = request.llm_provider
    if request.openai_model:
        config.openai_model = request.openai_model
    if request.openai_api_key:
        config.openai_api_key = request.openai_api_key
    if request.gemini_model:
        config.gemini_model = request.gemini_model
    if request.gemini_api_key:
        config.gemini_api_key = request.gemini_api_key
    if request.github_token:
        config.github_token = request.github_token
    if request.gitlab_token:
        # Also store gitlab token in config
        config.gitlab_token = request.gitlab_token
    
    # 2. Save settings to DB
    state = db.load_db()
    if "settings" not in state:
        state["settings"] = {}
        
    state["settings"].update({
        "llm_provider": config.llm_provider,
        "openai_model": config.openai_model,
        "openai_api_key": config.openai_api_key,
        "gemini_model": getattr(config, "gemini_model", "gemini-1.5-flash"),
        "gemini_api_key": getattr(config, "gemini_api_key", ""),
        "github_token": config.github_token,
        "gitlab_token": getattr(config, "gitlab_token", "")
    })
    db.save_db(state)
    
    logger.info(f"Global configuration updated by user '{username}'")
    return {"status": "success", "message": "Settings updated successfully."}


@router.get("/launch-browser")
async def launch_browser(provider: str, username: str = "admin", db: DriveStorage = Depends(get_storage)):
    """Launch a headed browser for ChatGPT/Gemini login."""
    if provider not in ("chatgpt", "gemini"):
        raise HTTPException(status_code=400, detail="Invalid provider. Must be chatgpt or gemini.")
    
    from app.utils.browser_bot import bot_manager
    try:
        msg = await bot_manager.launch_headed_browser(provider)
        
        # Also mark linked provider on backend DB
        state = db.load_db()
        users = state.get("users", {})
        if username in users:
            if "linked_providers" not in users[username]:
                users[username]["linked_providers"] = {}
            users[username]["linked_providers"][provider] = "Browser Session"
            db.save_db(state)
            
        return {"status": "success", "message": msg}
    except Exception as e:
        logger.error(f"Failed to launch browser: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to launch browser: {str(e)}")


@router.get("/browser-status")
async def browser_status(provider: str):
    """Check if the user is authenticated in the browser session."""
    if provider not in ("chatgpt", "gemini"):
        raise HTTPException(status_code=400, detail="Invalid provider.")
        
    from app.utils.browser_bot import bot_manager
    authenticated, msg = await bot_manager.check_login_status(provider)
    return {"provider": provider, "authenticated": authenticated, "message": msg}


@router.post("/close-browser")
async def close_browser(provider: str):
    """Close active browser session for a provider."""
    if provider not in ("chatgpt", "gemini"):
        raise HTTPException(status_code=400, detail="Invalid provider.")
        
    from app.utils.browser_bot import bot_manager
    await bot_manager.close_session(provider)
    return {"status": "success", "message": f"Closed browser session for {provider}"}
