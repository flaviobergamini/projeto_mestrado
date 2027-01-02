"""Esquemas de resposta por operação: a API só pode devolver JSON neste formato. Só o modo JSON não bastou para as
relações (o modelo escrevia uma chave a mais antes do "]"). Os campos são os que os casos de uso leem; a validação das
regras (códigos enviados, faixa de estrelas) continua nos casos de uso."""

_TEXT = {"type": "STRING"}


def _obj(**properties) -> dict:
    # property_ordering: sem ele a API escreve os campos em ordem alfabética (justificativa antes da nota),
    # o que mudou a proporção de habilidades avaliadas. A ordem é a mesma pedida no prompt.
    return {"type": "OBJECT", "properties": properties, "required": list(properties), "property_ordering": list(properties)}


def _list(items: dict) -> dict:
    return {"type": "ARRAY", "items": items}


# Só as relações precisam de esquema. Nas notas e adaptações o modo JSON basta, e o esquema mudava o comportamento
# do modelo (menos habilidades avaliadas).
OUTPUT_SCHEMAS = {
    "skill_relations": _obj(relations=_list(_obj(code=_TEXT, arrow=_TEXT, reason=_TEXT))),
}
