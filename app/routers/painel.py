from fastapi import APIRouter, Query

from app import painel
from app.database import get_db, get_redis

router = APIRouter(prefix="/painel", tags=["Painel operacional (Redis)"])


@router.get("")
async def ver_painel(limite: int = Query(10, ge=1, le=50)):
    return await painel.obter_painel(get_redis(), get_db(), limite)


@router.post("/reconstruir")
async def reconstruir_painel():
    return await painel.reconstruir(get_redis(), get_db())
