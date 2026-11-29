import asyncio
import random
from datetime import timedelta

from bson import ObjectId

from app import config, database, painel
from app.utils import agora

random.seed(42)

SOLICITANTES = ["Ana Souza", "Bruno Lima", "Carla Dias", "Diego Rocha", "Eduarda Melo",
                "Felipe Alves", "Gabriela Nunes", "Henrique Costa"]
ATENDENTES = ["Marina Suporte", "Rafael Suporte", "Juliana N2", "Otávio N2"]
CATEGORIAS = ["rede", "hardware", "software", "acesso", "email", "impressora"]
PRIORIDADES = ["baixa", "media", "alta", "critica"]
SITUACOES = ["aberto", "em_atendimento", "aguardando_solicitante", "resolvido", "fechado"]
TITULOS = ["Sem acesso à VPN", "Notebook não liga", "Erro ao abrir o ERP", "Senha expirada",
           "E-mail não sincroniza", "Impressora travando", "Lentidão na rede", "Instalar software"]


def ref(u):
    return {"id": str(u["_id"]), "nome": u["nome"]}


async def main():
    await database.conectar()
    db = database.get_db()

    await db.usuarios.delete_many({})
    await db.chamados.delete_many({})
    await db.interacoes.delete_many({})

    solicitantes = [{"_id": ObjectId(), "nome": n, "email": n.split()[0].lower() + "@empresa.com",
                     "papel": "solicitante", "setor": random.choice(["RH", "Financeiro", "Vendas"])}
                    for n in SOLICITANTES]
    atendentes = [{"_id": ObjectId(), "nome": n, "email": n.replace(" ", ".").lower() + "@ti.empresa.com",
                   "papel": "atendente", "setor": "TI"} for n in ATENDENTES]
    await db.usuarios.insert_many(solicitantes + atendentes)

    chamados, interacoes = [], []
    base = agora() - timedelta(days=180)

    def gerar(qtd_interacoes: int, situacao: str | None = None):
        sol = random.choice(solicitantes)
        prio = random.choice(PRIORIDADES)
        sit = situacao or random.choice(SITUACOES)
        resp = random.choice(atendentes) if sit != "aberto" else None
        criado = base + timedelta(minutes=random.randint(0, 170 * 24 * 60))
        cid = ObjectId()
        momento = criado
        passo = (agora() - criado) / (qtd_interacoes + 1)
        lista = []
        for i in range(qtd_interacoes):
            momento += passo * random.uniform(0.2, 1.0)
            autor = sol if (i % 2 == 0 or resp is None) else resp
            lista.append({"_id": ObjectId(), "chamado_id": cid, "tipo": "mensagem",
                          "autor": ref(autor), "mensagem": f"Mensagem {i + 1}", "criado_em": momento})
        ativo = sit not in config.SITUACOES_ENCERRADAS
        chamados.append({
            "_id": cid, "titulo": random.choice(TITULOS), "descricao": "Descrição de exemplo.",
            "solicitante": ref(sol), "categoria": random.choice(CATEGORIAS),
            "prioridade": prio, "prioridade_nivel": config.PESO_PRIORIDADE[prio],
            "situacao": sit, "ativo": ativo, "responsavel": ref(resp) if resp else None,
            "criado_em": criado, "atualizado_em": momento,
            "encerrado_em": None if ativo else momento,
            "total_interacoes": len(lista),
            "ultimas_interacoes": [{k: v for k, v in i.items() if k != "chamado_id"}
                                   for i in lista[-config.ULTIMAS_INTERACOES:]],
        })
        interacoes.extend(lista)

    for _ in range(300):
        gerar(random.randint(1, 30))
    gerar(5000, situacao="em_atendimento")

    await db.chamados.insert_many(chamados)
    for i in range(0, len(interacoes), 5000):
        await db.interacoes.insert_many(interacoes[i:i + 5000])

    resultado = await painel.reconstruir(database.get_redis(), db)
    print(f"Usuários: {len(solicitantes) + len(atendentes)} | Chamados: {len(chamados)} | "
          f"Interações: {len(interacoes)} | Painel: {resultado}")
    print("Chamado com 5.000 interações:", chamados[-1]["_id"])
    await database.desconectar()


if __name__ == "__main__":
    asyncio.run(main())
