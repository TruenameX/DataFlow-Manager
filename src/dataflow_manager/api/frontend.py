"""Serve the locally built console without swallowing server routes."""

from pathlib import Path
from fastapi import Request
from starlette.responses import FileResponse
from starlette.exceptions import HTTPException

# Release packaging copies frontend/dist to this package's static directory.
_PACKAGED = Path(__file__).resolve().parents[1] / "static"
_CHECKOUT = Path(__file__).resolve().parents[3] / "frontend" / "dist"


def frontend_root():
    return _PACKAGED if (_PACKAGED / "index.html").is_file() else _CHECKOUT


async def frontend(path: str, request: Request):
    root = frontend_root().resolve()
    if path.split("/", 1)[0] in {"api", "health", "docs", "redoc", "openapi.json"}:
        raise HTTPException(404)
    candidate = (root / path).resolve()
    if not candidate.is_relative_to(root):
        raise HTTPException(404)
    if candidate.is_file():
        return FileResponse(candidate)
    # Only known client-side routes get the HTML fallback; missing assets stay 404.
    parts = path.split("/")
    route = path in ("", "sources", "settings", "metadata", "pipelines", "execution", "connectors") or (len(parts) == 2 and parts[0] in {"sources", "pipelines", "execution"} and bool(parts[1]) and "." not in parts[1])
    if not route or not (root / "index.html").is_file():
        raise HTTPException(404)
    return FileResponse(root / "index.html")
