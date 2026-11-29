from fastapi import APIRouter, HTTPException, Query
from pymongo.errors import DuplicateKeyError

from app.database import get_db
from app.models import ChamadoResumo, Papel, Situacao, Usuario, UsuarioCriar
from app.utils import oid, saida

router = APIRouter(tags=["Usuários e atendentes"])

PROJECAO_LISTA = {"descricao": 0, "ultimas_interacoes": 0}


@router.post("/usuarios", response_model=Usuario, status_code=201)
async def criar_usuario(dados: UsuarioCriar):
    doc = dados.model_dump()
    doc["email"] = doc["email"].lower()
    try:
        res = await get_db().usuarios.insert_one(doc)
    except DuplicateKeyError:
        raise HTTPException(409, "Já existe um usuário com este e-mail")
    doc["_id"] = res.inserted_id
    return saida(doc)


@router.get("/usuarios", response_model=list[Usuario])
async def listar_usuarios(papel: Papel | None = None):
    filtro = {"papel": papel.value} if papel else {}
    return [saida(u) async for u in get_db().usuarios.find(filtro).sort("nome", 1)]


@router.get("/usuarios/{usuario_id}/chamados", response_model=list[ChamadoResumo])
async def listar_chamados_do_usuario(
    usuario_id: str,
    situacao: Situacao | None = None,
    limite: int = Query(20, ge=1, le=100),
    pular: int = Query(0, ge=0),
):
    oid(usuario_id, "usuario_id")
    filtro = {"solicitante.id": usuario_id}
    if situacao:
        filtro["situacao"] = situacao.value
    cursor = (
        get_db().chamados.find(filtro, PROJECAO_LISTA)
        .sort("atualizado_em", -1).skip(pular).limit(limite)
    )
    return [saida(c) async for c in cursor]


@router.get("/atendentes/{atendente_id}/chamados", response_model=list[ChamadoResumo])
async def listar_chamados_do_atendente(
    atendente_id: str,
    situacao: Situacao | None = None,
    somente_ativos: bool = True,
    limite: int = Query(20, ge=1, le=100),
    pular: int = Query(0, ge=0),
):
    oid(atendente_id, "atendente_id")
    filtro: dict = {"responsavel.id": atendente_id}
    if situacao:
        filtro["situacao"] = situacao.value
    elif somente_ativos:
        filtro["situacao"] = {"$nin": ["resolvido", "fechado"]}
    cursor = (
        get_db().chamados.find(filtro, PROJECAO_LISTA)
        .sort("atualizado_em", -1).skip(pular).limit(limite)
    )
    return [saida(c) async for c in cursor]
