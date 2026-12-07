from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes.auth import router as auth_router
from app.api.routes.students import router as students_router
from app.api.routes.student_auth import router as student_auth_router
from app.api.routes.elections import router as elections_router
from app.api.routes.candidates import router as candidates_router
from app.api.routes.student_me import router as student_me_router
from app.api.routes.voting import router as voting_router
from app.api.routes.observer import router as observer_router
from app.api.routes.audit import router as audit_router
from app.api.routes.results import router as results_router
from app.api.routes.trustee_signatures import router as trustee_signatures_router
from app.api.routes.universities import router as universities_router
from app.core.body_limit import BodyLimitMiddleware
import os

from app.core import prod_guard
from app.core.config import settings
from app.core.security_headers import SecurityHeadersMiddleware
from app.core.web_policy import docs_urls, parse_cors_origins

if settings.LU_ENV == "production":
    prod_guard.enforce(settings, os.getenv("LU_RATE_LIMIT_ENABLED"))

app = FastAPI(
    title=settings.APP_NAME,
    description="Backend API for the LU-CONNECT-VOTING platform",
    version=settings.APP_VERSION,
    **docs_urls(settings.LU_ENABLE_API_DOCS),
)

# The last one added runs first: security headers, then CORS, then size limit.
app.add_middleware(BodyLimitMiddleware)
_cors_origins = parse_cors_origins(settings.LU_CORS_ORIGINS)
if _cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )
app.add_middleware(SecurityHeadersMiddleware)

# ----------------------------------------------------------------------
# Routers
# ----------------------------------------------------------------------
app.include_router(auth_router)
app.include_router(students_router)
app.include_router(student_auth_router)
app.include_router(elections_router)
app.include_router(candidates_router)
app.include_router(student_me_router)
app.include_router(voting_router)
app.include_router(observer_router)
app.include_router(trustee_signatures_router)
app.include_router(results_router)
app.include_router(audit_router)
app.include_router(universities_router)


# ----------------------------------------------------------------------
# Health / status
# ----------------------------------------------------------------------
@app.get("/")
async def root():
    return {
        "project": "LU-CONNECT-VOTING",
        "status": "running",
        "message": "Voting platform API is operational",
    }


@app.get("/health")
async def health():
    return {
        "status": "healthy",
    }
