from fastapi import FastAPI

app = FastAPI(
    title="LU-CONNECT-VOTING API",
    description="Backend API for the LU-CONNECT-VOTING platform",
    version="0.1.0",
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
