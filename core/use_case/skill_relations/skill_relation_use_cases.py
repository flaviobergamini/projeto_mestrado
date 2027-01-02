"""Relações entre habilidades. O grafo é UM documento JSON por aluno + habilidade finalística (fonte única): a tela é
desenhada a partir dele e a IA recebe uma versão anonimizada dele. Regra aqui; HTTP nas rotas."""
import hashlib
import json
import logging
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from core.interfaces.i_ai_gateway import IAiGateway
from core.interfaces.i_prompt_provider import IPromptProvider
from core.interfaces.i_safeguard_log import ISafeguardLog
from core.interfaces.i_skill_relation_repository import ISkillRelationRepository, SkillRelationError
from core.interfaces.i_student_reader import IStudentReader
from core.kernel.result import Result
from core.use_case.skill_plan.prompts import SKILL_PLAN_SETTINGS_KEY, DEFAULT_SKILL_PLAN_SETTINGS, resolve_round1_settings

logger = logging.getLogger(__name__)

MAX_RELATIONS = 6  # teto de relações novas por geração (a IA usa menos quando o caso pede)
FIELD_NAMES = {
    "selfOtherUs": "O eu, o outro e o nós", "bodyGestures": "Corpo, gestos e movimentos",
    "linesSounds": "Traços, sons, cores e formas", "listeningSpeaking": "Escuta, fala, pensamento e imaginação",
    "spacesTimes": "Espaços, tempos, quantidades, relações e transformações",
}
# seta no JSON: "both" = relação bidirecional, sem seta (padrão); "out" = finalística → habilidade; "in" = o inverso
DIRECTIONS = ("both", "out", "in")
ARROW_BY_DIRECTION = {"both": "none", "out": "finalistic_to_related", "in": "related_to_finalistic"}
DIRECTION_BY_ARROW = {v: k for k, v in ARROW_BY_DIRECTION.items()}
MIN_STARS, MAX_STARS = 1, 4  # só habilidades em andamento entram no grafo (0 = não avaliada, 5 = concluída)


def _in_range(score: int) -> bool:
    return MIN_STARS <= (score or 0) <= MAX_STARS


def _stars(brief: dict) -> int:
    """Estrelas que valem como fato: sugestão da IA ainda não confirmada conta como 0."""
    return (brief.get("score") or 0) if brief.get("confirmed", True) else 0


def _fingerprint(group: dict) -> str:
    """Impressão do texto de uma adaptação, para saber se alguém o editou depois que a IA o escreveu."""
    text = [group.get("adaptation") or "", group.get("justification") or "",
            [a.get("action") or "" for a in group.get("actions") or []]]
    return hashlib.sha256(json.dumps(text, ensure_ascii=False).encode("utf-8")).hexdigest()


def _for_ai(brief: dict) -> bool:
    """Vai para a IA: tem estrela (1 a 5) ou, mesmo com 0, tem observação."""
    return _stars(brief) > 0 or bool((brief.get("observation") or "").strip())


def _public(brief: dict) -> dict:
    return {**{k: brief[k] for k in ("id", "code", "grade", "area", "description")}, "score": _stars(brief), "is_base": bool(brief.get("is_base"))}


async def build_view(repo: ISkillRelationRepository, student_id: str, skill_id: str) -> Optional[dict]:
    """O que a tela desenha: o documento JSON + dados vivos (código, descrição e ESTRELAS ATUAIS de cada nó)."""
    if hasattr(repo, "load_view"):  # uma conexão só (o banco é remoto)
        bundle = await repo.load_view(student_id, skill_id)
        if not bundle:
            return None
        info, doc, revision, briefs, adaptations = (bundle[k] for k in ("info", "doc", "revision", "briefs", "adaptations"))
    else:
        info = await repo.skill_info(student_id, skill_id)
        if not info:
            return None
        doc, revision = await repo.get_document(student_id, skill_id)
        briefs = await repo.skill_briefs(student_id, [r["skill_id"] for r in doc["related"] if r.get("skill_id")])
        adaptations = await repo.plan_adaptations(student_id, skill_id)
    relations = []
    for r in doc["related"]:  # tudo o que está no JSON aparece (a regra de 1 a 4 estrelas vale para CRIAR, não para esconder)
        is_field = r.get("kind") == "field"
        if not is_field and r.get("skill_id") not in briefs:
            continue
        relations.append({
            "id": r["id"], "skill_id": skill_id, "kind": "field" if is_field else "skill",
            "field_key": r.get("field_key") if is_field else None,
            "related_skill": None if is_field else _public(briefs[r["skill_id"]]),
            "direction": r.get("direction") or "both", "justification": r.get("reason") or "",
            "adaptation": r.get("adaptation") or "", "actions": r.get("actions") or [],
            "source": r.get("origin") or "manual", "created_by": None, "x": r.get("x"), "y": r.get("y"),
        })
    return {"skill": {**{k: v for k, v in info.items() if k != "observation"}, "score": _stars(info)}, "relations": relations,
            "revision": revision, "document": doc, "adaptations": adaptations}  # plano da finalística (alimenta o Kanban)


