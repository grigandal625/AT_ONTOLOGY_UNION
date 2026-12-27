import uuid

from django.db import migrations
from django.db import models


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="UnionModelSettings",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                        verbose_name="id",
                    ),
                ),
                (
                    "ontology_model_name",
                    models.CharField(
                        max_length=255,
                        unique=True,
                        verbose_name="ontology_model_name",
                    ),
                ),
                (
                    "vertex_type_ids",
                    models.JSONField(default=list, verbose_name="vertex_type_ids"),
                ),
                (
                    "relationship_type_ids",
                    models.JSONField(
                        default=list, verbose_name="relationship_type_ids"
                    ),
                ),
                (
                    "hierarchy_relationship_type_id",
                    models.UUIDField(
                        blank=True,
                        null=True,
                        verbose_name="hierarchy_relationship_type_id",
                    ),
                ),
                (
                    "created_at",
                    models.DateTimeField(auto_now_add=True, verbose_name="created_at"),
                ),
                (
                    "updated_at",
                    models.DateTimeField(auto_now=True, verbose_name="updated_at"),
                ),
            ],
            options={
                "verbose_name": "union_model_settings",
                "verbose_name_plural": "union_model_settings",
                "ordering": ["ontology_model_name"],
            },
        ),
    ]
