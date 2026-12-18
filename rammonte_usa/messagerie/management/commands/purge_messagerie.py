"""Erase Messagerie messages older than two weeks (run daily via cron)."""

from django.core.management.base import BaseCommand

from messagerie.models import RETENTION_DAYS, Thread


class Command(BaseCommand):
    help = f"Delete Messagerie messages older than {RETENTION_DAYS} days and emptied threads."

    def handle(self, *args, **options):
        messages_deleted, threads_deleted = Thread.purge_old()
        self.stdout.write(
            f"Purged {messages_deleted} message(s) and {threads_deleted} empty thread(s)."
        )
