from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from .database.engine import init_db
from .config import settings
from .api.routes import repositories, dashboard, debt, risk, prediction


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="Codebase Health Monitor",
    description="Intelligent codebase health monitoring with debt tracking, risk analysis, and fault prediction",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(repositories.router, prefix="/api/v1")
app.include_router(dashboard.router, prefix="/api/v1")
app.include_router(debt.router, prefix="/api/v1")
app.include_router(risk.router, prefix="/api/v1")
app.include_router(prediction.router, prefix="/api/v1")


@app.get("/api/health")
def health_check():
    return {"status": "ok", "version": "1.0.0"}
