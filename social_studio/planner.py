from collections import defaultdict
from datetime import date, datetime, time, timedelta

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count
from django.db.models.functions import Coalesce
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from business.models import BusinessProfile

from .models import Channel, EditorialBrief, SocialPost, Stage


def calendar_range(mode, selected):
    step = timedelta(days=7)
    if mode == "mois":
        first = selected.replace(day=1)
        following = (first + timedelta(days=32)).replace(day=1)
        start = first - timedelta(days=first.weekday())
        end = following + timedelta(days=(-following.weekday()) % 7)
        return start, end, first - timedelta(days=1), following
    start = selected - timedelta(days=selected.weekday())
    return start, start + step, start - step, start + step


def calendar_context(posts, mode, selected):
    start, end, previous, following = calendar_range(mode, selected)
    after = timezone.make_aware(datetime.combine(start, time.min))
    before = timezone.make_aware(datetime.combine(end, time.min))
    dated = posts.annotate(
        calendar_at=Coalesce("facebook_draft__published__published_at", "published_at", "scheduled_at"),
    ).filter(calendar_at__gte=after, calendar_at__lt=before).order_by("calendar_at", "pk")
    by_day = defaultdict(list)
    for post in dated:
        by_day[timezone.localtime(post.calendar_at).date()].append(post)
    has_calendar_posts = bool(by_day)
    today = timezone.localdate()
    days = []
    for offset in range((end - start).days):
        day = start + timedelta(days=offset)
        entries = by_day[day]
        days.append({
            "date": day, "is_today": day == today, "outside": mode == "mois" and selected.month != day.month,
            "posts": entries,
        })
    return {
        "days": days, "start": start, "end": end - timedelta(days=1), "previous": previous,
        "following": following, "has_calendar_posts": has_calendar_posts,
    }


@login_required
@require_safe
@never_cache
def index(request):
    mode = request.GET.get("vue", "tableau")
    if mode not in ("tableau", "semaine", "mois"):
        mode = "tableau"
    today = timezone.localdate()
    try:
        selected = date.fromisoformat(request.GET.get("date", ""))
        if not 2 <= selected.year <= 9998:
            selected = today
    except ValueError:
        selected = today

    posts = SocialPost.objects.for_owner(request.user).with_stage().select_related("brief")
    channel = request.GET.get("canal", "")
    if channel in Channel.values:
        posts = posts.filter(channel=channel)
    else:
        channel = ""
    businesses = BusinessProfile.objects.filter(owner=request.user).order_by("name")
    business_id = request.GET.get("fiche", "")
    if business_id.isascii() and business_id.isdecimal() and len(business_id) <= 18 and businesses.filter(pk=int(business_id)).exists():
        business_id = int(business_id)
        posts = posts.filter(brief__business_id=business_id)
    else:
        business_id = None
    counts = dict(posts.order_by().values_list("display_stage").annotate(total=Count("pk")))
    stage_filter = request.GET.get("etat", "")
    if stage_filter not in Stage.values:
        stage_filter = ""
    context = {
        "mode": mode, "selected": selected, "today": today, "channels": Channel.choices, "channel": channel,
        "stage_filter": stage_filter,
        "businesses": businesses, "business_id": business_id,
        "summary": [(label, counts.get(stage, 0)) for stage, label in Stage.choices],
        "last_briefs": EditorialBrief.objects.filter(owner=request.user)[:4],
    }
    if mode == "tableau":
        context["columns"] = [
            {
                "key": stage, "label": label, "total": counts.get(stage, 0),
                "posts": Paginator(posts.filter(display_stage=stage), 20).get_page(request.GET.get("page") if stage_filter else 1),
            }
            for stage, label in Stage.choices if not stage_filter or stage_filter == stage
        ]
    else:
        context.update(calendar_context(posts, mode, selected))
    return render(request, "social_studio/planner.html", context)
