"""FastAPI app entrypoint."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app import models  # noqa: F401  (import registers Expense on Base.metadata)
from app.db import init_db
from app.routes import router


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Create tables on startup if they don't already exist."""
    init_db()
    yield


app = FastAPI(title="ExpenseFlow", lifespan=lifespan)
app.include_router(router)
