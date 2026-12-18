"""Generate article translations for everything already published.

    python manage.py translate_articles            # missing languages only
    python manage.py translate_articles --force    # regenerate all

New edits and publishes translate automatically in the background; this
command backfills articles that were published before that existed.
"""

from django.core.management.base import BaseCommand

from blog.models import Article
from blog.translate import translate_article, translations_enabled


class Command(BaseCommand):
    help = "Translate published blog articles into the site's other languages."

    def add_arguments(self, parser):
        parser.add_argument("--force", action="store_true", help="Regenerate existing translations too.")

    def handle(self, *args, **options):
        if not translations_enabled():
            self.stderr.write("OPENAI_API_KEY is not set, so articles cannot be translated.")
            return
        articles = Article.live().order_by("created_at")
        done = 0
        for article in articles:
            count = translate_article(article, force=options["force"])
            done += count
            self.stdout.write(f"Article {article.pk} ({article.title[:40]}): {count} language(s).")
        self.stdout.write(self.style.SUCCESS(f"Generated/updated {done} translation(s)."))
