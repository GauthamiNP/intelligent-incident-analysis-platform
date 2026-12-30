"""Tracks stock in Redis and picks a warehouse for each reservation."""
import asyncio
import os
import random
from contextlib import asynccontextmanager

import redis.asyncio as redis
from common import UpstreamError, create_app, faults, log, probe_forever
from fastapi import HTTPException
from pydantic import BaseModel

SKUS = {"keyboard", "monitor", "mouse", "webcam"}
WAREHOUSES = {"north": "WH-1", "south": "WH-2"}


class Reservation(BaseModel):
    sku: str
    quantity: int


@asynccontextmanager
async def lifespan(app):
    app.state.redis = redis.Redis(host=os.environ.get("REDIS_HOST", "redis"),
                                  socket_timeout=1, socket_connect_timeout=1)
    task = asyncio.create_task(probe_forever("redis", app.state.redis.ping))
    yield
    task.cancel()
    await app.state.redis.aclose()


app = create_app(lifespan)


@app.post("/reserve")
async def reserve(item: Reservation):
    if item.sku not in SKUS:
        raise HTTPException(404, f"Unknown SKU {item.sku}")
    region = random.choice(list(WAREHOUSES))
    if faults.get("bad_region"):
        region = "west"  # a region the code was never taught about
    warehouse = WAREHOUSES[region]
    try:
        reserved = await app.state.redis.incrby(f"reserved:{warehouse}:{item.sku}", item.quantity)
    except redis.RedisError as exc:
        log("error", f"Redis command failed: {exc or type(exc).__name__}", peer="redis",
            error=type(exc).__name__)
        raise UpstreamError("stock lookup failed") from exc
    return {"warehouse": warehouse, "reserved": reserved}
