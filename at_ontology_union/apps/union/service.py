import math
import uuid
from dataclasses import dataclass

from asgiref.sync import sync_to_async
from django.db import IntegrityError
from django.db.models import Count
from rest_framework.exceptions import NotAuthenticated
from rest_framework.exceptions import NotFound
from rest_framework.exceptions import ValidationError

from at_ontology.apps.ontology.models import Ontology
from at_ontology.apps.ontology.models import Relationship
from at_ontology.apps.ontology.models import Vertex
from at_ontology.apps.ontology_model.models import OntologyModel
from at_ontology.apps.ontology_model.models import RelationshipType
from at_ontology.apps.ontology_model.models import VertexType
from at_ontology.apps.ontology_model.models import VertexTypePropertyDefinition
from at_ontology_union.apps.union.exceptions import Conflict
from at_ontology_union.apps.union.models import UnionModelSettings

MAX_TOTAL_VERTICES = 600
MAX_TOTAL_RELATIONSHIPS = 2000


@dataclass(frozen=True)
class EffectiveModelSettings:
    ontology_model_name: str
    vertex_type_ids: list[str]
    relationship_type_ids: list[str]
    hierarchy_relationship_type_id: str | None
    effective_relationship_type_ids: list[str]
    mode: str
    hierarchy_relationship_type_name: str | None = None


def _parse_uuid(value, field="id") -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError) as exc:
        raise ValidationError({field: "Некорректный идентификатор"}) from exc


def _parse_uuid_or_not_found(value, message):
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError) as exc:
        raise NotFound(message) from exc


async def get_model_family_ids(model_id: uuid.UUID) -> set[uuid.UUID]:
    visited: set[uuid.UUID] = set()
    frontier: set[uuid.UUID] = {model_id}
    while frontier:
        next_frontier: set[uuid.UUID] = set()
        async for model in OntologyModel.objects.filter(pk__in=frontier):
            if model.id in visited:
                continue
            visited.add(model.id)
            async for imported in model.imports.all():
                if imported.id not in visited and imported.id not in next_frontier:
                    next_frontier.add(imported.id)
        frontier = next_frontier
    return visited


async def get_ontology_model_ids(ontology_id: uuid.UUID) -> set[uuid.UUID]:
    model_ids: set[uuid.UUID] = set()
    ontology = await Ontology.objects.filter(pk=ontology_id).afirst()
    if ontology is None:
        return model_ids
    async for imported in ontology.imports.all():
        model_ids |= await get_model_family_ids(imported.id)
    return model_ids


async def _get_model_by_name(model_name: str) -> OntologyModel:
    if not isinstance(model_name, str) or not model_name.strip():
        raise ValidationError(
            {"ontology_model_name": "Название модели онтологии обязательно"}
        )
    model = await OntologyModel.objects.filter(name=model_name.strip()).afirst()
    if model is None:
        raise ValidationError(
            {
                "ontology_model_name": (
                    f"Модель онтологии «{model_name.strip()}» не найдена"
                )
            }
        )
    return model


def _type_sort_key(item: tuple[uuid.UUID, dict]) -> tuple[str, str, str]:
    return (item[1]["model_name"], item[1]["name"], str(item[0]))


async def _load_family_types(
    model_name: str,
) -> tuple[OntologyModel, dict[uuid.UUID, dict], dict[uuid.UUID, dict]]:
    model = await _get_model_by_name(model_name)
    family_ids = await get_model_family_ids(model.id)
    vertex_types: dict[uuid.UUID, dict] = {}
    async for row in VertexType.objects.filter(
        ontology_model_id__in=family_ids
    ).values("id", "name", "label", "ontology_model__name"):
        vertex_types[row["id"]] = {
            "id": str(row["id"]),
            "name": row["name"],
            "label": row["label"],
            "model_name": row["ontology_model__name"],
        }
    relationship_types: dict[uuid.UUID, dict] = {}
    async for row in RelationshipType.objects.filter(
        ontology_model_id__in=family_ids
    ).values("id", "name", "label", "ontology_model__name"):
        relationship_types[row["id"]] = {
            "id": str(row["id"]),
            "name": row["name"],
            "label": row["label"],
            "model_name": row["ontology_model__name"],
        }
    return model, vertex_types, relationship_types


