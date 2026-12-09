from datetime import timedelta
from functools import wraps

import requests
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.views import redirect_to_login
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import F
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from .creator_ai import CONTENT_FIELDS, generate_piece, generate_series
from .creator_forms import BrandForm, ContentForm, ResultForm, SeriesForm, tr
from .creator_workflow import brand_data, brand_is_current, compare, latest_change, month_start, reserve_attempt
from .models import (
    CreatorBrand, CreatorContent, CreatorMembership, CreatorResult, CreatorSeries, CreatorUsage,
    EditorialBrief, SocialPost, Stage,
)


def studio_access(*, approved=True):
    def decorate(view):
        @never_cache
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if not settings.CREATOR_STUDIO_ENABLED:
                raise Http404
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path())
            membership = CreatorMembership.objects.filter(user=request.user, user__is_active=True).first()
            if approved and (not membership or membership.status != CreatorMembership.Status.APPROVED):
                return render(request, "social_studio/creator/home.html", {"membership": membership}, status=403)
            request.creator = membership
            return view(request, *args, **kwargs)
        return wrapped
    return decorate


def get_brand(request):
    return CreatorBrand.objects.filter(membership=request.creator).first()


def owned_content(request, pk):
    return get_object_or_404(CreatorContent.objects.select_related("series__brief", "draft"), pk=pk,
                             series__brief__owner=request.user)


def active(request):
    return CreatorMembership.objects.select_for_update().filter(
        pk=request.creator.pk, status=CreatorMembership.Status.APPROVED, user__is_active=True,
    ).exists()


def quota_error(request):
    messages.error(request, tr("Le quota de génération est épuisé ou l’accès a changé.",
                               "The generation quota is exhausted or access has changed."))


def generation_error(request):
    messages.error(request, tr("La génération n’a pas fourni de contenu utilisable. Aucun texte généré n’a été enregistré.",
                               "Generation did not return usable content. No generated text was saved."))


def conflict(request):
    messages.error(request, tr("Les données ont changé. Recharge la page et réessaie.",
                               "The data changed. Reload the page and try again."))


def quota_context(membership):
    attempts = CreatorUsage.objects.filter(membership=membership, month=month_start()).values_list("attempts", flat=True).first()
    return {"quota": membership.monthly_quota, "attempts": attempts or 0}


@studio_access(approved=False)
@require_http_methods(["GET", "HEAD", "POST"])
def home(request):
    membership = request.creator
    if request.method == "POST":
        CreatorMembership.objects.get_or_create(user=request.user)
        return redirect("social_studio:creator_home")
    context = {"membership": membership}
    if membership and membership.status == CreatorMembership.Status.APPROVED:
        series = CreatorSeries.objects.filter(brief__owner=request.user).select_related("brief").order_by("-created_at", "-pk")
        context.update(brand=get_brand(request), page=Paginator(series, 12).get_page(request.GET.get("page")),
                       **quota_context(membership))
    return render(request, "social_studio/creator/home.html", context)


@studio_access()
@require_http_methods(["GET", "HEAD", "POST"])
def brand(request):
    profile = get_brand(request)
    if request.method == "POST" and request.POST.get("action") == "delete":
        with transaction.atomic():
            if active(request):
                CreatorBrand.objects.filter(membership=request.creator).delete()
        return redirect("social_studio:creator_home")
    form = BrandForm(request.POST if request.method == "POST" else None, instance=profile)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            if not active(request):
                raise Http404
            CreatorBrand.objects.update_or_create(membership=request.creator, defaults=form.cleaned_data)
        return redirect("social_studio:creator_home")
    return render(request, "social_studio/creator/form.html", {"form": form, "brand_form": True, "has_brand": bool(profile)})


