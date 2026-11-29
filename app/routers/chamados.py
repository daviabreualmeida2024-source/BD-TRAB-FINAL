from bson import ObjectId
from fastapi import APIRouter, HTTPException, Query
from pymongo import ReturnDocument

from app import config, painel
from app.database import get_db, get_redis
from app.models import (
    Chamado,
    ChamadoCriar,
    ChamadoResumo,
    Interacao,
    InteracaoCriar,
    PaginaInteracoes,
    Papel,
    Prioridade,
    ResponsavelAlterar,
    Situacao,
    SituacaoAlterar,
)
from app.utils import agora, oid, saida

router = APIRouter(prefix="/chamados", tags=["Chamados"])

PROJECAO_LISTA = {"descricao": 0, "ultimas_interacoes": 0}


async def _buscar_usuario(usuario_id: str, campo: str, papel: Papel | None = None) -> dict:
    u = await get_db().usuarios.find_one({"_id": oid(usuario_id, campo)})
    if not u:
        raise HTTPException(404, f"{campo}: usuário não encontrado")
    if papel and u["papel"] != papel.value:
        raise HTTPException(422, f"{campo}: usuário precisa ter papel '{papel.value}'")
    return u


def _ref(u: dict) -> dict:
    return {"id": str(u["_id"]), "nome": u["nome"]}


async def _buscar_chamado(chamado_id: str) -> dict:
    c = await get_db().chamados.find_one({"_id": oid(chamado_id, "chamado_id")})
    if not c:
        raise HTTPException(404, "Chamado não encontrado")
    return c


def _nova_interacao(chamado_id: ObjectId, tipo: str, autor: dict, mensagem=None, de=None, para=None) -> dict:
    inter = {
        "_id": ObjectId(),
        "chamado_id": chamado_id,
        "tipo": tipo,
        "autor": _ref(autor),
        "criado_em": agora(),
    }
    if mensagem is not None:
        inter["mensagem"] = mensagem
    if de is not None or para is not None:
        inter["de"], inter["para"] = de, para
    return inter


async def _registrar(antes: dict, inter: dict, set_extra: dict | None = None) -> dict:
    db = get_db()
    embutida = {k: v for k, v in inter.items() if k != "chamado_id"}
    depois = await db.chamados.find_one_and_update(
        {"_id": antes["_id"], "atualizado_em": antes["atualizado_em"]},
        {
            "$set": {"atualizado_em": inter["criado_em"], **(set_extra or {})},
            "$inc": {"total_interacoes": 1},
            "$push": {"ultimas_interacoes": {"$each": [embutida], "$slice": -config.ULTIMAS_INTERACOES}},
        },
        return_document=ReturnDocument.AFTER,
    )
    if depois is None:
        raise HTTPException(409, "O chamado foi alterado por outra pessoa. Recarregue e tente novamente.")
    await db.interacoes.insert_one(inter)
    await painel.sincronizar(get_redis(), antes, depois)
    return depois


@router.post("", response_model=Chamado, status_code=201)
async def criar_chamado(dados: ChamadoCriar):
    solicitante = await _buscar_usuario(dados.solicitante_id, "solicitante_id")
    momento = agora()
    chamado_id = ObjectId()
    abertura = _nova_interacao(chamado_id, "abertura", solicitante, mensagem="Chamado aberto")
    abertura["criado_em"] = momento

    doc = {
        "_id": chamado_id,
        "titulo": dados.titulo,
        "descricao": dados.descricao,
        "solicitante": _ref(solicitante),
        "categoria": dados.categoria.lower(),
        "prioridade": dados.prioridade.value,
        "prioridade_nivel": config.PESO_PRIORIDADE[dados.prioridade.value],
        "situacao": Situacao.aberto.value,
        "ativo": True,
        "responsavel": None,
        "criado_em": momento,
        "atualizado_em": momento,
        "encerrado_em": None,
        "total_interacoes": 1,
        "ultimas_interacoes": [{k: v for k, v in abertura.items() if k != "chamado_id"}],
    }
    db = get_db()
    await db.chamados.insert_one(doc)
    await db.interacoes.insert_one(abertura)
    await painel.sincronizar(get_redis(), None, doc)
    return saida(doc)