async def get_family_type_ids(model_name: str) -> tuple[set[uuid.UUID], set[uuid.UUID]]:
    _model, vertex_types, relationship_types = await _load_family_types(model_name)
    return set(vertex_types), set(relationship_types)


def _sorted_ids(types: dict[uuid.UUID, dict]) -> list[str]:
    return [str(uid) for uid, _data in sorted(types.items(), key=_type_sort_key)]


def _all_type_options(types: dict[uuid.UUID, dict]) -> list[dict]:
    return [data for _uid, data in sorted(types.items(), key=_type_sort_key)]


def _validate_id_list(
    value,
    field: str,
    allowed_ids: set[uuid.UUID],
    *,
    required_non_empty: bool,
) -> list[str]:
    if not isinstance(value, list):
        raise ValidationError({field: "Ожидается список идентификаторов"})
    cleaned: list[str] = []
    seen: set[uuid.UUID] = set()
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise ValidationError({field: "Идентификатор типа должен быть строкой"})
        parsed = _parse_uuid(item.strip(), field)
        if parsed not in allowed_ids:
            raise ValidationError(
                {field: "Тип отсутствует в семействе выбранной модели онтологии"}
            )
        if parsed not in seen:
            seen.add(parsed)
            cleaned.append(str(parsed))
    if required_non_empty and not cleaned:
        raise ValidationError({field: "Требуется непустой список типов вершин"})
    return cleaned


def _validate_hierarchy_id(
    value,
    allowed_ids: set[uuid.UUID],
) -> uuid.UUID | None:
    if value is None:
        return None
    if isinstance(value, uuid.UUID):
        parsed = value
    else:
        if not isinstance(value, str) or not value.strip():
            return None
        try:
            parsed = uuid.UUID(value.strip())
        except (ValueError, AttributeError, TypeError) as exc:
            raise ValidationError(
                {"hierarchy_relationship_type_id": "Некорректный идентификатор"}
            ) from exc
    if parsed not in allowed_ids:
        raise ValidationError(
            {
                "hierarchy_relationship_type_id": (
                    "Тип связи отсутствует в семействе выбранной модели онтологии"
                )
            }
        )
    return parsed


async def get_effective_model_settings(model_name: str) -> EffectiveModelSettings:
    _model, vertex_types, relationship_types = await _load_family_types(model_name)
    instance = await UnionModelSettings.objects.filter(
        ontology_model_name=model_name.strip()
    ).afirst()
    all_vertex_ids = _sorted_ids(vertex_types)
    all_relationship_ids = _sorted_ids(relationship_types)
    if instance is None:
        return EffectiveModelSettings(
            ontology_model_name=model_name.strip(),
            vertex_type_ids=all_vertex_ids,
            relationship_type_ids=all_relationship_ids,
            hierarchy_relationship_type_id=None,
            effective_relationship_type_ids=list(all_relationship_ids),
            mode="flat",
            hierarchy_relationship_type_name=None,
        )
    stored_vertex_ids = list(instance.vertex_type_ids or [])
    stored_relationship_ids = list(instance.relationship_type_ids or [])
    hierarchy_id = (
        str(instance.hierarchy_relationship_type_id)
        if instance.hierarchy_relationship_type_id is not None
        else None
    )
    hierarchy_name = None
    if instance.hierarchy_relationship_type_id is not None:
        hierarchy_type = relationship_types.get(instance.hierarchy_relationship_type_id)
        if hierarchy_type is not None:
            hierarchy_name = hierarchy_type["name"]
    base_relationship_ids = (
        stored_relationship_ids if stored_relationship_ids else all_relationship_ids
    )
    effective_relationship_ids = list(base_relationship_ids)
    if hierarchy_id and hierarchy_id not in effective_relationship_ids:
        effective_relationship_ids.append(hierarchy_id)
    return EffectiveModelSettings(
        ontology_model_name=instance.ontology_model_name,
        vertex_type_ids=stored_vertex_ids,
        relationship_type_ids=stored_relationship_ids,
        hierarchy_relationship_type_id=hierarchy_id,
        effective_relationship_type_ids=effective_relationship_ids,
        mode="hierarchy" if hierarchy_id else "flat",
        hierarchy_relationship_type_name=hierarchy_name,
    )


