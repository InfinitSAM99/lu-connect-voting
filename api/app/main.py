from fastapi import FastAPI

from app.api.routes.auth import router as auth_router
from app.api.routes.students import router as students_router
from app.api.routes.student_auth import router as student_auth_router
from app.api.routes.elections import router as elections_router
from app.api.routes.candidates import router as candidates_router
from app.api.routes.student_me import router as student_me_router
from app.api.routes.voting import router as voting_router
from app.api.routes.observer import router as observer_router
from app.core.config import settings
from app.core.security_headers import SecurityHeadersMiddleware

app = FastAPI(
    title=settings.APP_NAME,
    description="Backend API for the LU-CONNECT-VOTING platform",
    version=settings.APP_VERSION,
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
