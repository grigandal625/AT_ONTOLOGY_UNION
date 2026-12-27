from adrf import fields
from adrf import serializers
from rest_framework import serializers as drf_serializers

from at_ontology_union.apps.union import service
from at_ontology_union.apps.union.models import UnionModelSettings


class AsyncUUIDField(fields.UUIDField):
    async def ato_internal_value(self, data):
        return self.to_internal_value(data)

    async def ato_representation(self, value):
        return self.to_representation(value)


class UnionModelSettingsSerializer(serializers.ModelSerializer):
    id = AsyncUUIDField(read_only=True)
    ontology_model_name = fields.CharField(max_length=255)
    vertex_type_ids = fields.JSONField(required=False)
    relationship_type_ids = fields.JSONField(required=False)
    hierarchy_relationship_type_id = fields.CharField(
        required=False, allow_null=True, allow_blank=True
    )
    vertex_types = fields.JSONField(read_only=True)
    relationship_types = fields.JSONField(read_only=True)
    hierarchy_relationship_type = fields.JSONField(read_only=True, allow_null=True)
    created_at = fields.DateTimeField(read_only=True)
    updated_at = fields.DateTimeField(read_only=True)

    class Meta:
        model = UnionModelSettings
        fields = (
            "id",
            "ontology_model_name",
            "vertex_type_ids",
            "relationship_type_ids",
            "hierarchy_relationship_type_id",
            "vertex_types",
            "relationship_types",
            "hierarchy_relationship_type",
            "created_at",
            "updated_at",
        )

    async def acreate(self, validated_data):
        result = await service.create_model_setting(dict(validated_data))
        return await UnionModelSettings.objects.aget(pk=result["id"])

    async def aupdate(self, instance, validated_data):
        result = await service.update_model_setting(
            str(instance.pk), dict(validated_data)
        )
        return await UnionModelSettings.objects.aget(pk=result["id"])

    async def ato_representation(self, instance):
        return await service.serialize_model_setting(instance)


class OntologyModelBriefSerializer(serializers.Serializer):
    id = AsyncUUIDField(read_only=True)
    name = fields.CharField(read_only=True)
    label = fields.CharField(read_only=True, allow_null=True)
    description = fields.CharField(read_only=True, allow_null=True)
    compatible = fields.BooleanField(read_only=True)


class OntologyBriefSerializer(serializers.Serializer):
    id = AsyncUUIDField(read_only=True)
    name = fields.CharField(read_only=True)
    label = fields.CharField(read_only=True, allow_null=True)
    description = fields.CharField(read_only=True, allow_null=True)
    is_public = fields.BooleanField(read_only=True)
    imports = fields.JSONField(read_only=True)
    vertices_count = fields.IntegerField(read_only=True, required=False)
    relationships_count = fields.IntegerField(read_only=True, required=False)


class VertexTypePropertyBriefSerializer(drf_serializers.Serializer):
    id = drf_serializers.CharField()
    name = drf_serializers.CharField()
    label = drf_serializers.CharField(
        required=False, allow_null=True, allow_blank=True
    )
    model_name = drf_serializers.CharField()


class PropertySelectionItemSerializer(drf_serializers.Serializer):
    vertex_type_id = drf_serializers.CharField()
    property_definition_ids = drf_serializers.ListField(
        child=drf_serializers.CharField(),
        required=False,
        allow_empty=True,
    )


class SelectionStatsRequestSerializer(drf_serializers.Serializer):
    ontology_model_name = drf_serializers.CharField()
    ontology_ids = drf_serializers.ListField(
        child=drf_serializers.CharField(),
        required=False,
        allow_empty=True,
    )


class SelectionLimitsSerializer(drf_serializers.Serializer):
    max_vertices = drf_serializers.IntegerField()
    max_relationships = drf_serializers.IntegerField()


class SelectionTotalsSerializer(drf_serializers.Serializer):
    vertices = drf_serializers.IntegerField()
    relationships = drf_serializers.IntegerField()


class SelectionVertexTypeCountSerializer(drf_serializers.Serializer):
    vertex_type_id = drf_serializers.CharField()
    vertex_type_name = drf_serializers.CharField()
    model_name = drf_serializers.CharField()
    count = drf_serializers.IntegerField()


class SelectionRelationshipTypeCountSerializer(drf_serializers.Serializer):
    relationship_type_id = drf_serializers.CharField()
    relationship_type_name = drf_serializers.CharField()
    model_name = drf_serializers.CharField()
    count = drf_serializers.IntegerField()


