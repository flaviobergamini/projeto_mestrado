# Registro das proteções sobre a resposta da IA (migration 0058)

## Proposta

O sistema não grava o que a IA devolve sem conferir: descarta códigos de habilidade que não foram enviados, recusa nota fora da regra e preserva o texto que o professor editou. Até aqui não havia como saber **com que frequência** essas proteções agem. O registro conta isso, para acompanhar a qualidade das respostas, perceber falhas (por exemplo, JSON inválido) e apoiar a pesquisa do mestrado.

É uma contagem, não um log de conteúdo: não guarda pedido, resposta, nome, identificador de aluno nem de usuário.

## Tabela `ai_safeguard_events`

Criada pela migration `0058_ai_safeguard_events` (depois da `0057_ai_off_by_default`). A migration só cria a tabela e três índices; não altera dados existentes.

| Coluna | Tipo | Conteúdo |
|---|---|---|
| `id` | inteiro | chave |
| `operation` | texto (64), indexado | função de IA |
| `event` | texto (48), indexado | o que aconteceu |
| `count` | inteiro, padrão 1 | quantas vezes naquela chamada |
| `created_at` | data e hora, indexado | momento do registro |

O arquivo desta migration é o original. Ele substitui a versão que havia sido reconstruída a partir da tabela, com o mesmo `revision`; o resultado no banco é o mesmo, e quem já está na `0058` não precisa rodar nada.

## Arquivos

| Arquivo | Papel |
|---|---|
| `alembic/versions/0058_ai_safeguard_events.py` | cria a tabela |
| `infrastructure/models/ai_safeguard_event.py` | model, registrado em `infrastructure/models/__init__.py` |
| `core/interfaces/i_safeguard_log.py` | contrato `ISafeguardLog.record(operation, event, count=1)` |
| `infrastructure/repositories/safeguard_log_repository.py` | grava a linha |
| `core/kernel/container.py` | provider `safeguard_log_repository`, injetado nos pontos abaixo |
| `infrastructure/services/ai_gateway.py` | conta JSON aceito e rejeitado |
| `core/use_case/bncc/generate_skill_scores_use_case.py` | notas sugeridas |
| `core/use_case/skill_relations/skill_relation_use_cases.py` | relações e adaptações |
| `tests/unit/test_safeguard_log.py` | testes |

## Eventos

| `operation` | `event` | Quando |
|---|---|---|
| qualquer chamada de `generate_json` | `json_accepted` / `json_rejected` | a resposta virou JSON ou não (cada tentativa conta) |
| `skill_scores` | `rating_suggested` | nota gravada como sugestão, à espera de confirmação |
| `skill_scores` | `rating_no_evidence` | a IA disse que não há evidência |
| `skill_scores` | `rating_rejected` | nota recusada pela validação |
| `skill_scores` | `rating_not_returned` | habilidade sem resposta, mesmo após nova pergunta |
| `skill_scores` | `existing_rating_preserved` | já havia nota; a da IA não foi aplicada |
| `skill_scores`, `skill_relations` | `unknown_code_discarded` | código que não estava no pedido |
| `skill_relations` | `relation_created` | relação acrescentada ao grafo |
| `skill_adaptations` | `adaptation_created` / `adaptation_overwritten` | adaptação nova, ou a anterior da IA (não editada) atualizada |
| `skill_adaptations` | `edited_adaptation_preserved` | a anterior tinha sido editada e foi mantida |
| `skill_adaptations` | `response_incomplete` | resposta sem adaptação ou sem ações |

## Como funciona

1. O use case recebe `safeguards` pelo container. O parâmetro é opcional: sem ele, a geração funciona igual, sem contar.
2. Depois de validar a resposta, o gateway e os use cases chamam `record`. Contagem zero é ignorada.
3. Falha ao gravar só gera um aviso no log do servidor; **nunca interrompe a geração**.

## Consulta

Não há tela. A leitura é por SQL:

```sql
SELECT operation, event, SUM(count) AS total
FROM ai_safeguard_events
GROUP BY operation, event
ORDER BY operation, event;
```

## Situação e limites

- A tabela já existe no banco. **Ela só passa a receber linhas depois que este código for publicado.**
- As rotas legadas que chamam o `GeminiService` direto (chat, PEI, resumo diário) não são contadas.
- Não há rotina de limpeza nem prazo de retenção definido.
- Os testes usam fakes; a gravação no PostgreSQL não foi conferida.