async def serialize_model_setting(instance: UnionModelSettings) -> dict:
    _model, vertex_types, relationship_types = await _load_family_types(
        instance.ontology_model_name
    )
    selected_vertex_ids = [uuid.UUID(value) for value in instance.vertex_type_ids or []]
    selected_relationship_ids = [
        uuid.UUID(value) for value in instance.relationship_type_ids or []
    ]
    if instance.relationship_type_ids:
        shown_relationship_ids = selected_relationship_ids
    else:
        shown_relationship_ids = list(relationship_types.keys())
    hierarchy_id = instance.hierarchy_relationship_type_id
    return {
        "id": str(instance.id),
        "ontology_model_name": instance.ontology_model_name,
        "vertex_type_ids": list(instance.vertex_type_ids or []),
        "relationship_type_ids": list(instance.relationship_type_ids or []),
        "hierarchy_relationship_type_id": (
            str(hierarchy_id) if hierarchy_id is not None else None
        ),
        "hierarchy_relationship_type": (
            relationship_types.get(hierarchy_id) if hierarchy_id is not None else None
        ),
        "vertex_types": [
            vertex_types[uid] for uid in selected_vertex_ids if uid in vertex_types
        ],
        "relationship_types": [
            relationship_types[uid]
            for uid in shown_relationship_ids
            if uid in relationship_types
        ],
        "created_at": instance.created_at.isoformat(),
        "updated_at": instance.updated_at.isoformat(),
    }


async def _get_setting_instance(setting_id) -> UnionModelSettings:
    looked_up_id = _parse_uuid_or_not_found(setting_id, "Настройки не найдены")
    instance = await UnionModelSettings.objects.filter(pk=looked_up_id).afirst()
    if instance is None:
        raise NotFound("Настройки не найдены")
    return instance


async def list_model_settings() -> list[dict]:
    result: list[dict] = []
    async for instance in UnionModelSettings.objects.all().order_by(
        "ontology_model_name"
    ):
        result.append(await serialize_model_setting(instance))
    return result


async def get_model_setting(setting_id) -> dict:
    instance = await _get_setting_instance(setting_id)
    return await serialize_model_setting(instance)


async def create_model_setting(data: dict) -> dict:
    if not isinstance(data, dict):
        raise ValidationError({"detail": "Ожидается объект настроек"})
    model_name = data.get("ontology_model_name")
    model, vertex_types, relationship_types = await _load_family_types(model_name)
    if await UnionModelSettings.objects.filter(
        ontology_model_name=model.name
    ).aexists():
        raise Conflict("Настройки для этой модели онтологии уже существуют")
    vertex_type_ids = _validate_id_list(
        data.get("vertex_type_ids"),
        "vertex_type_ids",
        set(vertex_types),
        required_non_empty=True,
    )
    relationship_type_ids = _validate_id_list(
        data.get("relationship_type_ids", []),
        "relationship_type_ids",
        set(relationship_types),
        required_non_empty=False,
    )
    hierarchy_id = _validate_hierarchy_id(
        data.get("hierarchy_relationship_type_id"), set(relationship_types)
    )
    try:
        instance = await UnionModelSettings.objects.acreate(
            ontology_model_name=model.name,
            vertex_type_ids=vertex_type_ids,
            relationship_type_ids=relationship_type_ids,
            hierarchy_relationship_type_id=hierarchy_id,
        )
    except IntegrityError as exc:
        raise Conflict("Настройки для этой модели онтологии уже существуют") from exc
    return await serialize_model_setting(instance)


