from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field


class Papel(str, Enum):
    solicitante = "solicitante"
    atendente = "atendente"


class Prioridade(str, Enum):
    baixa = "baixa"
    media = "media"
    alta = "alta"
    critica = "critica"


class Situacao(str, Enum):
    aberto = "aberto"
    em_atendimento = "em_atendimento"
    aguardando_solicitante = "aguardando_solicitante"
    resolvido = "resolvido"
    fechado = "fechado"


class TipoInteracao(str, Enum):
    mensagem = "mensagem"
    mudanca_situacao = "mudanca_situacao"
    mudanca_responsavel = "mudanca_responsavel"
    abertura = "abertura"


class UsuarioCriar(BaseModel):
    nome: str = Field(min_length=2, max_length=120)
    email: str = Field(min_length=5, max_length=200)
    papel: Papel
    setor: str | None = None


class ChamadoCriar(BaseModel):
    titulo: str = Field(min_length=3, max_length=200)
    descricao: str = Field(min_length=3, max_length=10_000)
    solicitante_id: str
    categoria: str = Field(min_length=2, max_length=60)
    prioridade: Prioridade = Prioridade.media


class InteracaoCriar(BaseModel):
    autor_id: str
    mensagem: str = Field(min_length=1, max_length=10_000)


class SituacaoAlterar(BaseModel):
    situacao: Situacao
    autor_id: str
    comentario: str | None = Field(default=None, max_length=2_000)


class ResponsavelAlterar(BaseModel):
    responsavel_id: str
    autor_id: str
    comentario: str | None = Field(default=None, max_length=2_000)


class PessoaRef(BaseModel):
    id: str
    nome: str


class Usuario(BaseModel):
    id: str
    nome: str
    email: str
    papel: Papel
    setor: str | None = None


class Interacao(BaseModel):
    id: str
    chamado_id: str | None = None
    tipo: TipoInteracao
    autor: PessoaRef
    mensagem: str | None = None
    de: str | None = None
    para: str | None = None
    criado_em: datetime


class ChamadoResumo(BaseModel):
    id: str
    titulo: str
    solicitante: PessoaRef
    categoria: str
    prioridade: Prioridade
    situacao: Situacao
    responsavel: PessoaRef | None = None
    total_interacoes: int
    criado_em: datetime
    atualizado_em: datetime


class Chamado(ChamadoResumo):
    descricao: str
    ativo: bool
    encerrado_em: datetime | None = None
    ultimas_interacoes: list[Interacao] = []


class PaginaInteracoes(BaseModel):
    chamado_id: str
    total: int
    interacoes: list[Interacao]
    proximo_cursor: str | None = Field(
        default=None, description="Passe em ?antes_de= para buscar a próxima página"
    )
