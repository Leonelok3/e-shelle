from datetime import datetime, time

from django import forms
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Count
from django.db.models.functions import TruncMonth
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from formations.models import Progression
from social_studio.models import SocialPost, Stage

from .models import MonthlyGoal


class MonthlyGoalForm(forms.Form):
    month = forms.DateField(widget=forms.HiddenInput, input_formats=["%Y-%m-%d"])
    activity = forms.ChoiceField(choices=MonthlyGoal.Activity.choices, widget=forms.HiddenInput)
    target = forms.IntegerField(min_value=1, max_value=100, label=gettext_lazy("Nombre à atteindre"))


def _monthly_totals(user, goals, now):
    activity_sources = {
        MonthlyGoal.Activity.LESSONS: (
            Progression.objects.filter(utilisateur=user, completee=True), "date_completion",
        ),
        MonthlyGoal.Activity.PUBLICATIONS: (
            SocialPost.objects.for_owner(user).with_stage().filter(display_stage=Stage.PUBLISHED),
            "display_published_at",
        ),
    }
    totals = {}
    for activity, (queryset, timestamp) in activity_sources.items():
        goal_months = [goal.month for goal in goals if goal.activity == activity]
        if not goal_months:
            continue
        since = timezone.make_aware(datetime.combine(min(goal_months), time.min))
        by_month = (
            queryset.filter(**{f"{timestamp}__gte": since, f"{timestamp}__lte": now})
            .order_by()
            .values(month=TruncMonth(timestamp))
            .annotate(total=Count("pk"))
        )
        totals.update({(activity, row["month"].date()): row["total"] for row in by_month})
    return totals


@login_required
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def monthly_goal(request):
    user = request.user
    if not user.is_active:
        raise PermissionDenied

    now = timezone.now()
    month = timezone.localdate(now).replace(day=1)
    submitted = None
    submitted_activity = None
    status = 200
    if request.method == "POST":
        activity = request.POST.get("activity")
        submitted = MonthlyGoalForm(
            request.POST, auto_id=f"id_{activity}_%s" if activity in MonthlyGoal.Activity.values else "id_%s",
        )
        if submitted.is_valid():
            if submitted.cleaned_data["month"] == month:
                MonthlyGoal.objects.update_or_create(
                    user=user,
                    month=month,
                    activity=activity,
                    defaults={"target": submitted.cleaned_data["target"]},
                )
                return redirect("dashboard:monthly_goal")
            submitted = MonthlyGoalForm(
                {**submitted.cleaned_data, "month": month}, auto_id=submitted.auto_id,
            )
            submitted.add_error(None, _("Un nouveau mois a commencé. Vérifiez votre objectif avant de l’enregistrer."))
            status = 409
        submitted_activity = submitted.cleaned_data.get("activity")

    goals = MonthlyGoal.objects.filter(user=user)
    current_goals = {goal.activity: goal for goal in goals.filter(month=month)}
    previous_goals = goals.filter(month__lt=month)
    history_months = previous_goals.order_by("-month").values("month").distinct()[:6]
    history = list(previous_goals.filter(month__in=history_months).order_by("-month", "activity"))
    totals = _monthly_totals(user, list(current_goals.values()) + history, now)

    def result(goal):
        total = totals.get((goal.activity, goal.month), 0)
        return {"goal": goal, "total": total, "progress": min(total, goal.target), "reached": total >= goal.target}

    cards = []
    for activity in MonthlyGoal.Activity:
        current = current_goals.get(activity)
        latest = current or next((goal for goal in history if goal.activity == activity), None)
        form = submitted if activity == submitted_activity else MonthlyGoalForm(
            auto_id=f"id_{activity}_%s",
            initial={"month": month, "activity": activity, "target": latest.target if latest else 4},
        )
        cards.append({
            "activity": activity,
            "label": activity.label,
            "current": result(current) if current else None,
            "form": form,
        })

    return render(request, "dashboard/monthly_goal.html", {
        "workspace_active": "mon-mois",
        "month": month,
        "cards": cards,
        "activity_errors": submitted.activity.errors if submitted and not submitted_activity else [],
        "history": [result(goal) for goal in history],
    }, status=status)
