"""FastAPI app, port 8002.

    $env:DOCREVIEW_DEV = "1"; python -m uvicorn src.docreview.main:app --port 8002
"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from pathlib import Path

from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from src.docreview.api.routes import router
from src.docreview.config import Settings
from src.docreview.reader.page_reader import PageReader

STATIC = Path(__file__).parent / "static"


def create_app(settings: Settings | None = None, reader=None) -> FastAPI:
    s = settings or Settings()
    app = FastAPI(title="Claims document review (prototype)", version="0.1")
    app.state.settings = s
    app.state.reader = reader or PageReader(model=s.model, fallback_model=s.fallback_model, url=s.ollama_url,
                                            num_ctx=s.num_ctx, timeout_s=s.timeout_s, max_side=s.max_image_side)

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException):
        detail = exc.detail if isinstance(exc.detail, dict) else {"code": "http_error", "message": str(exc.detail)}
        return JSONResponse({"error": detail}, status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, exc: RequestValidationError):
        # field locations only: pydantic's messages echo the input, which may be document text
        where = sorted({".".join(str(p) for p in e["loc"]) for e in exc.errors()})
        return JSONResponse({"error": {"code": "invalid_request", "message": "check: " + ", ".join(where)}},
                            status_code=422)

    app.include_router(router)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/", include_in_schema=False)
    def screen():
        return FileResponse(STATIC / "index.html")

    return app


app = create_app()