async def update_model_setting(setting_id, data: dict) -> dict:
    instance = await _get_setting_instance(setting_id)
    if not isinstance(data, dict):
        raise ValidationError({"detail": "Ожидается объект настроек"})
    target_model_name = (
        data["ontology_model_name"]
        if "ontology_model_name" in data
        else instance.ontology_model_name
    )
    model, vertex_types, relationship_types = await _load_family_types(
        target_model_name
    )
    if model.name != instance.ontology_model_name:
        if await UnionModelSettings.objects.filter(
            ontology_model_name=model.name
        ).exclude(pk=instance.pk).aexists():
            raise Conflict("Настройки для этой модели онтологии уже существуют")
        instance.ontology_model_name = model.name
    raw_vertex_ids = (
        data["vertex_type_ids"]
        if "vertex_type_ids" in data
        else instance.vertex_type_ids
    )
    instance.vertex_type_ids = _validate_id_list(
        raw_vertex_ids,
        "vertex_type_ids",
        set(vertex_types),
        required_non_empty=True,
    )
    raw_relationship_ids = (
        data["relationship_type_ids"]
        if "relationship_type_ids" in data
        else instance.relationship_type_ids
    )
    instance.relationship_type_ids = _validate_id_list(
        raw_relationship_ids,
        "relationship_type_ids",
        set(relationship_types),
        required_non_empty=False,
    )
    raw_hierarchy = (
        data["hierarchy_relationship_type_id"]
        if "hierarchy_relationship_type_id" in data
        else instance.hierarchy_relationship_type_id
    )
    instance.hierarchy_relationship_type_id = _validate_hierarchy_id(
        raw_hierarchy, set(relationship_types)
    )
    try:
        await instance.asave()
    except IntegrityError as exc:
        raise Conflict("Настройки для этой модели онтологии уже существуют") from exc
    return await serialize_model_setting(instance)


async def delete_model_setting(setting_id) -> None:
    instance = await _get_setting_instance(setting_id)
    await instance.adelete()


async def get_default_model_settings(model_name: str | None) -> dict:
    _model, vertex_types, relationship_types = await _load_family_types(model_name)
    return {
        "ontology_model_name": model_name.strip(),
        "vertex_type_ids": _sorted_ids(vertex_types),
        "relationship_type_ids": _sorted_ids(relationship_types),
        "hierarchy_relationship_type_id": None,
        "hierarchy_relationship_type": None,
        "vertex_types": _all_type_options(vertex_types),
        "relationship_types": _all_type_options(relationship_types),
    }


async def get_effective_model_settings_data(model_name: str | None) -> dict:
    _model, vertex_types, relationship_types = await _load_family_types(model_name)
    settings = await get_effective_model_settings(model_name)
    vertex_options = [
        vertex_types[uid]
        for uid in sorted(
            (uuid.UUID(value) for value in settings.vertex_type_ids),
            key=lambda item: (vertex_types[item]["model_name"], vertex_types[item]["name"], str(item)),
        )
        if uid in vertex_types
    ]
    relationship_options = [
        relationship_types[uid]
        for uid in sorted(
            (uuid.UUID(value) for value in settings.effective_relationship_type_ids),
            key=lambda item: (
                relationship_types[item]["model_name"],
                relationship_types[item]["name"],
                str(item),
            ),
        )
        if uid in relationship_types
    ]
    return {
        "ontology_model_name": settings.ontology_model_name,
        "vertex_type_ids": settings.vertex_type_ids,
        "relationship_type_ids": settings.relationship_type_ids,
        "effective_relationship_type_ids": settings.effective_relationship_type_ids,
        "hierarchy_relationship_type_id": settings.hierarchy_relationship_type_id,
        "hierarchy_relationship_type_name": settings.hierarchy_relationship_type_name,
        "mode": settings.mode,
        "vertex_types": vertex_options,
        "relationship_types": relationship_options,
    }


async def _get_model_by_id(model_id) -> OntologyModel:
    looked_up_id = _parse_uuid_or_not_found(model_id, "Модель онтологии не найдена")
    model = await OntologyModel.objects.filter(pk=looked_up_id).afirst()
    if model is None:
        raise NotFound("Модель онтологии не найдена")
    return model


async def list_model_vertex_types(model_id) -> list[dict]:
    model = await _get_model_by_id(model_id)
    family_ids = await get_model_family_ids(model.id)
    result = []
    async for row in VertexType.objects.filter(
        ontology_model_id__in=family_ids
    ).values("id", "name", "label", "ontology_model__name"):
        result.append(
            {
                "id": str(row["id"]),
                "name": row["name"],
                "label": row["label"],
                "model_name": row["ontology_model__name"],
            }
        )
    return sorted(result, key=lambda item: (item["model_name"], item["name"], item["id"]))


