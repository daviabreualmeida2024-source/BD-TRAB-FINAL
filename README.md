# HelpDesk+ — Central de Atendimento

API REST em FastAPI com MongoDB e Redis, executada com Docker Compose.

A modelagem, os índices, o uso do Redis e as justificativas estão em [DOCUMENTACAO.md](DOCUMENTACAO.md).

## Pré-requisitos

- [Docker Desktop](https://www.docker.com/products/docker-desktop/) instalado e **aberto**
- As portas `8000`, `27017` e `6379` livres

## Como rodar

Dentro da pasta `helpdesk`:

```bash
docker compose up --build -d
```

Opcional: popular o banco com dados de exemplo.

```bash
docker compose exec api python -m scripts.seed
```

Cria 12 usuários, 301 chamados e um chamado com 5.000 interações (o id é impresso no terminal).

## Acessar

- Swagger (testar as rotas): http://localhost:8000/docs
- Painel: http://localhost:8000/painel
- Saúde dos serviços: http://localhost:8000/saude

## Comandos úteis

```bash
docker compose logs -f api                  # ver logs da API
docker compose exec mongo mongosh helpdesk  # shell do MongoDB
docker compose exec redis redis-cli         # shell do Redis
docker compose down                         # parar tudo
```

## Problemas comuns

- **`failed to connect to the docker API`**: o Docker Desktop não está aberto. Abra-o e espere iniciar.
- **`port is already allocated`**: outro programa ou container está usando a porta. Pare-o (`docker ps` para listar, `docker stop <nome>`) e rode `docker compose down` e depois `docker compose up -d`.
