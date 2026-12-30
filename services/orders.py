"""Creates orders: reserves stock, charges the card, then writes to Postgres."""
import asyncio
import os
from contextlib import asynccontextmanager

import httpx
import psycopg
from common import UpstreamError, call, create_app, faults, log, probe_forever
from psycopg_pool import AsyncConnectionPool, PoolTimeout
from pydantic import BaseModel, Field

DSN = os.environ.get("DATABASE_URL", "postgresql://shop:shop@postgres:5432/shop")
leaked: list = []


class Order(BaseModel):
    sku: str
    quantity: int = Field(gt=0, le=20)


async def probe():
    async with await psycopg.AsyncConnection.connect(DSN, connect_timeout=2) as conn:
        await conn.execute("SELECT 1")


async def create_table():
    async with await psycopg.AsyncConnection.connect(DSN) as conn:
        await conn.execute(
            "CREATE TABLE IF NOT EXISTS orders (id BIGSERIAL PRIMARY KEY, sku TEXT NOT NULL,"
            " quantity INT NOT NULL, payment_id TEXT NOT NULL, created_at TIMESTAMPTZ DEFAULT now())")


async def reap_leaks(pool):
    """Give leaked connections back once the pool_leak fault is cleared."""
    while True:
        if leaked and faults.active.get("type") != "pool_leak":
            while leaked:
                await pool.putconn(leaked.pop())
        await asyncio.sleep(1)


@asynccontextmanager
async def lifespan(app):
    await create_table()
    async with (
        httpx.AsyncClient(timeout=1.5) as app.state.client,
        AsyncConnectionPool(DSN, min_size=2, max_size=5, timeout=1.5, reconnect_timeout=20,
                            check=AsyncConnectionPool.check_connection) as app.state.pool,
    ):
        tasks = [asyncio.create_task(probe_forever("postgres", probe)),
                 asyncio.create_task(reap_leaks(app.state.pool))]
        yield
        for task in tasks:
            task.cancel()


app = create_app(lifespan, library_peers={"psycopg": "postgres"})


@app.post("/orders")
async def create_order(order: Order):
    client, pool = app.state.client, app.state.pool
    await call(client, "inventory", "POST", "/reserve", json=order.model_dump())
    payment = await call(client, "payments", "POST", "/charge", json={"amount": order.quantity * 1999})
    try:
        if faults.get("pool_leak"):
            leaked.append(await pool.getconn())
        async with pool.connection() as conn:
            cursor = await conn.execute(
                "INSERT INTO orders (sku, quantity, payment_id) VALUES (%s, %s, %s) RETURNING id",
                (order.sku, order.quantity, payment["payment_id"]))
            order_id = (await cursor.fetchone())[0]
    except PoolTimeout as exc:
        stats = pool.get_stats()
        log("error", f"Connection pool timeout: {exc}", peer="postgres",
            pool_size=stats.get("pool_size"), pool_available=stats.get("pool_available"))
        raise UpstreamError("could not save order") from exc
    except psycopg.OperationalError as exc:
        log("error", f"Database error: {exc}", peer="postgres")
        raise UpstreamError("could not save order") from exc
    return {"order_id": order_id, "payment_id": payment["payment_id"]}
