"""Charges cards through a simulated card acquirer."""
import asyncio
import random
import uuid

from common import UpstreamError, create_app, faults, log
from pydantic import BaseModel

app = create_app()


class Charge(BaseModel):
    amount: int


@app.post("/charge")
async def charge(body: Charge):
    await asyncio.sleep(random.uniform(0.01, 0.05))
    if faults.get("expired_key"):
        log("error", "Acquirer rejected the charge: 401 Unauthorized, API key expired")
        raise UpstreamError("acquirer rejected credentials")
    return {"payment_id": uuid.uuid4().hex[:12], "amount": body.amount}
