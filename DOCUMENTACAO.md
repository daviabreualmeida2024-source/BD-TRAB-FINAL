# HelpDesk+ — Documentação técnica

Modelagem no MongoDB, índices, uso do Redis e justificativa das decisões. Para executar o projeto, veja o [README](README.md).

---

## 1. Estrutura do projeto

```
helpdesk/
├── docker-compose.yml
├── Dockerfile
├── requirements.txt
├── app/
│   ├── main.py            # cria a app, conecta Mongo/Redis, registra rotas
│   ├── config.py          # variáveis e constantes (N de interações embutidas etc.)
│   ├── database.py        # conexões + criação dos índices
│   ├── models.py          # schemas Pydantic (entrada/saída)
│   ├── painel.py          # toda a lógica do Redis
│   ├── utils.py
│   └── routers/
│       ├── chamados.py
│       ├── usuarios.py
│       └── painel.py
└── scripts/seed.py        # dados de exemplo
```

---

## 2. Modelagem no MongoDB

### 2.1 Collections

**`usuarios`**: solicitantes e atendentes (campo `papel`).

**`chamados`**: um documento por chamado.

```json
{
  "_id": ObjectId,
  "titulo": "Sem acesso à VPN",
  "descricao": "...",
  "solicitante": { "id": "665f...", "nome": "Ana Souza" },
  "categoria": "rede",
  "prioridade": "alta",
  "prioridade_nivel": 3,
  "situacao": "em_atendimento",
  "ativo": true,
  "responsavel": { "id": "665f...", "nome": "Marina Suporte" },
  "criado_em": ISODate, "atualizado_em": ISODate, "encerrado_em": null,
  "total_interacoes": 1234,
  "ultimas_interacoes": [ /* no máximo 5 */ ]
}
```

**`interacoes`**: um documento por mensagem ou alteração.

```json
{
  "_id": ObjectId,
  "chamado_id": ObjectId,
  "tipo": "mensagem | mudanca_situacao | mudanca_responsavel | abertura",
  "autor": { "id": "...", "nome": "..." },
  "mensagem": "texto (opcional)",
  "de": "aberto", "para": "em_atendimento",
  "criado_em": ISODate
}
```

### 2.2 Decisões de modelagem e justificativas

| Decisão | Padrão | Por quê |
|---|---|---|
| Histórico em **collection separada** (`interacoes`), não num array dentro do chamado | Evitar *unbounded array* | O enunciado diz que um chamado pode ficar meses ativo e ter um histórico **muito grande**. Um array que cresce sem limite pode estourar o limite de **16 MB por documento**, deixa cada leitura do chamado mais pesada e faz o documento ser reescrito a cada mensagem. |
| Chamado guarda as **5 últimas interações** embutidas (`$push` + `$slice: -5`) | **Subset Pattern** | Na tela do chamado o usuário quase sempre quer ver só o que aconteceu por último. Com o subset, `GET /chamados/{id}` resolve tudo em **1 leitura**. O histórico completo é buscado sob demanda, paginado. |
| `total_interacoes` no chamado | **Computed Pattern** | Evita `countDocuments` na collection de interações a cada consulta. |
| `solicitante` e `responsavel` como `{id, nome}` | **Extended Reference** | As listagens e o painel mostram o nome das pessoas. Guardar o nome junto evita `$lookup` em toda listagem. Nomes mudam raramente, então a duplicação é aceitável. |
| `prioridade_nivel` numérico além do texto | — | Strings não ordenam por importância ("alta" < "baixa" < "critica" em ordem alfabética). O número permite `sort` correto e usa índice. |
| Campo booleano `ativo` | Necessário para o **índice parcial** | Permite um índice só com chamados não encerrados (ver abaixo). |
| Histórico paginado por **cursor** (`?antes_de=<id>`) e não por `skip` | Keyset pagination | `skip(4000)` obriga o Mongo a percorrer 4.000 entradas; com `_id < cursor` o índice vai direto ao ponto, então a página 1 e a página 100 custam o mesmo. |
| Controle de concorrência **otimista** | — | Toda alteração filtra por `{_id, atualizado_em}` lido. Se outro atendente mexeu no chamado entre a leitura e a escrita, a API responde **409** em vez de sobrescrever. |
| Mudanças de situação/responsável também viram **interações** | Auditoria | O histórico registra quem mudou, quando, e de → para. |

