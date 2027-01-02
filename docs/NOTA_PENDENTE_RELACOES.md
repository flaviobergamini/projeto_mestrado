# Nota sugerida pela IA e ainda não confirmada, nas relações

## Problema

A regra do sistema é que a nota sugerida pela IA só vale depois de confirmada. A tela de Relações não a seguia em todos os pontos: o mapa e a lista de habilidades podiam mostrar as estrelas de uma sugestão pendente como se fossem nota do aluno.

## O que foi feito

No mapa e nos cartões da lista, uma sugestão pendente agora conta como **0 estrela**. A tela de Habilidades continua mostrando a sugestão, marcada como pendente.

| Arquivo | Mudança |
|---|---|
| `core/use_case/skill_relations/skill_relation_use_cases.py` | a nota enviada à tela passa pela regra de confirmação |
| `infrastructure/repositories/skill_relation_repository.py` | o repositório informa se a nota foi confirmada |
| `tests/unit/test_agency_invariants.py` | testes das regras, fluxo a fluxo |

## Testes das regras

`test_agency_invariants.py` roda as consultas reais num SQLite em memória e cobre:

- uma sugestão não confirmada não é usada como fato (relações, relatórios, contexto da IA, cálculo do Kanban);
- a IA não sobrescreve o que o professor marcou ou confirmou, e confirmar uma nota da IA exige justificativa.

A preservação de adaptações editadas já é testada em `test_skill_relations.py`.

## Limites

- Os testes usam SQLite; a produção usa PostgreSQL.
- Nada muda no banco. A mudança é só na leitura.
- A cópia da nota da finalística para as habilidades de apoio **não** foi alterada: é uma regra separada, que depende de decisão da equipe.
