from django import forms

from .models import ExpertReview


class BankViewSelect(forms.NullBooleanSelect):
    def __init__(self, attrs=None):
        super().__init__(attrs)
        self.choices = [("unknown", "Позиции банка в сводке нет"), ("true", "Да"), ("false", "Нет")]


class ExpertReviewForm(forms.ModelForm):
    class Meta:
        model = ExpertReview
        fields = [
            "facts_correct",
            "relevant",
            "actionable",
            "bank_view_correct",
            "score",
            "comment",
        ]
        widgets = {
            "bank_view_correct": BankViewSelect(),
            "score": forms.RadioSelect(choices=[(n, str(n)) for n in range(1, 6)]),
            "comment": forms.Textarea(attrs={"rows": 4}),
        }