async def list_model_relationship_types(model_id) -> list[dict]:
    model = await _get_model_by_id(model_id)
    family_ids = await get_model_family_ids(model.id)
    result = []
    async for row in RelationshipType.objects.filter(
        ontology_model_id__in=family_ids
    ).values("id", "name", "label", "ontology_model__name"):
        result.append(
            {
                "id": str(row["id"]),
                "name": row["name"],
                "label": row["label"],
                "model_name": row["ontology_model__name"],
            }
        )
    return sorted(result, key=lambda item: (item["model_name"], item["name"], item["id"]))


async def _vertex_type_chain(type_id: uuid.UUID) -> list[uuid.UUID]:
    result: list[uuid.UUID] = []
    seen: set[uuid.UUID] = set()
    current = type_id
    while current is not None and current not in seen:
        seen.add(current)
        result.append(current)
        row = (
            await VertexType.objects.filter(pk=current)
            .values("derived_from_id")
            .afirst()
        )
        current = row["derived_from_id"] if row else None
    return result


async def list_model_vertex_type_properties(model_id, type_id) -> list[dict]:
    model = await _get_model_by_id(model_id)
    family_ids = await get_model_family_ids(model.id)
    looked_up_type = _parse_uuid_or_not_found(type_id, "Тип вершины не найден")
    vertex_type = await VertexType.objects.filter(
        pk=looked_up_type, ontology_model_id__in=family_ids
    ).afirst()
    if vertex_type is None:
        raise NotFound("Тип вершины не найден")
    type_ids = await _vertex_type_chain(vertex_type.id)
    result = []
    async for row in VertexTypePropertyDefinition.objects.filter(
        vertex_type_id__in=type_ids
    ).values("id", "name", "label", "vertex_type__ontology_model__name"):
        result.append(
            {
                "id": str(row["id"]),
                "name": row["name"],
                "label": row["label"],
                "model_name": row["vertex_type__ontology_model__name"],
            }
        )
    return sorted(result, key=lambda item: (item["model_name"], item["name"], item["id"]))


async def validate_property_selection(raw, settings: EffectiveModelSettings) -> dict[str, list[str]]:
    if raw is None:
        return {}
    if not isinstance(raw, list):
        raise ValidationError(
            {"property_selection": "Ожидается список выбранных свойств"}
        )
    _model, family_vertex_types, _relationship_types = await _load_family_types(
        settings.ontology_model_name
    )
    effective_type_ids = set(settings.vertex_type_ids)
    result: dict[str, list[str]] = {}
    allowed_cache: dict[uuid.UUID, set[uuid.UUID]] = {}
    for entry in raw:
        if not isinstance(entry, dict):
            raise ValidationError(
                {"property_selection": "Каждый элемент должен быть объектом"}
            )
        type_id_value = entry.get("vertex_type_id")
        parsed_type_id = _parse_uuid(type_id_value, "property_selection")
        type_id_str = str(parsed_type_id)
        if type_id_str not in effective_type_ids or parsed_type_id not in family_vertex_types:
            raise ValidationError(
                {
                    "property_selection": (
                        "Тип вершины отсутствует среди выбранных типов эффективных настроек"
                    )
                }
            )
        definition_values = entry.get("property_definition_ids", [])
        if not isinstance(definition_values, list):
            raise ValidationError(
                {"property_selection": "property_definition_ids должен быть списком"}
            )
        if parsed_type_id not in allowed_cache:
            type_ids = await _vertex_type_chain(parsed_type_id)
            allowed_cache[parsed_type_id] = set(
                [
                    value
                    async for value in VertexTypePropertyDefinition.objects.filter(
                        vertex_type_id__in=type_ids
                    ).values_list("id", flat=True)
                ]
            )
        allowed_ids = allowed_cache[parsed_type_id]
        for definition_value in definition_values:
            parsed_definition = _parse_uuid(definition_value, "property_selection")
            if parsed_definition not in allowed_ids:
                raise ValidationError(
                    {
                        "property_selection": (
                            "Определение свойства не принадлежит выбранному типу вершины"
                        )
                    }
                )
            bucket = result.setdefault(type_id_str, [])
            definition_str = str(parsed_definition)
            if definition_str not in bucket:
                bucket.append(definition_str)
        if type_id_str in result and not result[type_id_str]:
            del result[type_id_str]
    return result


