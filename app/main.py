from fastapi import FastAPI

from app.api import admin, health, learners, login, practice
from app.logs import RequestLog, set_up_logging

set_up_logging()

app = FastAPI(title="Spanish ITS")
app.add_middleware(RequestLog)

app.include_router(health.router)
app.include_router(login.router)
app.include_router(learners.router)
app.include_router(practice.router)
app.include_router(admin.router)
