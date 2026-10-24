"""Строгие контракты между агентами; ссылки проверяет оркестратор."""

from rest_framework import serializers


class StrictSerializer(serializers.Serializer):
    def to_internal_value(self, data):
        if isinstance(data, dict) and set(data) - set(self.fields):
            raise serializers.ValidationError(
                {"non_field_errors": ["Неизвестные поля в ответе агента."]}
            )
        return super().to_internal_value(data)


def identifiers(*, allow_empty=False, required=True):
    return serializers.ListField(
        child=serializers.RegexField(r"^[A-Za-z0-9_-]{1,64}$"),
        allow_empty=allow_empty,
        required=required,
        max_length=20,
    )


class PlannerFocusField(serializers.CharField):
    """Cap only the internal free-text plan; never truncate facts or quotations.

    JSON mode cannot enforce model string lengths. A long plan is safely reduced
    to its prefix without another paid request; identifiers and queries stay strict.
    """

    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        return value[: self.max_length].rstrip()


class Plan(StrictSerializer):
    focus = PlannerFocusField(max_length=1500)
    keywords = serializers.ListField(
        child=serializers.CharField(min_length=3, max_length=120), max_length=3
    )


class Evidence(StrictSerializer):
    source_id = serializers.CharField(max_length=64)
    quote = serializers.CharField(min_length=15, max_length=1000)


class Fact(StrictSerializer):
    id = serializers.RegexField(r"^F[1-9][0-9]{0,2}$")
    statement = serializers.CharField(max_length=1500)
    evidence = Evidence(many=True, allow_empty=False, max_length=5)


class Research(StrictSerializer):
    facts = Fact(many=True, max_length=20)


class Finding(StrictSerializer):
    id = serializers.RegexField(r"^I[1-9][0-9]{0,2}$")
    kind = serializers.ChoiceField(choices=["risk", "opportunity", "neutral"])
    explanation = serializers.CharField(max_length=2000)
    # A company-only finding is valid when the claim is computed from the
    # audited profile (for example payment coverage), without a news fact.
    fact_ids = identifiers(allow_empty=True)
    company_fields = serializers.ListField(
        child=serializers.CharField(max_length=64), allow_empty=False, max_length=20
    )


class Analysis(StrictSerializer):
    findings = Finding(many=True, max_length=2)


class Recommendation(StrictSerializer):
    id = serializers.RegexField(r"^R[1-9][0-9]{0,2}$")
    action = serializers.CharField(max_length=1500)
    rationale = serializers.CharField(max_length=1500)
    finding_ids = identifiers()


class Recommendations(StrictSerializer):
    recommendations = Recommendation(many=True, max_length=2)


class Review(StrictSerializer):
    approved_fact_ids = serializers.ListField(child=serializers.CharField(), max_length=20)
    approved_finding_ids = serializers.ListField(child=serializers.CharField(), max_length=15)
    approved_recommendation_ids = serializers.ListField(
        child=serializers.CharField(), max_length=10
    )
    issues = serializers.ListField(child=serializers.CharField(max_length=1000), max_length=30)


def contract_schema(field):
    """Generate the model's JSON Schema from the same DRF fields used to validate it.

    This prevents prompts and runtime limits (notably the three planner keywords)
    from drifting. Unknown keys are forbidden at every object level.
    """
    if isinstance(field, serializers.Serializer):
        return {
            "type": "object",
            "additionalProperties": False,
            "properties": {key: contract_schema(value) for key, value in field.fields.items()},
            "required": [key for key, value in field.fields.items() if value.required],
        }
    if isinstance(field, (serializers.ListSerializer, serializers.ListField)):
        result = {"type": "array", "items": contract_schema(field.child)}
        if isinstance(field.child, serializers.CharField):
            result["uniqueItems"] = True
        if getattr(field, "max_length", None) is not None:
            result["maxItems"] = field.max_length
        if not field.allow_empty:
            result["minItems"] = 1
        return result
    if isinstance(field, serializers.BooleanField):
        return {"type": "boolean"}
    result = {"type": "string"}
    if isinstance(field, serializers.ChoiceField):
        result["enum"] = list(field.choices)
    for attr, keyword in (("max_length", "maxLength"), ("min_length", "minLength")):
        value = getattr(field, attr, None)
        if value is not None:
            result[keyword] = value
    for validator in field.validators:
        if hasattr(validator, "regex"):
            result["pattern"] = validator.regex.pattern
    return result