async def list_models_data() -> list[dict]:
    result = []
    async for model in OntologyModel.objects.all().order_by("name"):
        result.append(
            {
                "id": str(model.id),
                "name": model.name,
                "label": model.label,
                "description": model.description,
                "compatible": True,
            }
        )
    return result


async def _serialize_imports(ontology: Ontology) -> list[dict]:
    imports: list[dict] = []
    async for imported in ontology.imports.all():
        imports.append({"id": str(imported.id), "name": imported.name})
    imports.sort(key=lambda item: item["name"])
    return imports


async def _serialize_ontology(ontology: Ontology, *, detail: bool = False) -> dict:
    data = {
        "id": str(ontology.id),
        "name": ontology.name,
        "label": ontology.label,
        "description": ontology.description,
        "is_public": ontology.user_id is None,
        "imports": await _serialize_imports(ontology),
    }
    if detail:
        data["vertices_count"] = await Vertex.objects.filter(
            ontology_id=ontology.id
        ).acount()
        data["relationships_count"] = await Relationship.objects.filter(
            ontology_id=ontology.id
        ).acount()
    return data


async def list_ontologies_data(
    user_id: int | None, model_names: list[str] | None = None
) -> dict:
    requested_model_ids: set[uuid.UUID] | None = None
    if model_names:
        cleaned_names = [name.strip() for name in model_names if name and name.strip()]
        if cleaned_names:
            found_models = [
                model
                async for model in OntologyModel.objects.filter(name__in=cleaned_names)
            ]
            found_by_name = {model.name: model for model in found_models}
            for name in cleaned_names:
                if name not in found_by_name:
                    raise ValidationError(
                        {"models": f"Модель онтологии «{name}» не найдена"}
                    )
            requested_model_ids = {model.id for model in found_models}

    async def matches(ontology: Ontology) -> bool:
        if requested_model_ids is None:
            return True
        ontology_model_ids = await get_ontology_model_ids(ontology.id)
        return bool(ontology_model_ids & requested_model_ids)

    public: list[dict] = []
    async for ontology in Ontology.objects.filter(user_id__isnull=True).order_by("name"):
        if await matches(ontology):
            public.append(await _serialize_ontology(ontology))
    personal: list[dict] = []
    if user_id is not None:
        async for ontology in Ontology.objects.filter(user_id=user_id).order_by("name"):
            if await matches(ontology):
                personal.append(await _serialize_ontology(ontology))
    return {"public": public, "personal": personal}


async def get_ontology_detail(ontology_id, user_id: int | None) -> dict:
    looked_up_id = _parse_uuid_or_not_found(ontology_id, "Онтология не найдена")
    ontology = await Ontology.objects.filter(pk=looked_up_id).afirst()
    if ontology is None:
        raise NotFound("Онтология не найдена")
    if ontology.user_id is not None and ontology.user_id != user_id:
        raise NotFound("Онтология не найдена")
    return await _serialize_ontology(ontology, detail=True)


async def get_compatible_ontologies_for_model(
    model_name: str, user_id: int | None
) -> list[dict]:
    await _get_model_by_name(model_name)
    data = await list_ontologies_data(user_id, model_names=[model_name])
    return data["public"] + data["personal"]


def _parse_stats_ontology_ids(ontology_ids) -> list[uuid.UUID]:
    if ontology_ids is None:
        return []
    if not isinstance(ontology_ids, list):
        raise ValidationError({"ontology_ids": "Ожидается список идентификаторов"})
    parsed: list[uuid.UUID] = []
    for item in ontology_ids:
        if not isinstance(item, str) or not item.strip():
            raise ValidationError(
                {"ontology_ids": "Идентификатор онтологии должен быть строкой"}
            )
        parsed.append(_parse_uuid(item.strip(), "ontology_ids"))
    return parsed