async def build_ai_graph(repo: ISkillRelationRepository, student_id: str, skill_id: str, with_candidates: bool = False) -> Optional[dict]:
    """O grafo em JSON para a IA: SEM ids e sem nome de aluno; só códigos, descrições, estrelas, observações, direção e motivo."""
    info = await repo.skill_info(student_id, skill_id)
    if not info:
        return None
    doc, _ = await repo.get_document(student_id, skill_id)
    briefs = await repo.skill_briefs(student_id, [r["skill_id"] for r in doc["related"] if r.get("skill_id")])

    def node(b: dict) -> dict:
        return {"code": b["code"], "grade": b["grade"], "area": b["area"], "description": b["description"],
                "stars": _stars(b), "stars_justification": (b.get("score_justification") or "") if _stars(b) else "",
                "observation": b.get("observation") or ""}

    out = {
        "finalistic": node(info),
        "related": [
            {**node(briefs[r["skill_id"]]),
             "arrow": ARROW_BY_DIRECTION.get(r.get("direction") or "both", "none"),
             "origin": r.get("origin") or "manual", "reason": r.get("reason") or ""}
            for r in doc["related"] if r.get("skill_id") in briefs and _for_ai(briefs[r["skill_id"]])  # 0 estrela sem observação não vai à IA
        ],
    }
    if with_candidates:
        linked = {r.get("skill_id") for r in doc["related"]}
        out["candidates"] = [node(c) for c in await repo.candidates(student_id, skill_id) if c["id"] not in linked and _for_ai(c)]
    return out


def remember_ai_response(doc: dict, kind: str, raw: dict) -> None:
    """Guarda no documento do grafo a ÚLTIMA resposta bruta da IA ("relations" ou "adaptations"), para a tela de contexto
    mostrar entrada e saída. É a resposta como a IA a escreveu: só pseudônimos, nunca os nomes reais."""
    doc.setdefault("ai_last", {})[kind] = {"at": datetime.now(timezone.utc).isoformat(), "data": raw}


async def last_ai_response(repository: ISkillRelationRepository, student_id: str, skill_id: str, kind: str) -> Optional[dict]:
    doc, _ = await repository.get_document(student_id, skill_id)
    return (doc.get("ai_last") or {}).get(kind)


def _find(doc: dict, relation_id: str) -> Optional[dict]:
    return next((r for r in doc["related"] if r.get("id") == relation_id), None)


