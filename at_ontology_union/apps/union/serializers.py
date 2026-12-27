from adrf import fields
from adrf import serializers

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
