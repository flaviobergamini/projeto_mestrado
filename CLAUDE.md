# CLAUDE.md

API do SmartPEI: plataforma de apoio à educação inclusiva de alunos com TEA (diários, estudo de caso, habilidades BNCC, Kanban do PEI, perfil funcional e geração de PEI/chat com Gemini). Projeto de mestrado, com dados reais e sensíveis de crianças.

**Conceito central: o SmartPEI é um PEI vivo.** O plano do aluno é o próprio sistema (diários, estudo de caso, perfil funcional, BNCC, relações, Kanban), sempre em atualização. O documento gerado é só um retrato em uma data. Uma função nova deve alimentar esse ciclo.

Stack: Python 3.11, FastAPI, SQLAlchemy 2 async, PostgreSQL + pgvector (Supabase), Gemini. A interface web fica em outro repositório, `projeto_frontend_mestrado`. Uma mudança que afeta os dois vira uma branch e um pull request em cada.

> **Este repositório é público.** Não escreva aqui (código, commits, pull requests ou este arquivo) senhas, chaves, dados de pessoas ou detalhes do ambiente de produção. As informações do ambiente ficam no `CLAUDE.md` do frontend, que é privado.

## Memória do projeto

Os arquivos `.md` do GitHub são a memória do SmartPEI. Eles valem para qualquer pessoa e **qualquer IA** que trabalhe no projeto. Conversa com IA não é memória: o que não for escrito aqui se perde.

| Pergunta | Onde está |
|---|---|
| Como trabalhar e como o código é organizado? | Este arquivo e o `CLAUDE.md` do frontend |
| O que está sendo feito, o que falta e o que já foi decidido? | frontend: `docs/ANDAMENTO.md` |
| Como cada tela funciona e quem vê? | frontend: `docs/GUIA_DAS_TELAS.md` |
| Por que é assim, na pedagogia e na lei? | frontend: `docs/BASE_PEDAGOGICA.md` |

**Antes de começar:** atualize a `develop`, leia este arquivo e o `ANDAMENTO.md`, e veja os pull requests abertos, para não repetir nem desfazer o trabalho de alguém. Leia os outros guias quando a tarefa tocar no assunto.

**Antes de abrir o pull request**, atualize no mesmo pull request:
1. **Como funciona:** o guia da parte que mudou, inclusive se for uma função nova, ainda não descrita.
2. **Andamento:** tire do `ANDAMENTO.md` o que ficou pronto e acrescente o que ficou faltando e as decisões tomadas, com data e motivo.
3. **Descrição do pull request:** escreva "Memória atualizada: ..." ou "Memória: não se aplica, porque ...".

Os arquivos marcados com "frontend" ficam em `projeto_frontend_mestrado`, que é privado, e mudam por um pull request lá. Se não tiver esse repositório, peça à pessoa; não siga supondo o que está neles.

**Ao escrever:** registre só o que foi confirmado no código ou decidido por uma pessoa, e diga quando algo não foi verificado. Corrija ou apague o que ficou velho, em vez de só acrescentar. Nunca coloque senhas, chaves ou dados de alunos, famílias e profissionais.

## Como trabalhamos

- **Nunca fazer push direto na `main` nem na `develop`.** Push na `main` publica em produção no Azure. A `develop` segue a mesma regra porque pode estar ligada a outra publicação.
- **Uma branch por tarefa**, criada a partir da `develop` atualizada: `feature/...`, `fix/...` ou `docs/...`.
- **Toda mudança entra por pull request**, no caminho branch → `develop` → `main`.
- **Antes de cada merge:** revisão do Claude e aprovação explícita do responsável. A aprovação vale só para aquele merge; ir da `develop` para a `main` pede outra.
- **Só fazer commit e push quando a pessoa pedir**, e push apenas da branch da tarefa.
- **Nunca enviar arquivos `.env`**, senhas ou chaves. Antes do commit, confira `git status` e `git diff --staged`.
- Mensagens de commit em inglês, com `feat:`, `fix:` ou `docs:`. O pull request explica o que mudou, por que e como testar.
- **Memória em dia:** todo pull request segue a seção "Memória do projeto", acima.

