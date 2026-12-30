"""Steady checkout traffic, so that failures have something to break."""
import asyncio
import os
import random
from contextlib import asynccontextmanager

import httpx
from common import create_app, faults

RPS = float(os.environ.get("LOAD_RPS", "8"))


async def checkout(client):
    order = {"sku": random.choice(["keyboard", "monitor", "mouse", "webcam"]),
             "quantity": random.randint(1, 4)}
    if faults.get("bad_requests"):
        order = random.choice([{"sku": "floppy-disk", "quantity": 1}, {"sku": "mouse", "quantity": -3}])
    try:
        await client.post("http://gateway:8000/checkout", json=order)
    except httpx.HTTPError:
        pass  # the gateway being down is the platform's problem to notice


async def generate():
    pending = set()
    async with httpx.AsyncClient(timeout=6) as client:
        while True:
            task = asyncio.create_task(checkout(client))
            pending.add(task)
            task.add_done_callback(pending.discard)
            await asyncio.sleep(random.expovariate(RPS))


@asynccontextmanager
async def lifespan(app):
    task = asyncio.create_task(generate())
    yield
    task.cancel()


app = create_app(lifespan)
