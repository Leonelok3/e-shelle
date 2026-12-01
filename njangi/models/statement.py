from django.conf import settings
from django.db import models


class SessionStatement(models.Model):
    session = models.ForeignKey("njangi.Session", on_delete=models.CASCADE, related_name="statements")
    membership = models.ForeignKey("njangi.Membership", on_delete=models.CASCADE, related_name="session_statements")
    rows = models.JSONField(default=list)
    contributed_balance = models.PositiveBigIntegerField(null=True)
    published_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-published_at", "-pk"]
        constraints = [
            models.UniqueConstraint(fields=["session", "membership"], name="njangi_unique_session_statement"),
        ]


class StatementReview(models.Model):
    statement = models.ForeignKey(SessionStatement, on_delete=models.CASCADE, related_name="reviews")
    line_key = models.CharField(max_length=40)
    question = models.TextField(max_length=1500)
    response = models.TextField(max_length=2000, blank=True)
    answered_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    answered_at = models.DateTimeField(null=True, blank=True)

    @property
    def line(self):
        return next((row for row in self.statement.rows if row["key"] == self.line_key), {})

    class Meta:
        ordering = ["answered_at", "created_at"]
        constraints = [
            models.UniqueConstraint(fields=["statement", "line_key"], name="njangi_unique_line_review"),
        ]
