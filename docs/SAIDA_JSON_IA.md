# Respostas da IA em JSON

## Problema

Parte das respostas vinha em JSON inválido e era descartada inteira, principalmente em "IA: gerar relações". Na medição de 27/12/2026, 10 de 38 respostas de relações foram rejeitadas, e 2 de 30 pedidos falharam mesmo com a segunda tentativa. A causa observada: o modelo escrevia uma chave `}` a mais antes do `]`. O formato era pedido apenas pelo texto do prompt.

## O que foi feito

1. `generate_json` passou a usar o modo JSON da API (`response_mime_type="application/json"`).
2. As relações passaram a enviar também um esquema de resposta (`response_schema`), com a ordem dos campos igual à do prompt.

| Arquivo | Mudança |
|---|---|
| `infrastructure/services/gemini_service.py` | parâmetros `json_mode` e `response_schema` |
| `infrastructure/services/ai_gateway.py` | `generate_json` liga o modo JSON e escolhe o esquema pela operação |
| `infrastructure/services/ai_output_schemas.py` | esquemas por operação |
| `tests/unit/test_gemini_json_mode.py` | confere a configuração enviada à API |

## Por que assim

Medição com o mesmo pedido de relações, 20 chamadas por configuração:

| Configuração | Inválidas |
|---|---|
| modo JSON | 13 |
| modo JSON sem raciocínio | 1 |
| texto livre sem raciocínio | 3 |
| modo JSON com esquema | 0 |

O esquema **não** foi usado nas notas: com ele, a proporção de habilidades avaliadas caiu (192 e 206, em vez de cerca de 250, em 360 avaliações). Nas notas e adaptações o modo JSON bastou.

Na execução final, as 91 respostas das três funções (notas, relações e adaptações) foram válidas.

## Limites

- Perfil funcional e rascunho do plano de habilidades passam a usar o modo JSON, e foram conferidos com o modelo real em 02/01/2027, com um aluno fictício: uma geração de cada, com JSON aceito na primeira tentativa. É uma amostra pequena; acompanhe a proporção de `json_rejected` em `ai_safeguard_events`.
- Os prompts são editáveis pelo administrador. Nas relações, o esquema fixa os campos `code`, `arrow` e `reason`; mudar o formato só no prompt não terá efeito.
- A medição usou poucos alunos e um só modelo; vale repetir ao trocar de modelo.
- Na medição final, os conjuntos de relações variaram mais entre execuções. Não se sabe se é efeito do esquema.
