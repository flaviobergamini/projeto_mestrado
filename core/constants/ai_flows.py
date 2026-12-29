"""Mapa de TODAS as chamadas à IA: de onde vêm os dados, como são anonimizados, qual prompt usam e para onde vai a
resposta. Alimenta o fluxograma da página de prompts, para rastrear entradas e saídas.

Mantenha este arquivo em dia ao criar ou mudar uma chamada à IA.
"""

# Etapas comuns a todas as chamadas de texto (o fluxograma geral)
PIPELINE = [
    {"key": "db", "title": "Dados no banco", "detail": "Cadastro, diários, Kanban, estudo de caso, perfil funcional, anexos. "
     "Campos sensíveis cifrados; cópias anonimizadas gravadas na escrita."},
    {"key": "select", "title": "Seleção mínima", "detail": "Só as fontes marcadas e só os campos necessários "
     "(nunca nome, nascimento, responsáveis, CPF, endereço)."},
    {"key": "vault", "title": "Cofre da requisição", "detail": "Aluno, escola, docentes, responsáveis e terapeutas viram "
     "pseudônimos ([ALUNO], [ESCOLA], [DOCENTE_1]...). Ids internos viram [REGISTRO]. Texto livre passa pelas regras "
     "(nomes inteiros e por partes, CPF, RG, telefone, e-mail, CEP, endereço, nascimento, 'Dra. Fulana', 'Mãe: ...'). "
     "Os marcadores são genéricos (iguais para todos os alunos) e a correspondência existe só na memória do servidor, "
     "durante o pedido: nada que permita voltar à pessoa sai ou é guardado."},
    {"key": "generalize", "title": "Generalização", "detail": "Tira os quase-identificadores: idade vira faixa, sem turma, "
     "diagnóstico só 'TEA, nível de suporte X', escola só pelo tipo, cidade vira [MUNICIPIO]/[LOCAL] e datas exatas viram "
     "mês/ano. Juntos, esses dados identificariam a criança mesmo sem o nome."},
    {"key": "barrier", "title": "Barreira final", "detail": "No envio ao Gemini, todo prompt e todo texto vetorizado "
     "passa de novo pelas regras de padrão, mesmo que um ponto de chamada tenha esquecido de anonimizar."},
    {"key": "ai", "title": "Gemini", "detail": "Recebe só pseudônimos e marcadores. Não sabe quem é o aluno."},
    {"key": "check", "title": "Validação e retorno", "detail": "O sistema já sabe de qual aluno era o pedido: confere a "
     "resposta (códigos BNCC, notas, JSON) e troca os pseudônimos pelos nomes reais só para exibir ou salvar."},
]

