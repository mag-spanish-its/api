from fastapi import FastAPI

from app.api import admin, checkpoints, dictionary, health, learners, login, practice, reports
from app.llm.config import load_models
from app.logs import RequestLog, set_up_logging

set_up_logging()
load_models()  # a mistake in llm.toml stops the start

app = FastAPI(title="Spanish ITS")
app.add_middleware(RequestLog)

app.include_router(health.router)
app.include_router(login.router)
app.include_router(learners.router)
app.include_router(practice.router)
app.include_router(dictionary.router)
app.include_router(reports.router)
app.include_router(admin.router)
app.include_router(checkpoints.router)