## Dados e banco

- **Não abrir, exibir nem copiar arquivos `.env*`.** Para saber quais variáveis existem, veja `core/config.py` e `render.yaml`.
- **Trate o banco configurado no `.env` como produção.** Pode subir a API, chamar endpoints e consultar dados. Ao testar uma escrita, crie registros próprios identificados como teste e remova-os depois; não altere nem apague registros de outras pessoas.
- Só com pedido explícito:
  - apagar ou alterar dados em massa, ou mudar o esquema por SQL
  - `alembic upgrade`, `downgrade` ou `stamp`
  - `seed_admin.py` e `set_password.py`
  - `scripts/restore_*.py` e `scripts/recompress_images.py`
- O `AuditMiddleware` grava uma linha em `audit_logs` por requisição, até em GET. Criar, editar ou apagar aluno também pode disparar webhooks para clientes externos.
- Não enviar dados pessoais à IA sem anonimização (ver "IA e anonimização").

## Comandos (Windows, PowerShell)

```powershell
python -m venv venv                        # só na primeira vez
.\venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt        # requirements.txt + pytest
uvicorn main:app --reload                  # http://127.0.0.1:8000, docs em /docs
```

`gunicorn` (em `startup.txt` e `render.yaml`) não funciona no Windows; é só para produção.

Testes: não usam o banco real, pois `tests/conftest.py` define um `DATABASE_URL` falso (`localhost:5432`) antes de carregar o `.env`. As variáveis `SUPABASE_*` não são cobertas e viriam do `.env`; em teste novo, substitua o storage por um fake.

```powershell
python -m pytest
python -m pytest tests/unit/test_kanban_worked_days.py                      # um arquivo
python -m pytest tests/unit/test_result.py -k "not_found"                   # por nome
```

Todos os testes devem passar antes de abrir o pull request.

Servidor MCP (também usa o banco do `.env`): `python -m mcp_server.server` (stdio). Para SSE na porta 8001, defina antes `$env:MCP_TRANSPORT = "sse"`.

## Arquitetura

As dependências apontam para dentro: `api` → `core` ← `infrastructure`.

- `api/`: routers FastAPI (um `*_routes.py` por recurso), autenticação, escopo e middlewares. Os schemas Pydantic de request ficam no próprio router; `domain/schema.py` tem só os de autenticação/usuário.
- `core/use_case/`: regras de negócio. `core/interfaces/`: contratos (`I...`, ABC). `core/services/`: lógica pura. `core/constants/`, `core/permissions/`.
- `core/kernel/`: `container.py` (dependency-injector) e `result.py` (`Result`).
- `infrastructure/`: `models/` (SQLAlchemy), `repositories/`, `services/` (Gemini, RAG, PDF, storage, Cognito, webhooks), `utils/` (criptografia, imagens).
- `mcp_server/`: expõe os mesmos repositórios como ferramentas MCP, sem passar pela API HTTP.
- `alembic/versions/`: migrations.

**A migração para Clean Architecture é parcial.** Há dois estilos:
1. **Novo (use em código novo):** router → use case → interface → repositório. Exemplos: `bncc`, `functional_profile`, `kanban`, `links`, `skill_plan`, `skill_relations`.
2. **Legado:** o router usa o repositório direto (`student_routes.py`, `diary_routes.py` etc.). Ao mexer nele, siga o estilo do arquivo; não refatore sem pedido.

`tests/test_architecture.py` impede que `core/use_case`, `interfaces`, `services` e `constants` importem `infrastructure`, `api`, `sqlalchemy`, `fastapi` ou `google` (exceções: os use cases de autenticação na raiz de `core/use_case/` e `jwt_service.py`).

### Para criar um recurso novo