class SkillRelationUseCases:
    """Leitura e edição do grafo (cada operação atualiza o JSON de forma atômica e sobe a revisão)."""

    def __init__(self, repository: ISkillRelationRepository) -> None:
        self.repository = repository

    async def overview(self, student_id: str, filters: Optional[dict] = None) -> Result:
        return Result.ok(await self.repository.overview(student_id, filters))

    async def areas(self, student_id: str) -> Result:
        return Result.ok(await self.repository.areas(student_id))

    async def list_relations(self, student_id: str, skill_id: str) -> Result:
        view = await build_view(self.repository, student_id, skill_id)
        return Result.ok(view) if view else Result.not_found("Habilidade não encontrada.")

    async def graph_json(self, student_id: str, skill_id: str) -> Result:
        graph = await build_ai_graph(self.repository, student_id, skill_id)
        return Result.ok(graph) if graph else Result.not_found("Habilidade não encontrada.")

    async def create(self, student_id: str, skill_id: str, data: dict, user: dict) -> Result:
        mother = await self.repository.skill_info(student_id, skill_id)
        if not mother:
            return Result.not_found("Habilidade não encontrada.")
        if not mother["finalistic"]:
            return Result.bad_request("Marque a habilidade como finalística antes de relacioná-la com outras.")
        related_id = data.get("related_skill_id")
        if not related_id or related_id == skill_id:
            return Result.bad_request("Escolha outra habilidade para relacionar.")
        related = (await self.repository.skill_briefs(student_id, [related_id])).get(related_id)
        if not related:
            return Result.bad_request("Habilidade relacionada não encontrada.")
        if not _in_range(_stars(related)):
            return Result.bad_request("Só habilidades com 1 a 4 estrelas podem ser relacionadas.")
        new = {"id": str(uuid.uuid4()), "kind": "skill", "skill_id": related_id, "direction": data.get("direction") if data.get("direction") in DIRECTIONS else "both",
               "origin": "manual", "reason": (data.get("reason") or "").strip(), "x": data.get("x"), "y": data.get("y")}

        def change(doc: dict) -> None:
            if any(r.get("skill_id") == related_id for r in doc["related"]):
                raise SkillRelationError("Essa relação já existe.")
            doc["related"].append(new)

        try:
            await self.repository.mutate(student_id, skill_id, change, user)
        except SkillRelationError as e:
            return Result.bad_request(str(e))
        return Result.ok({"id": new["id"]})

    async def update(self, student_id: str, relation_id: str, data: dict, user: dict) -> Result:
        skill_id = await self.repository.find_skill_of_relation(student_id, relation_id)
        if not skill_id:
            return Result.not_found("Relação não encontrada.")

        def change(doc: dict) -> None:
            r = _find(doc, relation_id)
            if not r:
                raise SkillRelationError("Relação não encontrada.")
            if data.get("direction") in DIRECTIONS:
                r["direction"] = data["direction"]
            reason = data.get("reason", data.get("justification"))
            if reason is not None:
                r["reason"] = str(reason).strip()
                r["origin"] = "manual"  # editada por uma pessoa
            if "x" in data and "y" in data:
                r["x"], r["y"] = data["x"], data["y"]

        try:
            await self.repository.mutate(student_id, skill_id, change, user)
        except SkillRelationError as e:
            return Result.not_found(str(e))
        return Result.ok({"id": relation_id})

    async def set_layout(self, student_id: str, skill_id: str, positions: dict, user: dict) -> Result:
        """Posições dos nós no mapa ({id: {x, y}}; valor nulo limpa a posição de volta ao layout padrão)."""
        def change(doc: dict) -> None:
            for r in doc["related"]:
                if r["id"] in positions:
                    p = positions[r["id"]]
                    r["x"], r["y"] = (p["x"], p["y"]) if p else (None, None)

        await self.repository.mutate(student_id, skill_id, change, user)
        return Result.ok({"saved": len(positions)})

    async def save_adaptations(self, student_id: str, skill_id: str, groups: list[dict], user: dict) -> Result:
        """Edição manual da adaptação da finalística: acrescentar, alterar e apagar adaptações e ações."""
        info = await self.repository.skill_info(student_id, skill_id)
        if not info:
            return Result.not_found("Habilidade não encontrada.")
        if not info["finalistic"]:
            return Result.bad_request("Só a finalística tem adaptação.")
        clean = []
        for g in groups:
            adaptation = str(g.get("adaptation") or "").strip()
            justification = str(g.get("justification") or "").strip()
            actions = [{"id": a.get("id") or "", "action": str(a.get("action") or "").strip()}
                       for a in (g.get("actions") or []) if str(a.get("action") or "").strip()]
            if not (adaptation or justification or actions):
                continue  # adaptação em branco: descartada
            if not adaptation:
                return Result.bad_request("Toda adaptação precisa do texto da adaptação.")
            clean.append({"id": g.get("id") or "", "adaptation": adaptation, "justification": justification, "actions": actions})
        try:
            saved = await self.repository.replace_adaptations(student_id, skill_id, clean)
        except SkillRelationError as e:
            return Result.bad_request(str(e))
        kept = {g["id"] for g in saved}

        def change(doc: dict) -> None:  # a adaptação que a IA atualiza ao regerar pode ter sido apagada
            if doc.get("adaptation_id") and doc["adaptation_id"] not in kept:
                doc.pop("adaptation_id", None)

        await self.repository.mutate(student_id, skill_id, change, user)
        return Result.ok({"adaptations": saved})

    async def clear(self, student_id: str, skill_id: str, user: dict) -> Result:
        """Apaga todas as relações do grafo; a habilidade continua finalística, só que vazia."""
        if not await self.repository.skill_info(student_id, skill_id):
            return Result.not_found("Habilidade não encontrada.")
        removed: list[int] = []

        def change(doc: dict) -> None:
            removed.append(len(doc["related"]))
            doc["related"] = []
            if removed[0]:
                doc.pop("adaptation_id", None)

        await self.repository.mutate(student_id, skill_id, change, user)
        # as adaptações foram escritas a partir das relações: removeu relação, elas deixam de valer
        erased = await self.repository.clear_adaptations(student_id, skill_id, user) if removed[0] else 0
        return Result.ok({"removed": removed[0], "adaptations_removed": erased})

    async def delete(self, student_id: str, relation_id: str, user: dict) -> Result:
        skill_id = await self.repository.find_skill_of_relation(student_id, relation_id)
        if not skill_id:
            return Result.not_found("Relação não encontrada.")

        def change(doc: dict) -> None:
            doc["related"] = [r for r in doc["related"] if r.get("id") != relation_id]
            doc.pop("adaptation_id", None)

        await self.repository.mutate(student_id, skill_id, change, user)
        await self.repository.clear_adaptations(student_id, skill_id, user)  # as adaptações dependiam das relações
        return Result.ok(True)


