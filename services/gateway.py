"""Public entry point. Forwards checkouts to orders."""
from contextlib import asynccontextmanager

import httpx
from common import call, create_app
from fastapi import Request


@asynccontextmanager
async def lifespan(app):
    async with httpx.AsyncClient(timeout=4.0) as app.state.client:
        yield


app = create_app(lifespan)


@app.post("/checkout")
async def checkout(request: Request):
    return await call(app.state.client, "orders", "POST", "/orders", json=await request.json())
