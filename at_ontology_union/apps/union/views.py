from adrf import mixins
from adrf import viewsets
from adrf.views import APIView
from drf_spectacular.utils import extend_schema
from rest_framework.decorators import action
from rest_framework.response import Response

from at_ontology.apps.ontology_model.models import OntologyModel
from at_ontology_union.apps.union import service
from at_ontology_union.apps.union.auth import get_user_id
from at_ontology_union.apps.union.auth import require_superuser
from at_ontology_union.apps.union.models import UnionModelSettings
from at_ontology_union.apps.union.serializers import OntologyBriefSerializer
from at_ontology_union.apps.union.serializers import OntologyModelBriefSerializer
from at_ontology_union.apps.union.serializers import OperationResultSerializer
from at_ontology_union.apps.union.serializers import (
    PreviewOperationRequestSerializer,
)
from at_ontology_union.apps.union.serializers import SavedOntologySerializer
from at_ontology_union.apps.union.serializers import SaveOperationRequestSerializer
from at_ontology_union.apps.union.serializers import SelectionStatsRequestSerializer
from at_ontology_union.apps.union.serializers import SelectionStatsResponseSerializer
from at_ontology_union.apps.union.serializers import UnionModelSettingsSerializer
from at_ontology_union.apps.union.serializers import VertexTypePropertyBriefSerializer
from at_ontology_union.utils.mixins import ComponentMixin

COMPONENT_NAME = "ATOntologyUnion"


def request_user_id(request) -> int | None:
    return get_user_id(request)


class UnionModelSettingsViewSet(viewsets.ModelViewSet, ComponentMixin):
    component_name = COMPONENT_NAME
    queryset = UnionModelSettings.objects.all().order_by("ontology_model_name")
    serializer_class = UnionModelSettingsSerializer
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    async def perform_acreate(self, serializer):
        require_superuser(getattr(self.request, "user", None))
        await serializer.asave()

    async def perform_aupdate(self, serializer):
        require_superuser(getattr(self.request, "user", None))
        await serializer.asave()

    async def perform_adestroy(self, instance):
        require_superuser(getattr(self.request, "user", None))
        await instance.adelete()

    @action(methods=["GET"], detail=False, url_path="defaults")
    async def defaults(self, request):
        return Response(
            await service.get_default_model_settings(
                request.query_params.get("ontology_model_name")
            )
        )

    @action(methods=["GET"], detail=False, url_path="effective")
    async def effective(self, request):
        return Response(
            await service.get_effective_model_settings_data(
                request.query_params.get("ontology_model_name")
            )
        )


class VertexTypePropertiesView(APIView):
    @extend_schema(responses=VertexTypePropertyBriefSerializer(many=True))
    async def get(self, request, model_id, type_id):
        properties = await service.list_model_vertex_type_properties(
            str(model_id), str(type_id)
        )
        return Response(VertexTypePropertyBriefSerializer(properties, many=True).data)


class OntologyModelViewSet(
    viewsets.GenericViewSet, mixins.ListModelMixin, ComponentMixin
):
    component_name = COMPONENT_NAME
    queryset = OntologyModel.objects.all().order_by("name")
    serializer_class = OntologyModelBriefSerializer
    http_method_names = ["get", "head", "options"]

    async def alist(self, request, *args, **kwargs):
        return Response(await service.list_models_data())

    @action(methods=["GET"], detail=True, url_path="vertex-types")
    async def vertex_types(self, request, pk=None):
        return Response(await service.list_model_vertex_types(pk))

    @action(methods=["GET"], detail=True, url_path="relationship-types")
    async def relationship_types(self, request, pk=None):
        return Response(await service.list_model_relationship_types(pk))


class OperationsViewSet(viewsets.GenericViewSet, ComponentMixin):
    component_name = COMPONENT_NAME
    http_method_names = ["post", "head", "options"]
    serializer_class = SelectionStatsRequestSerializer

    @extend_schema(
        request=SelectionStatsRequestSerializer,
        responses=SelectionStatsResponseSerializer,
    )
    @action(
        methods=["POST"],
        detail=False,
        url_path="selection-stats",
        url_name="selection-stats",
    )
    async def selection_stats(self, request):
        serializer = SelectionStatsRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        stats = await service.get_selection_stats(
            data["ontology_model_name"],
            data.get("ontology_ids"),
            user_id=request_user_id(request),
        )
        return Response(SelectionStatsResponseSerializer(stats).data)

    @extend_schema(
        request=PreviewOperationRequestSerializer,
        responses=OperationResultSerializer,
    )
    @action(
        methods=["POST"],
        detail=False,
        url_path="preview",
        url_name="preview",
    )
    async def preview(self, request):
        from at_ontology_union.apps.union.merge import serialize_operation_result

        serializer = PreviewOperationRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        result = await service.run_preview_operation(
            ontology_model_name=data["ontology_model_name"],
            ontology_ids=data["ontology_ids"],
            user_id=request_user_id(request),
            property_selection=data.get("property_selection"),
            min_score=data.get("min_score"),
        )
        return Response(OperationResultSerializer(serialize_operation_result(result)).data)

    @extend_schema(
        request=SaveOperationRequestSerializer,
        responses={201: SavedOntologySerializer},
    )
    @action(
        methods=["POST"],
        detail=False,
        url_path="save",
        url_name="save",
    )
    async def save_result(self, request):
        serializer = SaveOperationRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        created = await service.save_operation_result(
            ontology_model_name=data["ontology_model_name"],
            ontology_ids=data["ontology_ids"],
            name=data["name"],
            label=data.get("label"),
            description=data.get("description"),
            is_public=data.get("is_public"),
            user_id=request_user_id(request),
            property_selection=data.get("property_selection"),
            min_score=data.get("min_score"),
        )
        return Response(SavedOntologySerializer(created).data, status=201)


class OntologyViewSet(
    viewsets.GenericViewSet,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    ComponentMixin,
):
    component_name = COMPONENT_NAME
    serializer_class = OntologyBriefSerializer
    http_method_names = ["get", "head", "options"]

    async def alist(self, request, *args, **kwargs):
        raw_values = request.query_params.getlist("models")
        model_names = [
            name.strip()
            for raw_value in raw_values
            for name in raw_value.split(",")
            if name.strip()
        ] or None
        data = await service.list_ontologies_data(
            request_user_id(request), model_names=model_names
        )
        scope = request.query_params.get("scope")
        if scope == "public":
            data["personal"] = []
        elif scope == "personal":
            data["public"] = []
        return Response(data)

    async def aretrieve(self, request, pk=None):
        return Response(
            await service.get_ontology_detail(str(pk), request_user_id(request))
        )
