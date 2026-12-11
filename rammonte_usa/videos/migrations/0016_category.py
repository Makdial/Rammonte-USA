# Category model, Video.categories, and the default categories used on
# https://fazakkirdmwm.com (in the same order as that site's filter bar).
from django.db import migrations, models


# (name, slug) in display order, matching fazakkirdmwm.com exactly.
DEFAULT_CATEGORIES = [
    ("Mawlid", "mawlid"),
    ("UR", "ur"),
    ("Eveil", "eveil"),
    ("Nafar Ndund", "nafar-ndund"),
    ("Unicite de Dieu", "unicite-de-dieu"),
    ("Yawmoul Mourchid", "yawmoul-mourchid"),
    ("Conferences", "conferences"),
    ("Extraits < 30 mns", "extraits-30-mns"),
]


def forwards(apps, schema_editor):
    Category = apps.get_model("videos", "Category")
    for order, (name, slug) in enumerate(DEFAULT_CATEGORIES, start=1):
        Category.objects.update_or_create(
            slug=slug,
            defaults={"name": name, "order": order, "description": ""},
        )


def backwards(apps, schema_editor):
    Category = apps.get_model("videos", "Category")
    Category.objects.filter(
        slug__in=[slug for _name, slug in DEFAULT_CATEGORIES]
    ).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("videos", "0015_video_youtube_url_video_zoom_url"),
    ]

    operations = [
        migrations.CreateModel(
            name="Category",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("name", models.CharField(max_length=100, unique=True, verbose_name="Category name")),
                ("slug", models.SlugField(max_length=100, unique=True, help_text="URL-friendly identifier")),
                ("description", models.TextField(blank=True, verbose_name="Description")),
                ("order", models.PositiveIntegerField(default=0, help_text="Lower numbers appear first")),
            ],
            options={
                "ordering": ["order", "name"],
                "verbose_name": "Category",
                "verbose_name_plural": "Categories",
            },
        ),
        migrations.AddField(
            model_name="video",
            name="categories",
            field=models.ManyToManyField(
                blank=True,
                help_text="Select one or more categories for this video.",
                related_name="videos",
                to="videos.Category",
            ),
        ),
        migrations.RunPython(forwards, backwards),
    ]
