"""HTTP API лицензии. Контракт стабилен для offline и будущего online."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from licensing.gate import license_gate
from licensing.runtime import start_licensed_workers

router = APIRouter()

PUBLIC_LICENSE_PATHS = {
    "/api/license/status",
    "/api/license/activate",
}


class ActivateIn(BaseModel):
    license: str = Field(min_length=1)


@router.get("/api/license/status")
async def license_status():
    return license_gate.refresh().to_dict()


@router.post("/api/license/activate")
async def license_activate(body: ActivateIn):
    status = license_gate.activate(body.license)
    if not status.active:
        raise HTTPException(status_code=400, detail=status.detail or "Лицензия отклонена")
    await start_licensed_workers()
    return status.to_dict()
