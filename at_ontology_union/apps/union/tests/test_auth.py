from unittest.mock import AsyncMock
from unittest.mock import patch

from asgiref.sync import async_to_sync
from django.test import SimpleTestCase
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.request import Request
from rest_framework.test import APIRequestFactory

from at_ontology_union.apps.union import auth
from at_ontology_union.apps.union.exceptions import ServiceUnavailable


class AuthTests(SimpleTestCase):
    def test_authenticate_credentials_returns_user(self):
        component = object()
        user_data = {"id": 42, "username": "test", "is_superuser": True}
        with patch.object(
            auth, "get_component_from_request", return_value=component
        ), patch.object(
            auth, "verify_token_with_component", new=AsyncMock(return_value=42)
        ), patch.object(
            auth,
            "get_user_data_with_component",
            new=AsyncMock(return_value=user_data),
        ):
            authenticator = auth.ATTokenAuthentication()
            authenticator.request = APIRequestFactory().get("/")
            user, key = async_to_sync(authenticator.aauthenticate_credentials)("tok")
        assert user.pk == 42
        assert user.username == "test"
        assert user.is_superuser is True
        assert key == "tok"

    def test_invalid_token_raises_authentication_failed(self):
        with patch.object(
            auth, "get_component_from_request", return_value=object()
        ), patch.object(
            auth,
            "verify_token_with_component",
            new=AsyncMock(side_effect=AuthenticationFailed("bad")),
        ):
            authenticator = auth.ATTokenAuthentication()
            authenticator.request = APIRequestFactory().get("/")
            try:
                async_to_sync(authenticator.aauthenticate_credentials)("tok")
            except AuthenticationFailed:
                pass
            else:
                raise AssertionError("AuthenticationFailed was not raised")

    def test_service_unavailable_is_503(self):
        request = APIRequestFactory().get("/")
        try:
            auth.get_component_from_request(request)
        except ServiceUnavailable as exc:
            assert exc.status_code == 503
        else:
            raise AssertionError("ServiceUnavailable was not raised")

    def test_no_authorization_header_is_anonymous(self):
        request = Request(APIRequestFactory().get("/"))
        assert auth.ATTokenAuthentication().authenticate(request) is None
