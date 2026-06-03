from pydantic import BaseModel
from typing import Optional


class GenerateRequest(BaseModel):
    repo_url: str
    language: str = "auto"          # auto | python | javascript
    include_docstrings: bool = True
    include_readme: bool = True
    include_api_docs: bool = True
    max_files: int = 30


class FileDoc(BaseModel):
    path: str
    language: str
    original_content: str
    documented_content: str
    functions_documented: int
    classes_documented: int


class GenerateResponse(BaseModel):
    repo_url: str
    repo_name: str
    status: str
    files_processed: int
    readme_content: str
    api_docs_content: str
    file_docs: list[FileDoc]
    total_functions: int
    total_classes: int
    error: Optional[str] = None


class GenerateStatusResponse(BaseModel):
    job_id: str
    status: str          # pending | running | done | error
    progress: int        # 0-100
    message: str
    result: Optional[GenerateResponse] = None
    files: Optional[list[dict]] = None


class LoginRequest(BaseModel):
    username: str
    password: str


class LoginResponse(BaseModel):
    username: str
    status: str
    message: str


class LinkProviderRequest(BaseModel):
    provider: str
    identity: str


class SettingsUpdateRequest(BaseModel):
    llm_provider: Optional[str] = None
    openai_model: Optional[str] = None
    openai_api_key: Optional[str] = None
    gemini_model: Optional[str] = None
    gemini_api_key: Optional[str] = None
    github_token: Optional[str] = None
    gitlab_token: Optional[str] = None
