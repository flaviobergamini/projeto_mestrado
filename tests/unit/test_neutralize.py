"""Textos de análise da IA não levam nome do aluno, docente ou escola."""
from core.kernel.container import Container  # noqa: F401  (evita import circular)
from infrastructure.services.anonymization_service import neutralize


def test_pseudonyms_become_generic_terms():
    assert neutralize("[ALUNO] reconhece letras.") == "O(a) estudante reconhece letras."
    assert neutralize("Para [ALUNO], a leitura será mediada.") == "Para o(a) estudante, a leitura será mediada."
    assert neutralize("Relato de [ALUNO] com [DOCENTE_3] na [ESCOLA].") == "Relato do(a) estudante com o(a) docente na escola."
    assert neutralize("A aluna [ALUNO] copia palavras.") == "A aluna copia palavras."
    assert "[" not in neutralize("ver [REGISTRO] e [CPF]")