FLOWS = [
    {"key": "chat", "label": "Chat da IA (Skills)", "screen": "Inteligência Pedagógica > Chat", "scope": "chat",
     "inputs": ["Fontes marcadas no chat", "Trechos do RAG (índice só com texto anonimizado)", "Pergunta e histórico curto"],
     "anonymization": ["Contexto pelo cofre", "Pergunta, histórico e trechos do RAG pelo cofre", "Barreira final"],
     "output": "Resposta em texto", "destination": "Mensagens do chat (com os nomes reais)"},
    {"key": "pei", "label": "PEI estruturado", "screen": "PDI > PEI Estruturado", "scope": "pei",
     "inputs": ["Fontes marcadas", "Trechos do RAG", "Catálogo BNCC (opcional, sem dados de aluno)"],
     "anonymization": ["Contexto e trechos do RAG pelo cofre", "Barreira final"],
     "output": "Texto do PEI", "destination": "PEIs salvos (com os nomes reais)"},
    {"key": "diary_summary", "label": "Resumo diário", "screen": "Diários > Resumo Diário", "scope": "diary_summary",
     "inputs": ["Registros de diário selecionados", "Instrução e pergunta do professor"],
     "anonymization": ["Registros, instrução e pergunta pelo cofre", "Barreira final"],
     "output": "Resumo em texto", "destination": "Resumos diários salvos"},
    {"key": "diary_summary_auto", "label": "Resumo diário automático", "screen": "Diários > Resumo Diário (geração automática)",
     "scope": "diary_summary",
     "inputs": ["Registros de diário dos 7 dias, da fonte escolhida pelo administrador"],
     "anonymization": ["Registros e instrução pelo cofre", "Barreira final"],
     "output": "Resumo em texto", "destination": "Resumos diários salvos, sem revisão prévia"},
    {"key": "observation_normalize", "label": "Normalização da observação do diário", "screen": "Ao salvar um diário",
     "scope": "observation_normalize", "inputs": ["Observação livre do diário"],
     "anonymization": ["Observação pelo cofre", "Barreira final"],
     "output": "JSON (resumo, comportamentos, habilidades, dificuldades)", "destination": "Diário (normalização) e índice do RAG"},
    {"key": "embeddings", "label": "Vetorização (RAG)", "screen": "Ao salvar diário, estudo de caso ou anexo; na busca",
     "scope": None, "inputs": ["Texto do registro ou trecho do anexo", "Pergunta da busca"],
     "anonymization": ["Texto pelo cofre antes de vetorizar", "Anexos anonimizados na entrada (regras)", "Barreira final"],
     "output": "Vetor numérico", "destination": "Índice pgvector (guarda só o texto anonimizado)"},
    {"key": "functional_profile", "label": "Perfil funcional", "screen": "PDI > Perfil Funcional", "scope": "functional_profile",
     "inputs": ["Fontes marcadas (pré-cadastro, estudo de caso, Kanban, resumos, anexos)", "Orientações do avaliador"],
     "anonymization": ["Contexto e orientações pelo cofre", "Barreira final"],
     "output": "JSON do perfil", "destination": "Perfil funcional (códigos BNCC conferidos no catálogo)"},
    {"key": "skill_scores", "label": "Estrelas sugeridas pela IA", "screen": "PDI > Cadastro (IA: preencher estrelas)",
     "scope": "skill_scores", "inputs": ["Pré-cadastro, estudo de caso, perfil funcional, Kanban e resumos de diário",
                                         "Habilidades sem estrela, até o ano do aluno, com 'Trabalhar com a IA'"],
     "anonymization": ["Contexto pelo cofre", "Barreira final"],
     "output": "JSON (código, estrelas, justificativa)", "destination": "Notas em azul, aguardando a confirmação do professor"},
    {"key": "skill_relations", "label": "Gerar relações", "screen": "PDI > Relações (IA: gerar relações)", "scope": "skill_relations",
     "inputs": ["Grafo em JSON (códigos, estrelas confirmadas, justificativas, observações)", "Contexto do aluno"],
     "anonymization": ["Grafo sem ids; observações e contexto pelo cofre", "Barreira final"],
     "output": "JSON (código e motivo)", "destination": "Grafo da finalística (só candidatas válidas)"},
    {"key": "skill_adaptations", "label": "Gerar adaptações", "screen": "PDI > Relações (IA: gerar adaptações)",
     "scope": "skill_adaptations", "inputs": ["Grafo em JSON", "Contexto do aluno"],
     "anonymization": ["Grafo sem ids; contexto pelo cofre", "Barreira final"],
     "output": "JSON (adaptação, justificativa, ações)", "destination": "Adaptação da finalística (editável, exportável ao Kanban)"},
    {"key": "skill_summary", "label": "Resumo da habilidade", "screen": "Relatórios de habilidades", "scope": "skill_summary",
     "inputs": ["Resumos das ações do Kanban da habilidade"], "anonymization": ["Texto pelo cofre", "Barreira final"],
     "output": "Resumo em texto", "destination": "Resumo da habilidade (vai no PDF)"},
    {"key": "kanban_card_summary", "label": "Resumo da ação do Kanban", "screen": "PDI > Acompanhamento",
     "scope": "kanban_card_summary", "inputs": ["Diário da ação, adaptação e justificativa"],
     "anonymization": ["Texto pelo cofre", "Barreira final"], "output": "Resumo em texto", "destination": "Card do Kanban"},
    {"key": "skill_plan_round1", "label": "Adaptações por habilidade (antigo)", "screen": "Sem botão na tela atual",
     "scope": "skill_plan_round1", "inputs": ["Contexto do aluno", "Habilidades de 1 a 4 estrelas"],
     "anonymization": ["Contexto pelo cofre", "Barreira final"], "output": "JSON de adaptações", "destination": "Plano da habilidade"},
    {"key": "diary_audio", "label": "Diário escolar por voz", "screen": "Diários > Diário Escolar (áudio)", "scope": "diary_audio",
     "inputs": ["Áudio gravado pelo professor"], "anonymization": ["ÁUDIO BRUTO: não é possível anonimizar antes do envio",
                                                                   "O texto transcrito passa pelo cofre nos usos seguintes"],
     "output": "Campos do diário preenchidos", "destination": "Formulário (o professor revisa e salva)", "warning": True},
    {"key": "family_audio", "label": "Diário familiar por voz", "screen": "Diários > Diário Familiar (áudio)", "scope": "family_audio",
     "inputs": ["Áudio gravado pelo responsável"], "anonymization": ["ÁUDIO BRUTO: não é possível anonimizar antes do envio",
                                                                     "O texto transcrito passa pelo cofre nos usos seguintes"],
     "output": "Transcrição", "destination": "Formulário do diário familiar", "warning": True},
]
