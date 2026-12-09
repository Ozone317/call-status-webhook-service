from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request

from . import service
from .db import create_pool
from .models import CallOut, IngestResult, WebhookEvent


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.pool = await create_pool()
    yield
    await app.state.pool.close()


app = FastAPI(title="Call Status Webhook Service", lifespan=lifespan)


@app.post("/webhooks/call-events", response_model=IngestResult)
async def receive_event(event: WebhookEvent, request: Request) -> IngestResult:
    """Idempotent: re-delivery of an event_id returns 200 with result=duplicate."""
    return await service.ingest(request.app.state.pool, event)


@app.get("/calls/{call_id}", response_model=CallOut)
async def get_call(call_id: str, request: Request) -> CallOut:
    call = await service.get_call(request.app.state.pool, call_id)
    if call is None:
        raise HTTPException(status_code=404, detail="call not found")
    return call


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}
