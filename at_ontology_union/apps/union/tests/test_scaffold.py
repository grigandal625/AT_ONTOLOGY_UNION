from django.test import SimpleTestCase

from at_ontology_union.base_server.db_router import DBRouter


def model(app_label):
    return type("Model", (), {"_meta": type("Meta", (), {"app_label": app_label})()})()


class DBRouterTests(SimpleTestCase):
    def test_db_routing_and_migrate_rules(self):
        router = DBRouter()
        assert router.db_for_read(model("ontology")) == "ontology"
        assert router.db_for_write(model("ontology_model")) == "ontology"
        assert router.db_for_read(model("union")) == "default"
        assert router.db_for_read(model("auth")) == "default"
        assert router.allow_migrate("ontology", "ontology") is True
        assert router.allow_migrate("default", "ontology") is False
        assert router.allow_migrate("default", "union") is True
        assert router.allow_migrate("ontology", "union") is False
        assert router.allow_migrate("default", "auth") is True