### 2.3 Índices

Cada índice atende uma consulta do enunciado:

| Índice | Consulta atendida |
|---|---|
| `chamados { solicitante.id: 1, atualizado_em: -1 }` | Listar chamados de um usuário |
| `chamados { situacao: 1, prioridade_nivel: -1, atualizado_em: -1 }` | Listar por situação e prioridade / chamados abertos |
| `chamados { responsavel.id: 1, situacao: 1, atualizado_em: -1 }` | Chamados atribuídos a um atendente |
| `chamados { atualizado_em: -1 }` | Atualizados recentemente |
| `chamados { prioridade_nivel: -1, criado_em: 1 }` **parcial** `{ativo: true}` | Mais urgentes. Só indexa chamados ativos, então continua pequeno mesmo com milhões de chamados fechados |
| `interacoes { chamado_id: 1, _id: -1 }` | Histórico paginado de um chamado |
| `usuarios { email: 1 }` único | Evita usuários duplicados |

A ordem dos campos segue a regra **ESR** (Equality → Sort → Range): primeiro o campo filtrado por igualdade, depois os de ordenação.

Para comprovar o uso do índice (em `docker compose exec mongo mongosh helpdesk`):

```js
db.chamados.find({ativo: true}).sort({prioridade_nivel: -1, criado_em: 1}).limit(10).explain("executionStats")
// procure "IXSCAN" e "indexName": "idx_urgentes_ativos"
```

---

## 3. Uso do Redis

### 3.1 Finalidade: painel operacional pré-calculado

O enunciado diz que o painel é **consultado constantemente** e deve mostrar rapidamente: chamados abertos, mais prioritários, por atendente e atualizados recentemente. Se cada atualização de tela de cada atendente rodasse agregações (`$group`, `sort`) no MongoDB, haveria uma carga de leitura alta e repetitiva sobre o banco principal, para dados que mudam **bem menos** do que são lidos.

Por isso o Redis guarda uma **visão materializada** do painel, atualizada **a cada escrita** (criação, interação, mudança de situação/responsável). Ler o painel vira uma única ida ao Redis (pipeline), sem tocar no MongoDB.

| Chave | Tipo | Conteúdo | Uso no painel |
|---|---|---|---|
| `painel:situacao` | HASH | situação → quantidade | chamados abertos / por situação |
| `painel:atendente:ativos` | HASH | atendente → qtd de chamados ativos | chamados por atendente |
| `painel:atendente:nomes` | HASH | atendente → nome | exibição |
| `painel:urgentes` | **ZSET** | chamado, score = urgência | mais prioritários |
| `painel:recentes` | **ZSET** (limitado a 200) | chamado, score = timestamp | atualizados recentemente |
| `painel:resumo:{id}` | STRING (JSON) | título, prioridade, situação, responsável… | exibição dos itens |

**Score de urgência:** `prioridade_nivel × 10¹⁰ − timestamp_de_criação`. A prioridade domina; em caso de empate, o chamado **mais antigo** fica na frente (está esperando há mais tempo). Um `ZREVRANGE 0 9` devolve o top 10 em O(log N).

### 3.2 Por que essas estruturas

- **HASH + `HINCRBY`**: contadores atômicos; na mudança de situação faz `-1` na antiga e `+1` na nova.
- **Sorted Set**: mantém os itens ordenados automaticamente; inserir, atualizar ou remover custa O(log N), e o top N sai pronto.
- **`ZREMRANGEBYRANK`** mantém a lista de recentes com tamanho fixo.
- **TTL** de 7 dias nos resumos de chamados encerrados, para o Redis não acumular dados antigos.
- Todas as alterações de um evento vão num **pipeline `MULTI/EXEC`**, então o painel nunca fica "meio atualizado".

### 3.3 Consistência