1. Model em `infrastructure/models/`, registrado no `__init__.py`, e migration.
2. Interface em `core/interfaces/`, repositório em `infrastructure/repositories/`.
3. Use case em `core/use_case/<recurso>/`, retornando `Result`.
4. Providers em `core/kernel/container.py`.
5. Router em `api/`, adicionado em `main.py` **duas vezes**: em `container.wire(modules=[...])` e em `app.include_router(...)`. Sem o `wire`, a injeção não funciona.
6. Prefixo da rota em `PATH_KEYS` (`core/permissions/access_levels.py`), com a mesma chave usada no menu do frontend. Sem isso, o nível "somente ver" não é aplicado à rota.

### Autenticação e permissões

- O login é local: senha com bcrypt no banco e JWT próprio HS256 (access 60 min, refresh 7 dias). Confirmação de e-mail e recuperação de senha (Cognito) estão desativadas: respondem 400 pedindo para falar com o administrador.
- Perfis: `admin`, `secretaria`, `coordenacao`, `professor`, `viewer` (só leitura), `parent`, `therapist`. `pesquisador` é um nome antigo que restou em alguns pontos.
- Três camadas, todas necessárias:
  1. **Papel:** `get_current_user`, `get_current_user_read_write`, `require_roles(...)`, `require_write(...)` em `api/dependencies.py`.
  2. **Nível por tela** (sem acesso/ver/editar), configurado pelo admin e aplicado nessas mesmas dependências.
  3. **Escopo por aluno:** `api/student_access.py`. Rotas com `student_id` usam `guard_student_scope`; rotas com id de registro usam `guard_record`; listagens filtram com `student_scope_condition`.
- Aluno fora do escopo responde 404, não 403.

### IA e anonimização

- Nos use cases, chame a IA pela interface `IAiGateway`. Ela monta o contexto anonimizado e registra o consumo em `ai_usage_logs`. Se usar o `GeminiService` direto (rotas legadas), faça as duas coisas à mão.
- O contexto vem de `AnonymizationService.build_context`, sempre de um único aluno. A correspondência marcador → nome só existe em memória. Ver `docs/RELATORIO_ANONIMIZACAO.md`.
- Prompts são editáveis pelo admin: registre-os em `core/constants/prompt_defaults.py` (`PROMPT_REGISTRY`) e leia pelo repositório de prompts. Nos que têm `json_output=True`, preserve o formato JSON.
- `IAiGateway.generate_json` usa o modo JSON da API; operações com esquema de resposta ficam em `infrastructure/services/ai_output_schemas.py`. Ver `docs/SAIDA_JSON_IA.md`.
- Embeddings têm 768 dimensões (`Vector(768)`). O RAG fica em `infrastructure/services/rag_service.py`.
- O que as proteções sobre a resposta da IA fazem é contado em `ai_safeguard_events` (`ISafeguardLog`), sem texto nem identificação. Ver `docs/PROTECOES_IA.md`.

### Tarefas agendadas

- `main.py` inicia o agendador (`infrastructure/services/scheduler.py`), que a cada minuto chama `RunAutoSummariesUseCase` (Resumo Diário automático). Ele só liga no Azure ou com `ENABLE_SCHEDULER=true`. **Não ligue no computador de desenvolvimento**, que usa o mesmo banco.
- A configuração do administrador (liga/desliga, fonte, dia e horário de Brasília) fica em `app_settings`. Há vários processos no servidor: `claim_run` reserva a execução no banco para que só um a faça.
- O resumo automático é salvo com `author_user_id` nulo e sem revisão. Aluno cujos registros da semana já estão em um resumo salvo é pulado.

### Notas das habilidades (estrelas, 0 a 5)

Regras em `bncc_repository.py` e `pei_kanban_repository.py`. Confira todas antes de mudar uma:
- Nota do professor vale na hora (`score_source = "teacher"`). A da IA entra como não confirmada e só vale depois de confirmada, com justificativa. Use só notas confirmadas em cálculos e relações (ver `docs/NOTA_PENDENTE_RELACOES.md`).
- `sync_skill_score`: quando um card entra ou sai de `done`, a nota é recalculada pela proporção de ações concluídas, a partir da última nota do professor. Cards `archived` não contam.
- `_propagate_score`: mudar a nota de uma habilidade finalística copia a nota para as ligadas a ela.
- Com 5 estrelas, só `admin` e `coordenacao` alteram (`LOCK_OVERRIDE_ROLES`).
- Toda mudança de nota grava um `StudentSkillEvent`.

