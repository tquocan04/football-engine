from fastapi import FastAPI

from src.api.routes import health, events
from src.core.config import settings

app = FastAPI(
    title=settings.app_name,
    debug=settings.debug,
)


app.include_router(health.router)
app.include_router(events.router)