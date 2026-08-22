from fastapi import APIRouter

from backend.services import run_service

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health")
def health() -> dict:
    return {"status": "ok"}


@router.get("/system/capacity")
def system_capacity() -> dict:
    return run_service.system_capacity()


@router.get("/stats")
def get_stats() -> dict:
    return run_service.get_global_stats()


@router.get("/dashboard")
def get_dashboard(period: str = "7d") -> dict:
    return run_service.get_dashboard(period)
