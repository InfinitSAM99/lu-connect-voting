from fastapi import FastAPI

from app.core.config import settings

app = FastAPI(
    title=settings.APP_NAME,
    description="Backend API for the LU-CONNECT-VOTING platform",
    version=settings.APP_VERSION,
)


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