NARRATIVE_SECTIONS = (
    "summary",
    "company_assessment",
    "payment_assessment",
    "news_assessment",
    "action_plan",
)


class ReportParagraph(StrictSerializer):
    text = serializers.CharField(min_length=50, max_length=14000)
    references = serializers.ListField(
        child=serializers.CharField(max_length=100),
        allow_empty=False,
        max_length=8,
    )


class Narrative(StrictSerializer):
    summary = ReportParagraph()
    company_assessment = ReportParagraph()
    payment_assessment = ReportParagraph()
    news_assessment = ReportParagraph()
    action_plan = ReportParagraph()


class EditorialReview(StrictSerializer):
    approved_sections = serializers.ListField(
        child=serializers.ChoiceField(choices=NARRATIVE_SECTIONS),
        max_length=5,
    )
    issues = serializers.ListField(child=serializers.CharField(max_length=800), max_length=10)


class GroundedFinding(StrictSerializer):
    """The model selects observations; only backend may write their numbers."""

    id = serializers.RegexField(r"^I[1-9][0-9]{0,2}$")
    kind = serializers.ChoiceField(choices=["risk", "opportunity", "neutral"])
    scope = serializers.ChoiceField(
        choices=["event", "synthesis", "company", "strategy"], required=False
    )
    expert_ids = identifiers(allow_empty=True, required=False)
    bank_relation = serializers.ChoiceField(
        choices=["supported", "context", "not_applicable", "unavailable"], required=False
    )
    bank_view = serializers.CharField(max_length=1200, allow_blank=True, required=False)
    bank_evidence = Evidence(many=True, max_length=3, required=False)
    observations = serializers.ListField(
        child=serializers.CharField(max_length=100),
        allow_empty=True,
        max_length=10,
    )
    client_takeaway = serializers.CharField(min_length=30, max_length=480, required=False)
    inference = serializers.CharField(min_length=50, max_length=3000)
    alternative = serializers.CharField(min_length=25, max_length=1200)
    decision = serializers.CharField(min_length=25, max_length=1200)
    verification = serializers.CharField(min_length=25, max_length=1500)
    fact_ids = identifiers(allow_empty=True)
    company_fields = serializers.ListField(
        child=serializers.CharField(max_length=64),
        allow_empty=True,
        max_length=100,
    )


class GroundedAnalysis(StrictSerializer):
    findings = GroundedFinding(many=True, max_length=23)


class ReasonedCheck(StrictSerializer):
    supported = serializers.BooleanField()
    reason = serializers.CharField(min_length=30, max_length=500)


class FindingAssessment(StrictSerializer):
    id = serializers.RegexField(r"^I[1-9][0-9]{0,2}$")
    evidence = ReasonedCheck()
    inference = ReasonedCheck()
    decision = ReasonedCheck()
    scope = ReasonedCheck()
    distinct = ReasonedCheck()


class GroundedReview(StrictSerializer):
    approved_fact_ids = serializers.ListField(child=serializers.CharField(), max_length=20)
    assessments = FindingAssessment(many=True, max_length=23)
    issues = serializers.ListField(child=serializers.CharField(max_length=1000), max_length=10)


class StrategicFinding(GroundedFinding):
    scope = serializers.ChoiceField(choices=["strategy"])
    expert_ids = identifiers()
    fact_ids = identifiers(allow_empty=True, required=False)
    company_fields = serializers.ListField(
        child=serializers.CharField(max_length=64), allow_empty=True, max_length=100, required=False
    )


class StrategicAnalysis(StrictSerializer):
    findings = StrategicFinding(many=True, max_length=3)