Diário escolar e familiar usam as mesmas colunas de `diary_entries` com perguntas diferentes: filtre por `source` antes de agregar.

## Migrations

- `alembic heads` e `alembic history` só leem arquivos. `alembic current` conecta ao banco.
- **Não use `alembic revision --autogenerate`:** 13 tabelas têm model fora do `models/__init__.py`, e o Alembic pode gerar a remoção delas. Escreva à mão, como as existentes: arquivo `NNNN_descricao.py`, `revision` escrita à mão, com `upgrade` e `downgrade`.
- **Antes de criar ou aplicar uma migration**, confirme com a equipe que a última do código é a mesma do banco e que ninguém está usando o próximo número.

## Convenções

- Código em inglês. Docstrings, comentários e mensagens ao usuário em português; os comentários explicam o porquê.
- Injeção na rota: `@router.x` acima de `@inject`, com `Depends(Provide[Container.algo])`.
- Use cases: classe com `async def execute(...)`, retornando `Result.ok`, `Result.err`, `Result.bad_request`, `Result.not_found` ou `Result.unauthorized`. O router converte para HTTP com `_unwrap`.
- **Cuidados com `Result`:** `is_err` é `False` para `not_found` e `unauthorized`, então teste `is_ok` ou o caso específico. Não existe `Result.error(...)`: o certo é `Result.err(...)`.
- Repositórios recebem `Database`, abrem `async with self.database.session()` e devolvem `dict` (via `_to_dict`), não models.
- Ids são UUID em string. Muitas tabelas têm soft delete: filtre `deleted == False` e marque `deleted = True`. Confira o repositório da entidade, pois algumas apagam de verdade.
- Campos com dados pessoais usam `EncryptedText`/`EncryptedJSON`: não dá para filtrar ou ordenar por eles em SQL. Ao mudar campos de uma entidade com `anonymized_data`, atualize essa coluna também.
- Datas são gravadas em UTC sem fuso; o `UtcTimestampsMiddleware` acrescenta o `Z` na resposta.
- Chamadas síncronas (Gemini, storage) vão em `asyncio.to_thread`.
- Testes: fakes em memória, com `container.<provider>.override(...)` ou `app.dependency_overrides`. Nunca banco ou IA reais.

## CI

- `tests.yml` (pytest, Python 3.12) roda em todo push e pull request; `build.yml` faz flake8 e testa o import (Python 3.13). Os dois usam um banco falso e não publicam nada.
- `main_mestrado.yml` publica no Azure a cada push na `main`, mesmo com os testes falhando.
- Local e `runtime.txt` usam Python 3.11, e o deploy usa 3.13: evite recursos exclusivos de versões novas.

## Pendências conhecidas (não corrigir sem pedido)

Quatro imports de `infrastructure` em routers já migrados (`links_routes.py`, `pei_kanban_routes.py` e `skill_plan_routes.py`) são aceitos pelo teste de arquitetura, na lista `KNOWN_ROUTER_VIOLATIONS` de `tests/test_architecture.py`. Não acrescente itens a ela; ao corrigir um router, remova o dele.

Código sem uso: `core/permissions/scope.py` (nem importa; o escopo real está em `api/student_access.py`) e `infrastructure/services/llm_service.py`.

## Documentação existente

- Confiáveis: `docs/PROTECOES_IA.md`, `docs/MCP_SERVER.md`, `docs/RELATORIO_ANONIMIZACAO.md`, `scripts/README.md` (backup e restauração).
- Desatualizados, confira no código: `ARQUITETURA_TECNICA.md` e `AUTH_README.md`.

Para manter tudo isto atualizado, siga "Memória do projeto", no início.