class GenerateSkillRelationsUseCase:
    """A IA escolhe, entre as habilidades do aluno com estrelas (1 a 5) ou observação, as que apoiam a finalística. Recebe o grafo em JSON
    anonimizado (+ o contexto anonimizado do aluno) e devolve um JSON; as relações válidas entram no documento do grafo."""

    def __init__(self, repository: ISkillRelationRepository, students: IStudentReader, ai: IAiGateway,
                 prompts: IPromptProvider, settings, safeguards: Optional[ISafeguardLog] = None) -> None:
        self.repository, self.students, self.ai, self.prompts, self.settings = repository, students, ai, prompts, settings
        self.safeguards = safeguards

    async def build_request(self, student_id: str, skill_id: str) -> Result:
        if not await self.students.get_by_id(student_id):
            return Result.not_found("Aluno não encontrado.")
        graph = await build_ai_graph(self.repository, student_id, skill_id, with_candidates=True)
        if not graph:
            return Result.not_found("Habilidade não encontrada.")
        if not (await self.repository.skill_info(student_id, skill_id))["finalistic"]:
            return Result.bad_request("Marque a habilidade como finalística antes de gerar as relações.")
        if not graph["candidates"]:
            return Result.bad_request("Não há outras habilidades com estrelas ou observação para relacionar.")
        cfg = resolve_round1_settings(await self.settings.get(SKILL_PLAN_SETTINGS_KEY, DEFAULT_SKILL_PLAN_SETTINGS))
        extra = {}
        if "diary_summary" in cfg["sources"]:
            extra["diary_summary_since"] = (date.today() - timedelta(days=30 * cfg["diary_summary_months"])).isoformat()
        context, name_map = await self.ai.build_context(student_id, cfg["sources"], **extra)
        prompt = (
            f"Aluno: [ALUNO]\n\n=== CONTEXTO ===\n{context}\n\n"
            f"=== GRAFO (JSON) ===\n{json.dumps(graph, ensure_ascii=False, indent=1)}\n\n"
            f"=== LIMITES ===\nNo máximo {MAX_RELATIONS} relações novas. Use menos quando o caso pedir.\n\nGere o JSON."
        )
        prompt = self.ai.reanonymize(prompt, name_map)  # nomes reais (inclusive dentro das observações) viram o identificador
        system = await self.prompts.get("skill_relations")
        return Result.ok({"system": system, "prompt": prompt, "name_map": name_map, "allowed": {c["code"] for c in graph["candidates"]},
                          "sources": cfg["sources"]})

    async def preview(self, student_id: str, skill_id: str) -> Result:
        built = await self.build_request(student_id, skill_id)
        if not built.is_ok:
            return built
        v = built.value
        return Result.ok({"system": v["system"], "prompt": v["prompt"], "sources": v["sources"],
                          "response": await last_ai_response(self.repository, student_id, skill_id, "relations")})

    async def execute(self, student_id: str, skill_id: str, user: dict) -> Result:
        built = await self.build_request(student_id, skill_id)
        if not built.is_ok:
            return built
        v = built.value
        raw = None
        for attempt in (1, 2):
            try:
                raw = await self.ai.generate_json("skill_relations", v["system"], v["prompt"], user.get("user_id"))
                break
            except ValueError as e:
                logger.warning("Relações: JSON inválido (aluno %s, tentativa %s): %s", student_id, attempt, e)
                if attempt == 2:
                    return Result.err(f"A IA não devolveu JSON válido ({e}). Tente novamente.")

        by_code = {c["code"]: c for c in await self.repository.candidates(student_id, skill_id) if c["code"] in v["allowed"]}
        picks: list[tuple[dict, str, str]] = []
        for item in [i for i in (raw.get("relations") or []) if isinstance(i, dict)][:MAX_RELATIONS]:
            target = by_code.get(str(item.get("code") or "").strip())  # anti-alucinação: só as candidatas enviadas
            if target and all(target["id"] != p[0]["id"] for p in picks):
                picks.append((target, self.ai.deanonymize(str(item.get("reason") or ""), v["name_map"]).strip(),
                              DIRECTION_BY_ARROW.get(str(item.get("arrow") or "").strip(), "both")))  # o prompt decide se há seta
        created: list[str] = []

        def change(doc: dict) -> None:
            remember_ai_response(doc, "relations", raw)
            have = {r.get("skill_id") for r in doc["related"]}
            for target, reason, direction in picks:
                if target["id"] in have:
                    continue
                rid = str(uuid.uuid4())
                doc["related"].append({"id": rid, "kind": "skill", "skill_id": target["id"], "direction": direction, "origin": "ai",
                                       "reason": reason, "x": None, "y": None})
                created.append(rid)

        await self.repository.mutate(student_id, skill_id, change, user)
        if self.safeguards:
            proposed = [i for i in (raw.get("relations") or []) if isinstance(i, dict)][:MAX_RELATIONS]
            unknown = sum(str(i.get("code") or "").strip() not in by_code for i in proposed)
            await self.safeguards.record("skill_relations", "relation_created", len(created))
            await self.safeguards.record("skill_relations", "unknown_code_discarded", unknown)
        return Result.ok({"created": len(created), "skipped": len(raw.get("relations") or []) - len(created)})