@studio_access()
@require_http_methods(["GET", "HEAD", "POST"])
def new_series(request):
    profile = get_brand(request)
    if not profile:
        return redirect("social_studio:creator_brand")
    change = latest_change(request.creator, profile)
    form = SeriesForm(request.POST if request.method == "POST" else None, brand=profile, coach=tr(*change) if change else None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        if data.get("apply_coach") and (data["channel"], data["format"]) != (profile.channel, profile.format):
            form.add_error("apply_coach", tr("Garde le réseau et le format du profil pour ce test.",
                                           "Keep the profile’s network and format for this test."))
        elif not reserve_attempt(request.creator):
            quota_error(request)
        else:
            payload = {**brand_data(profile), **{key: data[key] for key in ("title", "brief", "minutes", "channel", "format")}}
            if data.get("apply_coach") and change:
                payload["hypothesis_to_test"] = change[profile.language == "en"]
            try:
                connection, ideas = generate_series(profile.language, payload)
            except (ValueError, RuntimeError, requests.RequestException):
                generation_error(request)
            else:
                with transaction.atomic():
                    if active(request) and brand_is_current(profile):
                        brief = EditorialBrief.objects.create(
                            owner=request.user, title=data["title"], message=data["brief"], audience=profile.audience,
                        )
                        series = CreatorSeries.objects.create(
                            brief=brief, connection=connection, language=profile.language,
                            **{key: data[key] for key in ("minutes", "channel", "format", "starts_on")},
                        )
                        CreatorContent.objects.bulk_create([
                            CreatorContent(series=series, format=series.format, **idea) for idea in ideas
                        ])
                        return redirect("social_studio:creator_series", pk=series.pk)
                conflict(request)
    return render(request, "social_studio/creator/form.html", {"form": form})


@studio_access()
@require_safe
def series_detail(request, pk):
    series = get_object_or_404(CreatorSeries.objects.select_related("brief"), pk=pk, brief__owner=request.user)
    contents = {piece.day: piece for piece in series.contents.all()}
    days = [(series.starts_on + timedelta(days=day - 1), contents.get(day)) for day in range(1, 8)]
    return render(request, "social_studio/creator/series.html", {"series": series, "days": days})


def generate_content(request, content, part, revision):
    profile = get_brand(request)
    if not profile:
        messages.error(request, tr("Crée d’abord un profil de marque.", "Create a brand profile first."))
        return
    if not reserve_attempt(request.creator):
        quota_error(request)
        return
    payload = {
        **brand_data(profile), **{key: getattr(content, key) for key in CONTENT_FIELDS},
        "script": content.script, "series_connection": content.series.connection, "brief": content.series.brief.message,
        "channel": content.series.channel, "format": content.format, "series_minutes": content.series.minutes,
    }
    try:
        generated = generate_piece(content.series.language, payload, part)
    except (ValueError, RuntimeError, requests.RequestException):
        generation_error(request)
        return
    updates = generated if part == "hook" else {"script": {**content.script, **generated}}
    with transaction.atomic():
        if active(request) and brand_is_current(profile) and CreatorContent.objects.filter(
            pk=content.pk, revision=revision,
        ).update(**updates, validated=False, revision=F("revision") + 1):
            return
    conflict(request)


@studio_access()
@require_http_methods(["GET", "HEAD", "POST"])
def edit_content(request, pk):
    content = owned_content(request, pk)
    revision = content.revision
    editable = (*CONTENT_FIELDS, "format", "script")
    before = {key: getattr(content, key) for key in editable}
    form = ContentForm(request.POST if request.method == "POST" else None, instance=content)
    result = CreatorResult.objects.filter(content=content).first()
    if request.method == "POST" and form.is_valid():
        action = request.POST.get("action")
        if action not in {"save", "validate", "hook", "scenes", "script"}:
            return HttpResponse(status=400)
        if (action in {"validate", "scenes"} and not content.script) or (action == "script" and content.script):
            return HttpResponse(status=400)
        values = {key: form.cleaned_data[key] for key in (*CONTENT_FIELDS, "format")}
        values["script"] = form.cleaned_data.get("script", {})
        validated = action == "validate" or (before == values and content.validated)
        with transaction.atomic():
            if not active(request) or revision != form.cleaned_data["revision"] or not CreatorContent.objects.filter(
                pk=pk, revision=revision,
            ).update(**values, validated=validated, revision=F("revision") + 1):
                conflict(request)
                return redirect("social_studio:creator_content", pk=pk)
        if action in {"hook", "scenes", "script"}:
            generate_content(request, owned_content(request, pk), action, revision + 1)
        return redirect("social_studio:creator_content", pk=pk)
    return content_page(request, content, form, ResultForm(instance=result), result)


def content_page(request, content, form, result_form, result):
    comparison = compare(result) if result else None
    if comparison:
        comparison["suggestion"] = tr(*comparison["change"])
    return render(request, "social_studio/creator/content.html", {
        "piece": content, "form": form, "result_form": result_form, "result": result, "comparison": comparison,
    })


@studio_access()
@require_POST
def save_result(request, pk):
    content = owned_content(request, pk)
    if not content.script:
        raise Http404
    result = CreatorResult.objects.filter(content=content).first()
    form = ResultForm(request.POST, instance=result)
    if form.is_valid():
        with transaction.atomic():
            if not active(request):
                raise Http404
            CreatorResult.objects.update_or_create(content=content, defaults=form.cleaned_data)
        return redirect("social_studio:creator_content", pk=pk)
    return content_page(request, content, ContentForm(instance=content), form, result)


@studio_access()
@require_POST
@transaction.atomic
def social_draft(request, pk):
    if not active(request):
        raise Http404
    content = owned_content(request, pk)
    if not content.validated:
        raise Http404
    if not content.draft_id:
        brief = EditorialBrief.objects.create(
            owner=request.user, title=content.title, objective=content.objective, call_to_action=content.cta[:160],
        )
        content.draft = SocialPost.objects.create(brief=brief, channel=content.series.channel, stage=Stage.DRAFT,
                                                  body=content.script["caption"] + "\n\n" + content.script["cta"])
        content.save(update_fields=["draft"])
    return redirect("social_studio:post", pk=content.draft_id)


@studio_access()
@require_safe
def export(request, pk):
    content = owned_content(request, pk)
    if not content.validated:
        raise Http404
    script = content.script
    lines = [f"# {content.title}", "", f"{content.series.get_channel_display()} · {content.series.language}",
             "", tr("Objectif", "Objective") + " — " + content.objective, "", tr("Accroche", "Hook") + " — " + content.hook]
    for label, key in [(tr("Script parlé", "Spoken script"), "spoken"), (tr("Légende", "Caption"), "caption"),
                       (tr("Appel à l’action", "Call to action"), "cta"), (tr("Plan de montage", "Editing plan"), "edit")]:
        lines.extend(["", f"## {label}", "", script[key]])
    lines.extend(["", "## " + tr("Découpage chronométré", "Timed shots")])
    offset = 0
    for scene in script["scenes"]:
        end = offset + scene["seconds"]
        lines.extend(["", f"### {offset}–{end} s", "", scene["visual"]])
        if scene["overlay"]:
            lines.append(tr("Écran", "Screen") + " — " + scene["overlay"])
        if scene["prompt"]:
            lines.append("CapCut — " + scene["prompt"])
        offset = end
    response = HttpResponse("\n".join(lines) + "\n", content_type="text/markdown; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="creator-{pk}.md"'
    return response
