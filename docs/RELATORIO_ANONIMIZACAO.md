# Relatório de anonimização dos dados enviados à IA — SmartPEI

Versão de 05/12/2026. Documento técnico para apoiar o encarregado de dados (DPO) e o relatório de impacto (RIPD/DPIA).
Não substitui a análise jurídica.

## 1. Objetivo e enquadramento

O SmartPEI usa um modelo de linguagem externo (Google Gemini) para gerar PEI, perfil funcional, relações entre
habilidades, adaptações, sugestões de estrelas, resumos e o chat. Os dados tratados são de **crianças** (LGPD art. 14;
GDPR art. 8) e incluem **dados de saúde** (TEA), que são dados sensíveis (LGPD art. 11; GDPR art. 9).

Objetivo: o que sai do sistema para a IA deve ser **dado anonimizado** no sentido da LGPD (art. 5º, III e art. 12) e do
GDPR (considerando 26), isto é, quem recebe não consegue, por meios técnicos razoáveis e disponíveis, associá-lo a uma
pessoa. Dentro do sistema (banco de dados) os dados continuam pessoais e protegidos (campos sensíveis cifrados, acesso
por perfil e por vínculo com o aluno).

## 2. Princípio de funcionamento

1. **Seleção por SQL, por aluno.** Cada pedido à IA é feito para UM aluno. Todas as consultas (cadastro, diários, Kanban,
   estudo de caso, perfil funcional, resumos, anexos e a busca vetorial do RAG) filtram pelo aluno selecionado e só
   pelas fontes marcadas e pelo período escolhido (minimização, LGPD art. 6º, III; GDPR art. 5(1)(c)).
2. **Anonimização antes do envio** (seção 3).
3. **Envio** ao Gemini só do texto anonimizado.
4. **Retorno.** O sistema já sabe para qual aluno fez o pedido; ele confere a resposta (códigos BNCC existentes, notas
   de 1 a 5, JSON válido) e só então troca os marcadores pelos nomes, para exibir ou salvar internamente.

Nenhuma informação que permita voltar à pessoa é enviada ou guardada fora da requisição: os marcadores são
**genéricos** (o mesmo `[ALUNO]` para todos os alunos) e a correspondência marcador → nome existe apenas na memória do
servidor durante o pedido, sendo descartada em seguida.

## 3. Técnicas aplicadas

| Etapa | Técnica | Onde (código) |
|---|---|---|
| Supressão de identificadores diretos | Nome do aluno, responsáveis, docentes, terapeutas, escola e município viram marcadores genéricos (`[ALUNO]`, `[RESPONSAVEL_1]`, `[DOCENTE_1]`, `[TERAPEUTA_1]`, `[ESCOLA]`, `[MUNICIPIO]`); nomes inteiros e por partes | `core/services/pii_vault.py` |
| Supressão de ids internos | UUIDs do aluno, escola, docentes e de qualquer registro viram marcador; nada de código fixo por pessoa | `pii_vault.py` |
| Supressão de dados de contato e documentos | CPF, CNPJ, RG, SUS, registros profissionais, e-mail, telefone, CEP, endereço, data de nascimento, "Dra. Fulana", campos rotulados ("Mãe: ...") | `core/services/document_anonymizer.py` |
| Generalização (quase-identificadores) | Idade → faixa etária; turma removida; diagnóstico → "TEA, nível de suporte X" (sem CID, laudo ou médico); escola só pelo tipo; "Cidade/UF" → `[LOCAL]`; datas exatas → mês/ano | `pii_vault.generalize`, `age_band`, `general_diagnosis`; `anonymization_service.py` |
| Barreira final | Todo prompt e todo texto vetorizado passa de novo pelas regras de padrão no envio | `infrastructure/services/gemini_service.py` |
| Índice do RAG | O texto vetorizado (e guardado no índice) já é anonimizado; a busca usa a pergunta anonimizada | `infrastructure/services/rag_service.py` |

O mapa de todas as chamadas à IA, com entradas, anonimização, prompt e saída, está na página
**Administração > Prompts de IA > Fluxo de anonimização** (fonte: `core/constants/ai_flows.py`). Um teste automatizado
impede criar um prompt novo sem registrá-lo no fluxograma.

## 4. Dados enviados, por categoria

| Categoria | Enviado? | Forma |
|---|---|---|
| Nome do aluno, responsáveis, docentes, terapeutas | Não | Marcador genérico |
| Nome da escola e do município | Não | `[ESCOLA]`, `[MUNICIPIO]`/`[LOCAL]` |
| Ids internos | Não | `[REGISTRO]` |
| Data de nascimento, CPF, RG, contatos, endereço | Não | Removidos/marcadores |
| Idade | Generalizada | Faixa (ex.: "6 a 7 anos") |
| Ano escolar | Sim | Necessário para a tarefa pedagógica |
| Diagnóstico | Generalizado | "TEA, nível de suporte X" |
| Datas | Generalizadas | Mês/ano |
| Observações pedagógicas, diários, Kanban, estudo de caso, anexos | Sim | Texto com as supressões e generalizações acima |
| Áudio (diário escolar por voz e diário familiar) | **Sim, bruto** | Ver seção 5 |

## 5. Riscos residuais e medidas

1. **Texto livre.** Relatos muito específicos podem permitir reidentificação por quem já conhece a criança, e um nome
   que não está cadastrado (ex.: um colega citado de passagem) pode não ser detectado. Medidas: regras de supressão,
   generalização de datas e lugares, orientação aos professores para não escreverem nomes de terceiros, revisão
   periódica de amostras. Risco classificado como **baixo a moderado**.
2. **Áudio.** O áudio é enviado sem anonimização (voz e o que for falado). Decisão do projeto: manter a função, com
   **aviso explícito** na tela; o texto transcrito passa pela anonimização em todos os usos seguintes. Para essa função
   o tratamento **não é anônimo** e precisa de base legal própria (consentimento específico do responsável, LGPD art.
   14 §1º) e de contrato com o operador.
3. **Dados já vetorizados antes desta versão.** O índice antigo do RAG guarda texto não anonimizado; ele é anonimizado
   no momento do envio, mas recomenda-se revetorizar para limpar o banco.
4. **Prompts editados no banco.** Textos personalizados pelo administrador podem citar identificadores; revisar.

## 6. Medidas organizacionais recomendadas

- Contrato de tratamento de dados com o Google e uso do plano pago da API (sem uso dos dados para treino), cobrindo a
  transferência internacional (LGPD art. 33; GDPR cap. V).
- Registro das operações de tratamento e RIPD/DPIA (LGPD art. 37–38; GDPR art. 30 e 35), usando este relatório e o
  fluxograma.
- Revisão deste relatório a cada mudança em chamadas à IA ou em fontes de dados.

## 7. Verificação

- Testes automatizados em `tests/unit/test_deanon_map.py`: nada identificável sai (nomes, ids, CID, turma), texto livre
  é limpo, quase-identificadores são generalizados e todo prompt está no fluxograma.
- Verificação com os dados reais dos 5 alunos cadastrados em 05/12/2026, montando o contexto com todas as fontes:
  0 nomes cadastrados, 0 ids internos, 0 datas exatas, 0 nomes de município e nenhuma turma no texto enviado.
