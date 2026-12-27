import uuid

from django.db import models
from django.utils.translation import gettext_lazy as _


class UnionModelSettings(models.Model):
    id = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False, verbose_name=_("id")
    )
    ontology_model_name = models.CharField(
        max_length=255, unique=True, verbose_name=_("ontology_model_name")
    )
    vertex_type_ids = models.JSONField(default=list, verbose_name=_("vertex_type_ids"))
    relationship_type_ids = models.JSONField(
        default=list, verbose_name=_("relationship_type_ids")
    )
    hierarchy_relationship_type_id = models.UUIDField(
        null=True, blank=True, verbose_name=_("hierarchy_relationship_type_id")
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name=_("created_at"))
    updated_at = models.DateTimeField(auto_now=True, verbose_name=_("updated_at"))

    class Meta:
        verbose_name = _("union_model_settings")
        verbose_name_plural = _("union_model_settings")
        ordering = ["ontology_model_name"]

    def __str__(self):
        return self.ontology_model_name
