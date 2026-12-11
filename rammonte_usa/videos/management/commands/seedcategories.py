"""Bring back the default Fazakkir categories if any were deleted.

Run ``python manage.py seedcategories`` on the server. Missing defaults are
recreated in their published order; existing categories — including any an
administrator created — and their video assignments are left untouched.
"""

from django.core.management.base import BaseCommand

from videos.models import Category


class Command(BaseCommand):
    help = (
        "Restore any missing default Fazakkir categories (Mawlid, UR, Eveil, "
        "Nafar Ndund, Unicite de Dieu, Yawmoul Mourchid, Conferences, "
        "Extraits < 30 mns) without touching custom categories."
    )

    def handle(self, *args, **options):
        created, existing = Category.seed_defaults()
        self.stdout.write(
            self.style.SUCCESS(
                f"Restored {created} default categories; "
                f"{existing} already present."
            )
        )
