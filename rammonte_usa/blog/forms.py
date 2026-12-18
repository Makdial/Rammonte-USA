from django import forms

from .models import Article, Category, Comment, Subscriber
from .sanitize import sanitize_html


class ArticleForm(forms.ModelForm):
    """Dashboard article form. The body is rich HTML from the editor
    toolbar; it is sanitized here so stored content is always safe."""

    tags_text = forms.CharField(
        required=False,
        label="Tags",
        help_text="Separate tags with commas.",
        widget=forms.TextInput(attrs={"placeholder": "Quran, prayer, Ramadan"}),
    )
    publish_at = forms.DateTimeField(
        required=False,
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}),
        help_text="Leave empty to publish immediately. A future date schedules the article.",
    )

    class Meta:
        model = Article
        fields = [
            "title", "subtitle", "slug", "author", "category", "language",
            "excerpt", "content", "status", "publish_at", "featured",
            "allow_comments", "references", "seo_title", "meta_description",
            "focus_keywords", "canonical_url",
        ]
        widgets = {
            "content": forms.Textarea(attrs={"rows": 18, "id": "articleEditor", "dir": "auto"}),
            "excerpt": forms.Textarea(attrs={"rows": 3}),
            "references": forms.Textarea(attrs={"rows": 4}),
            "meta_description": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["tags_text"].initial = ", ".join(
                self.instance.tags.values_list("name", flat=True)
            )

    def clean_content(self):
        return sanitize_html(self.cleaned_data.get("content") or "")


class CategoryForm(forms.ModelForm):
    class Meta:
        model = Category
        fields = [
            "name", "slug", "description", "color", "icon", "order",
            "seo_title", "meta_description",
        ]


class CommentForm(forms.ModelForm):
    class Meta:
        model = Comment
        fields = ["body"]
        widgets = {"body": forms.Textarea(attrs={"rows": 3, "maxlength": 1000})}


class NewsletterForm(forms.ModelForm):
    class Meta:
        model = Subscriber
        fields = ["email"]
        widgets = {"email": forms.EmailInput(attrs={"placeholder": "you@example.com", "required": True})}
