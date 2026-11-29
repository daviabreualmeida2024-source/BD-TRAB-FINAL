from pymongo import ASCENDING, DESCENDING, AsyncMongoClient
from redis.asyncio import Redis

from app import config

mongo_client: AsyncMongoClient | None = None
redis_client: Redis | None = None


def get_db():
    return mongo_client[config.MONGO_DB]


def get_redis() -> Redis:
    return redis_client


async def conectar():
    global mongo_client, redis_client
    mongo_client = AsyncMongoClient(config.MONGO_URL, tz_aware=True)
    redis_client = Redis.from_url(config.REDIS_URL, decode_responses=True)
    await criar_indices()


async def desconectar():
    if mongo_client is not None:
        await mongo_client.close()
    if redis_client is not None:
        await redis_client.aclose()


async def criar_indices():
    db = get_db()

    await db.usuarios.create_index("email", unique=True)

    await db.chamados.create_index(
        [("solicitante.id", ASCENDING), ("atualizado_em", DESCENDING)],
        name="idx_solicitante_atualizado",
    )
    await db.chamados.create_index(
        [("situacao", ASCENDING), ("prioridade_nivel", DESCENDING), ("atualizado_em", DESCENDING)],
        name="idx_situacao_prioridade",
    )
    await db.chamados.create_index(
        [("responsavel.id", ASCENDING), ("situacao", ASCENDING), ("atualizado_em", DESCENDING)],
        name="idx_responsavel_situacao",
    )
    await db.chamados.create_index([("atualizado_em", DESCENDING)], name="idx_atualizado")
    await db.chamados.create_index(
        [("prioridade_nivel", DESCENDING), ("criado_em", ASCENDING)],
        name="idx_urgentes_ativos",
        partialFilterExpression={"ativo": True},
    )

    await db.interacoes.create_index(
        [("chamado_id", ASCENDING), ("_id", DESCENDING)],
        name="idx_chamado_id",
    )
