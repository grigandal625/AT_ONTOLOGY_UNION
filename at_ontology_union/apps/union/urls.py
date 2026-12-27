from django.urls import path

from at_ontology_union.apps.union.views import OntologyModelViewSet
from at_ontology_union.apps.union.views import OntologyViewSet
from at_ontology_union.apps.union.views import OperationsViewSet
from at_ontology_union.apps.union.views import UnionModelSettingsViewSet
from at_ontology_union.apps.union.views import VertexTypePropertiesView
from at_ontology_union.utils.routers import DefaultRouter
from at_ontology_union.utils.routers import SimpleRouter

router = DefaultRouter()
router.register(r"model-settings", UnionModelSettingsViewSet, basename="model-settings")
router.register(r"ontology-models", OntologyModelViewSet, basename="ontology-models")
router.register(r"ontologies", OntologyViewSet, basename="ontologies")

operations_router = SimpleRouter()
operations_router.register(r"", OperationsViewSet, basename="operations")

urlpatterns = [
    path(
        "ontology-models/<uuid:model_id>/vertex-types/<uuid:type_id>/properties/",
        VertexTypePropertiesView.as_view(),
        name="vertex-type-properties",
    ),
    *operations_router.urls,
    *router.urls,
]
