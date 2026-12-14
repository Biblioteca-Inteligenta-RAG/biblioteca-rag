import time
from pathlib import Path

from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.staticfiles import StaticFiles
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from src.backend import telemetry
from src.backend.errors import AppError, error_body
from src.backend.routes import router
app = FastAPI(
    title="Bibliotecă Inteligentă Offline – API",
    version="0.1.0",
    docs_url=None,   # oprim pagina implicită (care folosește internetul)
    redoc_url=None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

STATIC_DIR = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

FRONTEND_DIR = Path(__file__).parent.parent / "frontend"


@app.get("/docs", include_in_schema=False)
def swagger_docs():
    """Pagina de documentație, cu fișierele servite local (merge fără internet)."""
    return get_swagger_ui_html(
        openapi_url="/openapi.json",
        title="Bibliotecă Inteligentă Offline – API",
        swagger_js_url="/static/swagger-ui-bundle.js",
        swagger_css_url="/static/swagger-ui.css",
        swagger_favicon_url="data:,",
    )

# Legăm rutele din fișierele lor la server
app.include_router(router, prefix="/api/v1")


# ---------- Măsurarea timpilor ----------
@app.middleware("http")
async def measure_time(request: Request, call_next):
    """Măsoară cât durează fiecare cerere (pentru /metrics)."""
    start = time.perf_counter()
    response = await call_next(request)
    telemetry.record(request.method, request.url.path, (time.perf_counter() - start) * 1000)
    return response


# ---------- Tratarea erorilor ----------
@app.exception_handler(AppError)
async def handle_app_error(request: Request, exc: AppError):
    return JSONResponse(
              status_code=exc.status_code,
        content=error_body(exc.code, exc.message, exc.details),
    )


@app.exception_handler(RequestValidationError)
async def handle_validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=422,
                content=error_body("VALIDATION_ERROR", "Datele trimise au un format greșit."),
    )

# Interfața web (src/frontend/) servită la /
# Trebuie montată ULTIMA, altfel ar acoperi rutele API.
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")

if __name__ == "__main__":
    import uvicorn

    uvicorn.run("src.backend.app:app", host="127.0.0.1", port=8000, reload=True)