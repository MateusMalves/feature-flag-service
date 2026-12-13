from fastapi import FastAPI

from app.api import router

app = FastAPI(
    title="Feature Flag Service",
    description=(
        "Internal feature flags: kill switch, subject overrides, targeting "
        "rules and deterministic percentage rollout, per environment."
    ),
    version="0.1.0",
)
app.include_router(router)
