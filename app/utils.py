from datetime import datetime, timezone

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import HTTPException


def agora() -> datetime:
    return datetime.now(timezone.utc)


def oid(valor: str, campo: str = "id") -> ObjectId:
    try:
        return ObjectId(valor)
    except (InvalidId, TypeError):
        raise HTTPException(status_code=400, detail=f"{campo} inválido: {valor}")


def saida(doc: dict | None) -> dict | None:
    if doc is None:
        return None
    doc = dict(doc)
    if "_id" in doc:
        doc["id"] = str(doc.pop("_id"))
    if isinstance(doc.get("chamado_id"), ObjectId):
        doc["chamado_id"] = str(doc["chamado_id"])
    if "ultimas_interacoes" in doc:
        doc["ultimas_interacoes"] = [saida(i) for i in doc["ultimas_interacoes"]]
    return doc
