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


class MonthlyGoalForm(forms.ModelForm):
    month = forms.DateField(widget=forms.HiddenInput, input_formats=["%Y-%m-%d"])
    target = forms.IntegerField(min_value=1, max_value=100, label=gettext_lazy("Nombre à atteindre"))

    class Meta:
        model = MonthlyGoal
        fields = ("activity", "target")
        labels = {"activity": gettext_lazy("Activité à suivre")}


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
    goals = MonthlyGoal.objects.filter(user=user)
    current = goals.filter(month=month).first()
    history = list(goals.filter(month__lt=month).order_by("-month")[:6])
    previous_goal = current or next(iter(history), None)
    initial = {
        "month": month,
        "activity": previous_goal.activity if previous_goal else MonthlyGoal.Activity.LESSONS,
        "target": previous_goal.target if previous_goal else 4,
    }

    form = MonthlyGoalForm(initial=initial)
    status = 200
    if request.method == "POST":
        form = MonthlyGoalForm(request.POST, initial=initial)
        if form.is_valid():
            if form.cleaned_data["month"] == month:
                MonthlyGoal.objects.update_or_create(
                    user=user,
                    month=month,
                    defaults={"activity": form.cleaned_data["activity"], "target": form.cleaned_data["target"]},
                )
                return redirect("dashboard:monthly_goal")
            form = MonthlyGoalForm({**form.cleaned_data, "month": month}, initial=initial)
            form.add_error(None, _("Un nouveau mois a commencé. Vérifiez votre objectif avant de l’enregistrer."))
            status = 409

    totals = _monthly_totals(user, ([current] if current else []) + history, now)

    def result(goal):
        total = totals.get((goal.activity, goal.month), 0)
        return {"goal": goal, "total": total, "progress": min(total, goal.target), "reached": total >= goal.target}

    return render(request, "dashboard/monthly_goal.html", {
        "workspace_active": "mon-mois",
        "month": month,
        "form": form,
        "current": result(current) if current else None,
        "history": [result(goal) for goal in history],
    }, status=status)
