import logging
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .config import HOST

logger = logging.getLogger("yashna")


class Health(BaseModel):
    status: Literal["ok"] = "ok"


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Backend started")
    try:
        yield
    finally:
        logger.info("Backend stopped")


def create_app() -> FastAPI:
    app = FastAPI(title="YASHNA", openapi_url=None, lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[HOST, "localhost"])

    @app.get("/health", response_model=Health)
    async def health() -> Health:
        return Health()

    return app