- O **MongoDB é a fonte da verdade**; o Redis é derivado e descartável.
- Se o Redis reiniciar vazio, a API reconstrói o painel ao subir (se a chave `painel:construido` não existe, chama `reconstruir`).
- `POST /painel/reconstruir` recalcula tudo a partir do Mongo a qualquer momento.
- **Limitação conhecida:** a escrita no Mongo e no Redis não é uma transação distribuída. Se a API cair entre uma e outra, o painel pode ficar defasado até a próxima reconstrução. Para um painel operacional isso é aceitável; em produção poderiam ser usados *Change Streams* do Mongo ou uma reconstrução periódica.

---

## 4. Endpoints

| Requisito | Método e rota |
|---|---|
| Criar usuário/atendente | `POST /usuarios` |
| Criar chamado | `POST /chamados` |
| Adicionar interação | `POST /chamados/{id}/interacoes` |
| Alterar situação | `PATCH /chamados/{id}/situacao` |
| Alterar responsável | `PATCH /chamados/{id}/responsavel` |
| Consultar um chamado | `GET /chamados/{id}` (com as 5 últimas interações) |
| Histórico completo (paginado) | `GET /chamados/{id}/interacoes?limite=50&antes_de=<id>` |
| Chamados de um usuário | `GET /usuarios/{id}/chamados` |
| Por situação e prioridade | `GET /chamados?situacao=aberto&prioridade=alta` |
| Mais urgentes | `GET /chamados/urgentes?limite=10` |
| Atribuídos a um atendente | `GET /atendentes/{id}/chamados` |
| Atualizados recentemente | `GET /chamados/recentes` |
| Painel operacional (Redis) | `GET /painel` |
| Reconstruir painel | `POST /painel/reconstruir` |

Situações: `aberto`, `em_atendimento`, `aguardando_solicitante`, `resolvido`, `fechado` (as duas últimas tornam `ativo = false`).
Prioridades: `baixa`, `media`, `alta`, `critica`.

### Códigos de erro

- `400`: id em formato inválido
- `404`: chamado/usuário inexistente
- `409`: conflito (situação igual à atual, chamado fechado, alteração concorrente)
- `422`: dados inválidos (por exemplo, responsável que não é atendente)

---

## 5. Dados para validação

### 5.1 Seed

```bash
docker compose exec api python -m scripts.seed
```

Cria 12 usuários, 301 chamados e **um chamado com 5.000 interações** (o id é impresso no terminal), para demonstrar o histórico grande e a paginação por cursor.

### 5.2 Exemplo de fluxo (curl)

```bash
# 1. usuários
curl -X POST localhost:8000/usuarios -H 'Content-Type: application/json' \
  -d '{"nome":"Ana Souza","email":"ana@empresa.com","papel":"solicitante"}'
curl -X POST localhost:8000/usuarios -H 'Content-Type: application/json' \
  -d '{"nome":"Marina Suporte","email":"marina@ti.com","papel":"atendente"}'

# 2. chamado (troque ID_ANA)
curl -X POST localhost:8000/chamados -H 'Content-Type: application/json' \
  -d '{"titulo":"Sem VPN","descricao":"Não conecta desde ontem","solicitante_id":"ID_ANA","categoria":"rede","prioridade":"alta"}'

# 3. atribuir, mudar situação, conversar
curl -X PATCH localhost:8000/chamados/ID_CHAMADO/responsavel -H 'Content-Type: application/json' \
  -d '{"responsavel_id":"ID_MARINA","autor_id":"ID_MARINA"}'
curl -X PATCH localhost:8000/chamados/ID_CHAMADO/situacao -H 'Content-Type: application/json' \
  -d '{"situacao":"em_atendimento","autor_id":"ID_MARINA"}'
curl -X POST localhost:8000/chamados/ID_CHAMADO/interacoes -H 'Content-Type: application/json' \
  -d '{"autor_id":"ID_MARINA","mensagem":"Pode reiniciar o cliente VPN?"}'

# 4. painel
curl localhost:8000/painel
```

O mesmo fluxo pode ser feito pelo Swagger em http://localhost:8000/docs.
