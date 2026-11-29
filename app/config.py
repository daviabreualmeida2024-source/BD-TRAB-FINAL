import os

MONGO_URL = os.getenv("MONGO_URL", "mongodb://localhost:27017")
MONGO_DB = os.getenv("MONGO_DB", "helpdesk")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

ULTIMAS_INTERACOES = 5

MAX_RECENTES = 200

SITUACOES_ENCERRADAS = {"resolvido", "fechado"}

PESO_PRIORIDADE = {"baixa": 1, "media": 2, "alta": 3, "critica": 4}
