from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from at_ontology_union.core import startup


class StartupTests(TestCase):
    databases = {"default", "ontology"}

    def test_prepare_environment_is_idempotent(self):
        with patch.object(
            startup, "preload_standard_models", return_value=["loaded-model"]
        ):
            first = startup.prepare_environment()
            second = startup.prepare_environment()
        assert first == {"models": ["loaded-model"]}
        assert second == {"models": ["loaded-model"]}
        users = get_user_model().objects.filter(
            username=startup.DEFAULT_SUPERUSER_USERNAME
        )
        assert users.count() == 1
        assert users.first().is_superuser is True