class GenerateRelationAdaptationsUseCase:
    """2º botão da IA: UMA adaptação (justificativa + ações práticas) só para a finalística, usando as relações como apoio.
    Grava no plano da finalística (o mesmo que alimenta o Kanban); regerar atualiza a mesma adaptação."""

    def __init__(self, repository: ISkillRelationRepository, students: IStudentReader, ai: IAiGateway,
                 prompts: IPromptProvider, settings, safeguards: Optional[ISafeguardLog] = None) -> None:
        self.repository, self.students, self.ai, self.prompts, self.settings = repository, students, ai, prompts, settings
        self.safeguards = safeguards

    async def _record(self, event: str) -> None:
        if self.safeguards:
            await self.safeguards.record("skill_adaptations", event)

    async def build_request(self, student_id: str, skill_id: str) -> Result:
        """Monta exatamente o que vai para a IA (usado na geração e na pré-visualização)."""
        if not await self.students.get_by_id(student_id):
            return Result.not_found("Aluno não encontrado.")
        info = await self.repository.skill_info(student_id, skill_id)
        if not info:
            return Result.not_found("Habilidade não encontrada.")
        if not info["finalistic"]:
            return Result.bad_request("Marque a habilidade como finalística antes de gerar as adaptações.")
        doc, _ = await self.repository.get_document(student_id, skill_id)
        if not doc["related"]:
            return Result.bad_request("Ligue ao menos uma habilidade à finalística antes de gerar as adaptações.")
        graph = await build_ai_graph(self.repository, student_id, skill_id)
        graph["fields"] = [{"key": r["field_key"], "name": FIELD_NAMES.get(r["field_key"], r["field_key"]), "reason": r.get("reason") or ""}
                           for r in doc["related"] if r.get("kind") == "field" and r.get("field_key")]
        cfg = resolve_round1_settings(await self.settings.get(SKILL_PLAN_SETTINGS_KEY, DEFAULT_SKILL_PLAN_SETTINGS))
        extra = {}
        if "diary_summary" in cfg["sources"]:
            extra["diary_summary_since"] = (date.today() - timedelta(days=30 * cfg["diary_summary_months"])).isoformat()
        context, name_map = await self.ai.build_context(student_id, cfg["sources"], **extra)
        prompt = self.ai.reanonymize(
            f"Aluno: [ALUNO]\n\n=== CONTEXTO ===\n{context}\n\n"
            f"=== GRAFO (JSON) ===\n{json.dumps(graph, ensure_ascii=False, indent=1)}\n\nGere o JSON.", name_map)
        system = await self.prompts.get("skill_adaptations")
        return Result.ok({"system": system, "prompt": prompt, "name_map": name_map, "doc": doc, "sources": cfg["sources"]})

    async def preview(self, student_id: str, skill_id: str) -> Result:
        built = await self.build_request(student_id, skill_id)
        if not built.is_ok:
            return built
        v = built.value  # o mapa de nomes nunca sai do servidor
        return Result.ok({"system": v["system"], "prompt": v["prompt"], "sources": v["sources"],
                          "response": await last_ai_response(self.repository, student_id, skill_id, "adaptations")})

    async def execute(self, student_id: str, skill_id: str, user: dict) -> Result:
        built = await self.build_request(student_id, skill_id)
        if not built.is_ok:
            return built
        system, prompt, name_map, doc = (built.value[k] for k in ("system", "prompt", "name_map", "doc"))
        raw = None
        for attempt in (1, 2):
            try:
                raw = await self.ai.generate_json("skill_adaptations", system, prompt, user.get("user_id"))
                break
            except ValueError as e:
                logger.warning("Adaptações: JSON inválido (aluno %s, tentativa %s): %s", student_id, attempt, e)
                if attempt == 2:
                    return Result.err(f"A IA não devolveu JSON válido ({e}). Tente novamente.")

        adaptation = self.ai.deanonymize(str(raw.get("adaptation") or ""), name_map).strip()
        if not adaptation:
            await self._record("response_incomplete")
            return Result.err("A IA não devolveu a adaptação. Tente novamente.")
        justification = self.ai.deanonymize(str(raw.get("justification") or ""), name_map).strip()
        actions = [self.ai.deanonymize(str(a), name_map).strip() for a in (raw.get("actions") or []) if str(a).strip()][:6]
        if not actions:
            await self._record("response_incomplete")
            return Result.err("A IA não devolveu ações práticas. Tente novamente.")
        # a IA só reescreve a própria adaptação se ninguém a editou; editada, ela fica e a nova entra ao lado
        previous = next((g for g in await self.repository.plan_adaptations(student_id, skill_id)
                         if g.get("id") == doc.get("adaptation_id")), None)
        kept_edited = bool(previous) and _fingerprint(previous) != doc.get("adaptation_hash")
        try:
            group_id = await self.repository.save_finalistic_adaptation(
                student_id, skill_id, None if kept_edited else doc.get("adaptation_id"), adaptation, justification, actions)
        except SkillRelationError as e:
            return Result.bad_request(str(e))

        saved = next((g for g in await self.repository.plan_adaptations(student_id, skill_id) if g.get("id") == group_id), {})

        def change(d: dict) -> None:
            remember_ai_response(d, "adaptations", raw)
            d["adaptation_id"] = group_id  # regerar atualiza esta mesma adaptação (e os cards do Kanban dela)
            d["adaptation_hash"] = _fingerprint(saved)

        await self.repository.mutate(student_id, skill_id, change, user)
        await self._record("edited_adaptation_preserved" if kept_edited
                           else "adaptation_overwritten" if previous else "adaptation_created")
        return Result.ok({"adapted": 1, "actions": len(actions), "kept_edited": kept_edited})
