import json

from bson import ObjectId
from redis.asyncio import Redis

from app import config

K_SITUACAO = "painel:situacao"
K_ATD_ATIVOS = "painel:atendente:ativos"
K_ATD_NOMES = "painel:atendente:nomes"
K_URGENTES = "painel:urgentes"
K_RECENTES = "painel:recentes"
K_RESUMO = "painel:resumo:{}"
K_CONSTRUIDO = "painel:construido"

TTL_RESUMO_ENCERRADO = 7 * 24 * 3600


def score_urgencia(chamado: dict) -> float:
    return chamado["prioridade_nivel"] * 1e10 - chamado["criado_em"].timestamp()


def _resumo(chamado: dict) -> str:
    resp = chamado.get("responsavel")
    return json.dumps(
        {
            "id": str(chamado["_id"]),
            "titulo": chamado["titulo"],
            "prioridade": chamado["prioridade"],
            "situacao": chamado["situacao"],
            "categoria": chamado["categoria"],
            "solicitante": chamado["solicitante"]["nome"],
            "responsavel": resp["nome"] if resp else None,
            "atualizado_em": chamado["atualizado_em"].isoformat(),
        },
        ensure_ascii=False,
    )


def _responsavel_ativo(chamado: dict | None) -> str | None:
    if not chamado or not chamado.get("ativo") or not chamado.get("responsavel"):
        return None
    return chamado["responsavel"]["id"]


async def sincronizar(r: Redis, antes: dict | None, depois: dict) -> None:
    cid = str(depois["_id"])
    pipe = r.pipeline(transaction=True)

    if antes is None or antes["situacao"] != depois["situacao"]:
        if antes is not None:
            pipe.hincrby(K_SITUACAO, antes["situacao"], -1)
        pipe.hincrby(K_SITUACAO, depois["situacao"], 1)

    resp_antes = _responsavel_ativo(antes)
    resp_depois = _responsavel_ativo(depois)
    if resp_antes != resp_depois:
        if resp_antes:
            pipe.hincrby(K_ATD_ATIVOS, resp_antes, -1)
        if resp_depois:
            pipe.hincrby(K_ATD_ATIVOS, resp_depois, 1)
            pipe.hset(K_ATD_NOMES, resp_depois, depois["responsavel"]["nome"])

    if depois["ativo"]:
        pipe.zadd(K_URGENTES, {cid: score_urgencia(depois)})
    else:
        pipe.zrem(K_URGENTES, cid)

    pipe.zadd(K_RECENTES, {cid: depois["atualizado_em"].timestamp()})
    pipe.zremrangebyrank(K_RECENTES, 0, -(config.MAX_RECENTES + 1))

    chave_resumo = K_RESUMO.format(cid)
    if depois["ativo"]:
        pipe.set(chave_resumo, _resumo(depois))
    else:
        pipe.set(chave_resumo, _resumo(depois), ex=TTL_RESUMO_ENCERRADO)

    await pipe.execute()


async def _resumos(r: Redis, db, ids: list[str]) -> list[dict]:
    if not ids:
        return []
    valores = await r.mget([K_RESUMO.format(i) for i in ids])
    resultado = []
    for cid, valor in zip(ids, valores):
        if valor:
            resultado.append(json.loads(valor))
        else:
            doc = await db.chamados.find_one({"_id": ObjectId(cid)})
            if doc:
                resumo = _resumo(doc)
                await r.set(K_RESUMO.format(cid), resumo, ex=TTL_RESUMO_ENCERRADO)
                resultado.append(json.loads(resumo))
    return resultado


async def obter_painel(r: Redis, db, limite: int = 10) -> dict:
    pipe = r.pipeline(transaction=False)
    pipe.hgetall(K_SITUACAO)
    pipe.hgetall(K_ATD_ATIVOS)
    pipe.hgetall(K_ATD_NOMES)
    pipe.zrevrange(K_URGENTES, 0, limite - 1)
    pipe.zrevrange(K_RECENTES, 0, limite - 1)
    pipe.zcard(K_URGENTES)
    situacoes, atd_ativos, atd_nomes, urgentes, recentes, total_ativos = await pipe.execute()

    por_atendente = sorted(
        (
            {"atendente_id": aid, "nome": atd_nomes.get(aid, "?"), "chamados_ativos": int(q)}
            for aid, q in atd_ativos.items()
            if int(q) > 0
        ),
        key=lambda x: x["chamados_ativos"],
        reverse=True,
    )

    return {
        "fonte": "redis",
        "total_ativos": total_ativos,
        "chamados_abertos": int(situacoes.get("aberto", 0)),
        "contagem_por_situacao": {k: int(v) for k, v in situacoes.items()},
        "chamados_por_atendente": por_atendente,
        "mais_urgentes": await _resumos(r, db, urgentes),
        "atualizados_recentemente": await _resumos(r, db, recentes),
    }


async def reconstruir(r: Redis, db) -> dict:
    chaves = [k async for k in r.scan_iter("painel:*")]
    if chaves:
        await r.delete(*chaves)

    pipe = r.pipeline(transaction=True)

    async for g in await db.chamados.aggregate(
        [{"$group": {"_id": "$situacao", "qtd": {"$sum": 1}}}]
    ):
        pipe.hset(K_SITUACAO, g["_id"], g["qtd"])

    async for g in await db.chamados.aggregate(
        [
            {"$match": {"ativo": True, "responsavel": {"$ne": None}}},
            {"$group": {"_id": "$responsavel.id", "nome": {"$first": "$responsavel.nome"}, "qtd": {"$sum": 1}}},
        ]
    ):
        pipe.hset(K_ATD_ATIVOS, g["_id"], g["qtd"])
        pipe.hset(K_ATD_NOMES, g["_id"], g["nome"])

    campos = {"ultimas_interacoes": 0, "descricao": 0}

    qtd_ativos = 0
    async for c in db.chamados.find({"ativo": True}, campos):
        pipe.zadd(K_URGENTES, {str(c["_id"]): score_urgencia(c)})
        pipe.set(K_RESUMO.format(c["_id"]), _resumo(c))
        qtd_ativos += 1

    async for c in db.chamados.find({}, campos).sort("atualizado_em", -1).limit(config.MAX_RECENTES):
        pipe.zadd(K_RECENTES, {str(c["_id"]): c["atualizado_em"].timestamp()})
        if not c["ativo"]:
            pipe.set(K_RESUMO.format(c["_id"]), _resumo(c), ex=TTL_RESUMO_ENCERRADO)

    pipe.set(K_CONSTRUIDO, "1")
    await pipe.execute()
    return {"reconstruido": True, "chamados_ativos": qtd_ativos}


async def garantir_construido(r: Redis, db) -> None:
    if not await r.exists(K_CONSTRUIDO):
        await reconstruir(r, db)