class SelectionOntologyStatsSerializer(drf_serializers.Serializer):
    ontology_id = drf_serializers.CharField()
    ontology_name = drf_serializers.CharField()
    vertices = drf_serializers.IntegerField()
    relationships = drf_serializers.IntegerField()


class SelectionLimitExceededSerializer(drf_serializers.Serializer):
    kind = drf_serializers.CharField()
    count = drf_serializers.IntegerField()
    limit = drf_serializers.IntegerField()


class SelectionStatsResponseSerializer(drf_serializers.Serializer):
    mode = drf_serializers.CharField()
    limits = SelectionLimitsSerializer()
    totals = SelectionTotalsSerializer()
    by_vertex_type = SelectionVertexTypeCountSerializer(many=True)
    by_relationship_type = SelectionRelationshipTypeCountSerializer(many=True)
    per_ontology = SelectionOntologyStatsSerializer(many=True)
    exceeds = drf_serializers.BooleanField()
    exceeded = SelectionLimitExceededSerializer(many=True)


class OperationSourceSerializer(drf_serializers.Serializer):
    ontology_id = drf_serializers.CharField()
    entity_id = drf_serializers.CharField()


class OperationVertexSerializer(drf_serializers.Serializer):
    id = drf_serializers.CharField()
    name = drf_serializers.CharField()
    label = drf_serializers.CharField(
        required=False, allow_null=True, allow_blank=True
    )
    vertex_type_id = drf_serializers.CharField()
    vertex_type_name = drf_serializers.CharField()
    similarity = drf_serializers.FloatField()
    sources = OperationSourceSerializer(many=True)


class OperationEdgeSerializer(drf_serializers.Serializer):
    id = drf_serializers.CharField()
    source_id = drf_serializers.CharField()
    target_id = drf_serializers.CharField()
    relationship_type_id = drf_serializers.CharField()
    relationship_type_name = drf_serializers.CharField()
    name = drf_serializers.CharField(allow_null=True, allow_blank=True)
    label = drf_serializers.CharField(allow_null=True, allow_blank=True)
    sources = OperationSourceSerializer(many=True)


class OperationMatchSerializer(drf_serializers.Serializer):
    vertex_a_id = drf_serializers.CharField()
    vertex_b_id = drf_serializers.CharField()
    vertex_a_label = drf_serializers.CharField(allow_null=True, allow_blank=True)
    vertex_b_label = drf_serializers.CharField(allow_null=True, allow_blank=True)
    score = drf_serializers.FloatField()
    initial_score = drf_serializers.FloatField()
    kind = drf_serializers.CharField()


class OperationResultSerializer(drf_serializers.Serializer):
    operation = drf_serializers.CharField()
    mode = drf_serializers.CharField()
    hierarchy_relationship_type_id = drf_serializers.CharField(
        allow_null=True
    )
    hierarchy_relationship_type_name = drf_serializers.CharField(
        required=False, allow_null=True, allow_blank=True
    )
    vertices = OperationVertexSerializer(many=True)
    edges = OperationEdgeSerializer(many=True)
    matches = OperationMatchSerializer(many=True)
    tree = drf_serializers.JSONField(allow_null=True)
    stats = drf_serializers.JSONField()
    warnings = drf_serializers.ListField(
        child=drf_serializers.CharField(), allow_empty=True
    )


class PreviewOperationRequestSerializer(drf_serializers.Serializer):
    ontology_model_name = drf_serializers.CharField()
    ontology_ids = drf_serializers.ListField(
        child=drf_serializers.CharField(),
        allow_empty=True,
    )
    property_selection = PropertySelectionItemSerializer(
        many=True, required=False
    )
    min_score = drf_serializers.FloatField(required=False, allow_null=True)


class SaveOperationRequestSerializer(PreviewOperationRequestSerializer):
    name = drf_serializers.CharField()
    label = drf_serializers.CharField(
        required=False, allow_null=True, allow_blank=True
    )
    description = drf_serializers.CharField(
        required=False, allow_null=True, allow_blank=True
    )
    is_public = drf_serializers.BooleanField(required=False, allow_null=True)


class SavedOntologySerializer(drf_serializers.Serializer):
    id = drf_serializers.CharField()
    name = drf_serializers.CharField()
    label = drf_serializers.CharField(
        required=False, allow_null=True, allow_blank=True
    )
    description = drf_serializers.CharField(
        required=False, allow_null=True, allow_blank=True
    )
    is_public = drf_serializers.BooleanField()
    imports = drf_serializers.JSONField()
    vertices_count = drf_serializers.IntegerField()
    relationships_count = drf_serializers.IntegerField()
