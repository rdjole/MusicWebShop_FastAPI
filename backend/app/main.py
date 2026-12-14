"""FastAPI application: wiring, error handling and API documentation settings."""

import logging
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import __version__
from app.api.routes import router
from app.core.config import settings
from app.db.database import Base, engine
from app.models import entities  # noqa: F401 - registers the ORM tables
from app.schemas.schemas import HealthOut, RootOut

log = logging.getLogger("musicwebshop")

# ============================================================================ documentation

API_DESCRIPTION = """
Python (FastAPI) version of the MusicWebShop .NET 8 backend.

**How to try the protected endpoints here**

1. Call `POST /api/auth/login` (or `/api/auth/register`) and copy the `token` from the response.
2. Click **Authorize** (top right) and paste the token. Swagger then sends it automatically.

Every endpoint states which **roles** may call it. Errors are returned as problem details
(RFC 9457 style); `detail` is always a text message.
"""

# The order of this list is the order of the sections in Swagger UI.
OPENAPI_TAGS = [
    {"name": "System", "description": "Service status."},
    {
        "name": "Authentication",
        "description": "`/api/auth` - register a customer account and log in.",
    },
    {
        "name": "Items",
        "description": "`/api/items` - music catalogue (vinyl, CD, cassette); reading is public.",
    },
    {
        "name": "Users",
        "description": "`/api/users` - customer/employee administration and own profile.",
    },
    {
        "name": "Carts",
        "description": "`/api/carts` - orders. A cart stays `pending` until it is paid.",
    },
    {
        "name": "Cart items",
        "description": "`/api/carts/cartItems` - lines of a cart; they reserve and release stock.",
    },
    {
        "name": "Payments",
        "description": "`/api/payments` - Stripe Checkout, payment status and the Stripe webhook.",
    },
]

# RFC 9110 section for each status, same mapping as the .NET GlobalExceptionHandler.
_PROBLEM_TYPE_SECTION = {400: "15.5.1", 401: "15.5.2", 403: "15.5.4", 404: "15.5.5", 409: "15.5.10"}
_PROBLEM_TITLE = {
    400: "Bad request",
    401: "Unauthorized",
    403: "Forbidden",
    404: "Resource not found",
    405: "Method not allowed",
    409: "Conflict",
    502: "Bad gateway",
    503: "Service unavailable",
}


# ============================================================================ application


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Fail at startup (not on the first login) if the JWT secret is missing or a placeholder.
    settings.validate_jwt_secret()
    # Safe initialisation: create missing tables only; never drop or reset existing data.
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title=settings.app_name,
    version=__version__,
    description=API_DESCRIPTION,
    openapi_tags=OPENAPI_TAGS,
    swagger_ui_parameters={
        "docExpansion": "none",  # start with every section collapsed
        "persistAuthorization": True,  # keep the token after a page reload
        "displayRequestDuration": True,
    },
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(router, prefix="/api")


@app.get("/", tags=["System"], response_model=RootOut, summary="Service information")
def root() -> RootOut:
    """Tells you the service is up and where the interactive documentation lives."""
    return RootOut(name=settings.app_name, status="running", docs="/docs")


@app.get("/health", tags=["System"], response_model=HealthOut, summary="Health check")
def health() -> HealthOut:
    """Cheap liveness probe: always `{"status": "ok"}` while the process is running."""
    return HealthOut(status="ok")


# ============================================================================ error handling


def problem(status: int, title: str, detail: str | None, request: Request, **extra) -> JSONResponse:
    """Build an RFC 9457 style error response."""
    section = _PROBLEM_TYPE_SECTION.get(status, "15.6.1")
    body = {
        "type": f"https://tools.ietf.org/html/rfc9110#section-{section}",
        "title": title,
        "status": status,
        "detail": detail,
        "instance": f"{request.method} {request.url.path}",
        "traceId": str(uuid.uuid4()),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    body.update(extra)
    return JSONResponse(status_code=status, content=body)


# Registered for Starlette's class so that router-level 404/405 are also problem details.
@app.exception_handler(StarletteHTTPException)
async def http_problem_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    title = _PROBLEM_TITLE.get(exc.status_code, "Request failed")
    response = problem(exc.status_code, title, str(exc.detail), request)
    if exc.headers:
        response.headers.update(exc.headers)
    return response


@app.exception_handler(RequestValidationError)
async def validation_problem_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    errors = [
        {
            "loc": [str(part) for part in error.get("loc", [])],
            "msg": error.get("msg", "Invalid value"),
            "type": error.get("type", "value_error"),
        }
        for error in exc.errors()
    ]
    # The Angular client shows `error.error.detail` as text, so `detail` must be a string;
    # the structured list is kept under `errors`.
    messages = []
    for error in errors:
        field = ".".join(error["loc"][1:]) or "body"
        messages.append(f"{field}: {error['msg']}")
    summary = "; ".join(messages) or "Invalid request"
    return problem(400, "Bad request", summary, request, errors=errors)


@app.exception_handler(IntegrityError)
async def integrity_problem_handler(request: Request, exc: IntegrityError) -> JSONResponse:
    # A concurrent duplicate e-mail / cart line that slipped past the pre-checks.
    log.warning("Integrity error on %s %s: %s", request.method, request.url.path, exc.orig)
    return problem(409, "Conflict", "The request conflicts with existing data", request)


@app.exception_handler(Exception)
async def unhandled_problem_handler(request: Request, exc: Exception) -> JSONResponse:
    log.exception("Unhandled exception on %s %s", request.method, request.url.path)
    detail = str(exc) if settings.is_development else None
    response = problem(500, "An unexpected error occurred", detail, request)

    # Starlette runs this handler outside the CORS middleware. Without these headers the browser
    # would hide the 500 response and the Angular app would only see an opaque CORS failure.
    origin = request.headers.get("origin")
    if origin in settings.cors_origin_list:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Allow-Credentials"] = "true"
        response.headers["Vary"] = "Origin"
    return response