@router.get("", response_model=list[ChamadoResumo])
async def listar_chamados(
    situacao: Situacao | None = None,
    prioridade: Prioridade | None = None,
    categoria: str | None = None,
    limite: int = Query(20, ge=1, le=100),
    pular: int = Query(0, ge=0),
):
    filtro: dict = {}
    if situacao:
        filtro["situacao"] = situacao.value
    if prioridade:
        filtro["prioridade_nivel"] = config.PESO_PRIORIDADE[prioridade.value]
    if categoria:
        filtro["categoria"] = categoria.lower()
    cursor = (
        get_db().chamados.find(filtro, PROJECAO_LISTA)
        .sort([("prioridade_nivel", -1), ("atualizado_em", -1)])
        .skip(pular).limit(limite)
    )
    return [saida(c) async for c in cursor]


@router.get("/urgentes", response_model=list[ChamadoResumo])
async def chamados_mais_urgentes(limite: int = Query(10, ge=1, le=100)):
    cursor = (
        get_db().chamados.find({"ativo": True}, PROJECAO_LISTA)
        .sort([("prioridade_nivel", -1), ("criado_em", 1)])
        .limit(limite)
    )
    return [saida(c) async for c in cursor]


@router.get("/recentes", response_model=list[ChamadoResumo])
async def chamados_atualizados_recentemente(limite: int = Query(20, ge=1, le=100)):
    cursor = get_db().chamados.find({}, PROJECAO_LISTA).sort("atualizado_em", -1).limit(limite)
    return [saida(c) async for c in cursor]


@router.get("/{chamado_id}", response_model=Chamado)
async def consultar_chamado(chamado_id: str):
    return saida(await _buscar_chamado(chamado_id))


@router.get("/{chamado_id}/interacoes", response_model=PaginaInteracoes)
async def historico_do_chamado(
    chamado_id: str,
    limite: int = Query(50, ge=1, le=200),
    antes_de: str | None = Query(None, description="id da última interação da página anterior"),
):
    c = await _buscar_chamado(chamado_id)
    filtro: dict = {"chamado_id": c["_id"]}
    if antes_de:
        filtro["_id"] = {"$lt": oid(antes_de, "antes_de")}
    itens = [
        saida(i)
        async for i in get_db().interacoes.find(filtro).sort("_id", -1).limit(limite)
    ]
    return {
        "chamado_id": str(c["_id"]),
        "total": c["total_interacoes"],
        "interacoes": itens,
        "proximo_cursor": itens[-1]["id"] if len(itens) == limite else None,
    }


@router.post("/{chamado_id}/interacoes", response_model=Interacao, status_code=201)
async def adicionar_interacao(chamado_id: str, dados: InteracaoCriar):
    antes = await _buscar_chamado(chamado_id)
    if antes["situacao"] == Situacao.fechado.value:
        raise HTTPException(409, "Chamado fechado não aceita novas interações. Reabra-o antes.")
    autor = await _buscar_usuario(dados.autor_id, "autor_id")
    inter = _nova_interacao(antes["_id"], "mensagem", autor, mensagem=dados.mensagem)
    await _registrar(antes, inter)
    return saida(inter)


@router.patch("/{chamado_id}/situacao", response_model=Chamado)
async def alterar_situacao(chamado_id: str, dados: SituacaoAlterar):
    antes = await _buscar_chamado(chamado_id)
    nova = dados.situacao.value
    if antes["situacao"] == nova:
        raise HTTPException(409, f"O chamado já está na situação '{nova}'")
    autor = await _buscar_usuario(dados.autor_id, "autor_id")

    ativo = nova not in config.SITUACOES_ENCERRADAS
    inter = _nova_interacao(
        antes["_id"], "mudanca_situacao", autor,
        mensagem=dados.comentario, de=antes["situacao"], para=nova,
    )
    set_extra = {
        "situacao": nova,
        "ativo": ativo,
        "encerrado_em": None if ativo else inter["criado_em"],
    }
    return saida(await _registrar(antes, inter, set_extra))


@router.patch("/{chamado_id}/responsavel", response_model=Chamado)
async def alterar_responsavel(chamado_id: str, dados: ResponsavelAlterar):
    antes = await _buscar_chamado(chamado_id)
    novo = await _buscar_usuario(dados.responsavel_id, "responsavel_id", Papel.atendente)
    atual = antes.get("responsavel")
    if atual and atual["id"] == str(novo["_id"]):
        raise HTTPException(409, "Este atendente já é o responsável")
    autor = await _buscar_usuario(dados.autor_id, "autor_id")

    inter = _nova_interacao(
        antes["_id"], "mudanca_responsavel", autor,
        mensagem=dados.comentario,
        de=atual["nome"] if atual else None,
        para=novo["nome"],
    )
    return saida(await _registrar(antes, inter, {"responsavel": _ref(novo)}))
