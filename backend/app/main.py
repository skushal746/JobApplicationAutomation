import logging
import os
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session

from .config import settings
from .database import SessionLocal, get_db, init_db
from .generation import fail_interrupted
from .document_routes import router as document_router
from .routes import router
from .seed import run_seeds

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)-5s %(name)s: %(message)s",
)
logger = logging.getLogger("app.startup")
# httpx logs every outgoing request at INFO; the app logs its own steps, so keep httpx to warnings.
logging.getLogger("httpx").setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    logger.info("Starting backend")
    init_db()
    with SessionLocal() as db:
        recovered = fail_interrupted(db)
    if recovered:
        logger.warning("Marked %d generation(s) interrupted by the last shutdown as FAILED", recovered)
    if settings.run_seeds:
        with SessionLocal() as db:
            run_seeds(db)
    logger.info("Backend ready")
    yield
    logger.info("Backend stopping")


app = FastAPI(title="Application Manager API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)
app.include_router(document_router)


@app.get("/api/health", tags=["health"])
def health(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"status": "ok"}