async def get_selection_stats(
    ontology_model_name: str,
    ontology_ids,
    *,
    user_id: int | None,
) -> dict:
    model = await _get_model_by_name(ontology_model_name)
    settings = await get_effective_model_settings(model.name)
    parsed_ids = _parse_stats_ontology_ids(ontology_ids)
    vertex_type_ids = {uuid.UUID(value) for value in settings.vertex_type_ids}
    relationship_type_ids = {
        uuid.UUID(value) for value in settings.effective_relationship_type_ids
    }
    by_vertex_type: dict[str, dict] = {}
    by_relationship_type: dict[str, dict] = {}
    per_ontology: list[dict] = []
    total_vertices = 0
    total_relationships = 0
    for ontology_id in parsed_ids:
        ontology = await Ontology.objects.filter(pk=ontology_id).afirst()
        if ontology is None:
            raise NotFound("Онтология не найдена")
        if ontology.user_id is not None and ontology.user_id != user_id:
            raise NotFound("Онтология не найдена")
        model_ids = await get_ontology_model_ids(ontology.id)
        if model.id not in model_ids:
            raise ValidationError(
                {
                    "ontology_ids": (
                        f"Онтология «{ontology.name}» несовместима с моделью "
                        f"«{model.name}»"
                    )
                }
            )
        ontology_vertices = 0
        async for row in (
            Vertex.objects.filter(
                ontology_id=ontology.id, type_id__in=vertex_type_ids
            )
            .values("type_id", "type__name", "type__ontology_model__name")
            .order_by()
            .annotate(count=Count("id"))
        ):
            key = str(row["type_id"])
            count = row["count"]
            ontology_vertices += count
            entry = by_vertex_type.setdefault(
                key,
                {
                    "vertex_type_id": key,
                    "vertex_type_name": row["type__name"],
                    "model_name": row["type__ontology_model__name"],
                    "count": 0,
                },
            )
            entry["count"] += count
        ontology_relationships = 0
        async for row in (
            Relationship.objects.filter(
                ontology_id=ontology.id,
                type_id__in=relationship_type_ids,
                source__type_id__in=vertex_type_ids,
                target__type_id__in=vertex_type_ids,
            )
            .values("type_id", "type__name", "type__ontology_model__name")
            .order_by()
            .annotate(count=Count("id"))
        ):
            key = str(row["type_id"])
            count = row["count"]
            ontology_relationships += count
            entry = by_relationship_type.setdefault(
                key,
                {
                    "relationship_type_id": key,
                    "relationship_type_name": row["type__name"],
                    "model_name": row["type__ontology_model__name"],
                    "count": 0,
                },
            )
            entry["count"] += count
        per_ontology.append(
            {
                "ontology_id": str(ontology.id),
                "ontology_name": ontology.name,
                "vertices": ontology_vertices,
                "relationships": ontology_relationships,
            }
        )
        total_vertices += ontology_vertices
        total_relationships += ontology_relationships
    exceeded = []
    if total_vertices > MAX_TOTAL_VERTICES:
        exceeded.append(
            {"kind": "vertices", "count": total_vertices, "limit": MAX_TOTAL_VERTICES}
        )
    if total_relationships > MAX_TOTAL_RELATIONSHIPS:
        exceeded.append(
            {
                "kind": "relationships",
                "count": total_relationships,
                "limit": MAX_TOTAL_RELATIONSHIPS,
            }
        )
    return {
        "mode": settings.mode,
        "limits": {
            "max_vertices": MAX_TOTAL_VERTICES,
            "max_relationships": MAX_TOTAL_RELATIONSHIPS,
        },
        "totals": {
            "vertices": total_vertices,
            "relationships": total_relationships,
        },
        "by_vertex_type": sorted(
            by_vertex_type.values(),
            key=lambda item: (
                item["model_name"],
                item["vertex_type_name"],
                item["vertex_type_id"],
            ),
        ),
        "by_relationship_type": sorted(
            by_relationship_type.values(),
            key=lambda item: (
                item["model_name"],
                item["relationship_type_name"],
                item["relationship_type_id"],
            ),
        ),
        "per_ontology": per_ontology,
        "exceeds": bool(exceeded),
        "exceeded": exceeded,
    }


def _validate_operation_limits(stats: dict) -> None:
    if not stats.get("exceeds"):
        return
    parts = []
    for item in stats.get("exceeded", []):
        label = "вершин" if item["kind"] == "vertices" else "связей"
        parts.append(f"{label} {item['count']} > {item['limit']}")
    raise ValidationError(
        {
            "detail": (
                "Превышен лимит элементов операции: "
                + ", ".join(parts)
                + ". Сузьте набор типов вершин/связей в настройках модели "
                "или выберите меньше онтологий."
            )
        }
    )


