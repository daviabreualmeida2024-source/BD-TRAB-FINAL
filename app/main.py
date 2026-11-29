from contextlib import asynccontextmanager

from fastapi import FastAPI

from app import database, painel
from app.routers import chamados, painel as painel_router, usuarios


@asynccontextmanager
async def lifespan(app: FastAPI):
    await database.conectar()
    await painel.garantir_construido(database.get_redis(), database.get_db())
    yield
    await database.desconectar()


app = FastAPI(
    title="HelpDesk+ — Central de Atendimento",
    description="Trabalho de Banco de Dados 2 — FastAPI + MongoDB + Redis (Case 02)",
    version="1.0.0",
    lifespan=lifespan,
)

app.include_router(usuarios.router)
app.include_router(chamados.router)
app.include_router(painel_router.router)


@app.get("/", tags=["Saúde"])
async def raiz():
    return {"status": "ok", "docs": "/docs"}


@app.get("/saude", tags=["Saúde"])
async def saude():
    await database.get_db().command("ping")
    await database.get_redis().ping()
    return {"mongo": "ok", "redis": "ok"}
