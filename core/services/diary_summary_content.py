"""Texto dos registros de diário enviado à IA no Resumo Diário (manual e automático)."""
from core.constants.diary_questions import DEFAULT_DIARY_QUESTIONS, FAMILY_DIARY_LABELS


def format_entries_block(entries: list[dict]) -> str:
    """Os diários escolar e familiar usam as mesmas colunas com perguntas diferentes: cada resposta vai com a pergunta
    da sua origem (na escola, vale também o texto personalizado do aluno)."""
    lines = ["=== REGISTROS DE DIÁRIO SELECIONADOS ==="]
    for e in entries:
        family = e.get("source") == "family"
        lines.append(f"- [{'Diário Familiar' if family else 'Diário Escolar'}] Data: {e.get('diary_date')}")
        if e.get("presence"):
            reason = f" (motivo: {e['absence_reason']})" if e.get("absence_reason") else ""
            lines.append(f"  Presença: {e['presence']}{reason}")
        if e.get("open_observation"):
            lines.append(f"  Observação: {e['open_observation']}")
        labels = FAMILY_DIARY_LABELS if family else {**dict(DEFAULT_DIARY_QUESTIONS), **(e.get("question_labels") or {})}
        answers = [f"{labels[key]} {e[key]}" for key, _ in DEFAULT_DIARY_QUESTIONS if e.get(key)]
        answers += [f"{c.get('label')} {c['answer']}" for c in e.get("custom_answers") or [] if c.get("label") and c.get("answer")]
        if answers:
            lines.append(f"  Respostas: {'; '.join(answers)}")
    return "\n".join(lines)