def _validate_ontology_ids(ontology_ids) -> list[uuid.UUID]:
    if not isinstance(ontology_ids, list) or len(ontology_ids) < 2:
        raise ValidationError({"ontology_ids": "Нужно выбрать минимум две онтологии"})
    parsed: list[uuid.UUID] = []
    seen: set[uuid.UUID] = set()
    for item in ontology_ids:
        if not isinstance(item, str) or not item.strip():
            raise ValidationError(
                {"ontology_ids": "Идентификатор онтологии должен быть строкой"}
            )
        value = _parse_uuid(item.strip(), "ontology_ids")
        if value in seen:
            raise ValidationError({"ontology_ids": "Онтологии не должны повторяться"})
        seen.add(value)
        parsed.append(value)
    return parsed


def _validate_min_score(min_score) -> float | None:
    if min_score is None:
        return None
    if isinstance(min_score, bool) or not isinstance(min_score, (int, float)):
        raise ValidationError(
            {"min_score": "Порог схожести должен быть числом от 0 до 1"}
        )
    value = float(min_score)
    if not math.isfinite(value) or value < 0 or value > 1:
        raise ValidationError(
            {"min_score": "Порог схожести должен быть числом от 0 до 1"}
        )
    return value


async def _prepare_operation(
    ontology_model_name: str,
    ontology_ids,
    *,
    user_id: int | None,
    property_selection=None,
    min_score=None,
):
    from at_ontology_union.apps.union.graph_loader import load_loaded_ontology
    from at_ontology_union.apps.union.merge import run_union
    from at_ontology_similarity import SimilarityLimitExceeded

    parsed_ids = _validate_ontology_ids(ontology_ids)
    validated_min_score = _validate_min_score(min_score)
    model = await _get_model_by_name(ontology_model_name)
    settings = await get_effective_model_settings(model.name)
    stats = await get_selection_stats(
        model.name, [str(value) for value in parsed_ids], user_id=user_id
    )
    _validate_operation_limits(stats)
    validated_selection = await validate_property_selection(property_selection, settings)
    loaded = []
    for ontology_id in parsed_ids:
        loaded.append(
            await load_loaded_ontology(
                str(ontology_id),
                model.name,
                settings,
                user_id=user_id,
                property_selection=validated_selection,
            )
        )
    try:
        result = run_union(loaded, settings, min_score=validated_min_score)
    except SimilarityLimitExceeded as exc:
        raise ValidationError({"detail": str(exc)}) from exc
    return result, loaded, settings


async def run_preview_operation(
    ontology_model_name: str,
    ontology_ids,
    *,
    user_id: int | None,
    property_selection=None,
    min_score=None,
):
    result, _loaded, _settings = await _prepare_operation(
        ontology_model_name,
        ontology_ids,
        user_id=user_id,
        property_selection=property_selection,
        min_score=min_score,
    )
    return result


async def save_operation_result(
    ontology_model_name: str,
    ontology_ids,
    *,
    name: str,
    label: str | None = None,
    description: str | None = None,
    is_public: bool | None = None,
    user_id: int | None,
    property_selection=None,
    min_score=None,
) -> dict:
    from at_ontology_union.apps.union.db_saver import save_result_as_ontology_sync

    if not isinstance(name, str) or not name.strip():
        raise ValidationError({"name": "Название онтологии обязательно"})
    clean_name = name.strip()
    if await Ontology.objects.filter(name=clean_name).aexists():
        raise ValidationError({"name": "Онтология с таким именем уже существует"})
    if is_public is None:
        is_public = user_id is None
    if not isinstance(is_public, bool):
        raise ValidationError({"is_public": "Ожидается логическое значение"})
    if not is_public and user_id is None:
        raise NotAuthenticated("Требуется авторизация для создания личной онтологии")
    result, loaded, _settings = await _prepare_operation(
        ontology_model_name,
        ontology_ids,
        user_id=user_id,
        property_selection=property_selection,
        min_score=min_score,
    )
    ontology = await sync_to_async(
        save_result_as_ontology_sync, thread_sensitive=True
    )(
        result,
        loaded,
        name=clean_name,
        label=label,
        description=description,
        is_public=is_public,
        user_id=user_id,
    )
    saved = await Ontology.objects.filter(pk=ontology.pk).afirst()
    return await _serialize_ontology(saved, detail=True)
