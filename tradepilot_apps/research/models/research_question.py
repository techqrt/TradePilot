from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from tradepilot_apps.common.exceptions import BusinessRuleError
from tradepilot_apps.common.models import AgentType, TimestampedModel


class QuestionStatus(models.TextChoices):
    PENDING = "PENDING"
    ANSWERED = "ANSWERED"
    UNANSWERED = "UNANSWERED"
    SKIPPED = "SKIPPED"


class ResearchQuestion(TimestampedModel):
    """A node in a run's question tree: what to find out, which agent asks it, and which fields it targets."""

    question_id = models.BigAutoField(primary_key=True)
    run = models.ForeignKey("research.ResearchRun", on_delete=models.PROTECT, related_name="questions", verbose_name="Run")
    parent = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="children", verbose_name="Parent question"
    )
    text = models.TextField(verbose_name="Question")
    agent_type = models.CharField(max_length=20, choices=AgentType.choices, verbose_name="Agent")
    target_fields = models.ManyToManyField("dictionary.FieldDefinition", blank=True, related_name="research_questions", verbose_name="Target fields")
    status = models.CharField(max_length=10, choices=QuestionStatus.choices, default=QuestionStatus.PENDING, verbose_name="Status")
    answer_confidence = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="Answer confidence")
    sort_order = models.IntegerField(default=0, verbose_name="Sort order")

    class Meta:
        db_table = "research_question"
        ordering = ["run", "sort_order", "question_id"]
        indexes = [models.Index(fields=["run", "sort_order"], name="research_question_run_order")]
        constraints = [
            models.CheckConstraint(
                condition=Q(answer_confidence__isnull=True) | Q(answer_confidence__lte=100),
                name="research_question_confidence_range",
            ),
            models.CheckConstraint(
                condition=Q(parent__isnull=True) | ~Q(parent=models.F("question_id")), name="research_question_not_own_parent"
            ),
        ]

    def __str__(self) -> str:
        return f"Question {self.pk} ({self.agent_type})"

    def check_parent_in_same_run(self) -> None:
        if self.parent_id is not None and self.parent.run_id != self.run_id:
            raise BusinessRuleError("A question's parent must belong to the same run")

    def clean(self) -> None:
        super().clean()
        try:
            self.check_parent_in_same_run()
        except BusinessRuleError as error:
            raise ValidationError({"parent": error.message}) from error

    def save(self, *args, **kwargs) -> None:
        self.check_parent_in_same_run()
        super().save(*args, **kwargs)
