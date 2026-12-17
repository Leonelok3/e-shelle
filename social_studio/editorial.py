from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from adgen.models import AdCampaign, FilmEpisode
from adgen.services.film_access import can_use_film
from whatsapp_commerce.offer_tracking import offer_connection

from .channels import CHANNEL_GUIDES, make_draft
from .forms import BriefForm, ChannelsForm, FacebookDraftForm, PostForm, PublishForm
from .models import Channel, EditorialBrief, SocialPost, Stage
from .offers import current_offer, find_offer, offer_warning, photo_urls, tracked_url
from .publishing import mark_published, prepare_facebook_draft


def owned_briefs(request):
    return EditorialBrief.objects.filter(owner=request.user, creator_series__isnull=True)


def owned_posts(request):
    return SocialPost.objects.for_owner(request.user)


def seed_channels(brief, channels):
    offer = current_offer(brief)
    images = photo_urls(offer)
    for channel in channels:
        SocialPost.objects.get_or_create(
            brief=brief, channel=channel, version="A",
            defaults={"body": make_draft(brief, channel, offer), "media_url": next(iter(images), "")},
        )


@login_required
@require_safe
@never_cache
def briefs(request):
    page = Paginator(owned_briefs(request).select_related("business"), 24).get_page(request.GET.get("page"))
    return render(request, "social_studio/briefs.html", {"page": page})


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def new_brief(request):
    initial = {}
    if request.method != "POST":
        offer = find_offer(request.user, request.GET.get("offer", "")[:32])
        if offer:
            initial["offer"] = offer.key
    campaign_id = request.GET.get("adgen", "")
    if (request.method != "POST" and not initial and campaign_id.isascii()
            and campaign_id.isdecimal() and len(campaign_id) <= 18):
        campaign = AdCampaign.objects.filter(user=request.user, pk=int(campaign_id)).first()
        if campaign:
            initial = {
                "adgen_campaign": campaign.pk, "title": campaign.nom_produit[:160],
                "audience": campaign.cible, "message": campaign.description[:5000],
            }
    episode_id = request.GET.get("film", "")
    if (request.method != "POST" and not initial and episode_id.isascii() and episode_id.isdecimal()
            and len(episode_id) <= 18 and can_use_film(request.user)):
        episode = FilmEpisode.objects.filter(pk=episode_id, project__owner=request.user).exclude(master="").select_related("project").first()
        if episode:
            initial = {
                "title": f"{episode.project.title} · {episode.title}"[:160],
                "message": (episode.direction or episode.project.brief)[:5000],
            }
    form = BriefForm(request.POST if request.method == "POST" else None, owner=request.user, initial=initial)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            brief = form.save(commit=False)
            brief.owner = request.user
            if form.selected_offer:
                brief.offer_kind = form.selected_offer.kind
                brief.offer_id = form.selected_offer.pk
            brief.save()
            seed_channels(brief, form.cleaned_data["channels"])
        messages.success(request, _("Brief enregistré."))
        if request.POST.get("action") == "week":
            return redirect("social_studio:week", pk=brief.pk)
        return redirect("social_studio:brief", pk=brief.pk)
    return render(request, "social_studio/brief.html", {"form": form})


def brief_context(brief, form, channel_form=None):
    posts = list(brief.posts.with_stage().order_by("channel", "version"))
    existing = {post.channel for post in posts}
    offer = current_offer(brief)
    return {
        "brief": brief, "form": form, "posts": posts,
        "channel_form": channel_form if channel_form is not None else ChannelsForm(existing=existing),
        "has_available_channels": len(existing) < len(Channel.values),
        "offer": offer, "offer_photos": photo_urls(offer),
    }


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def brief_detail(request, pk):
    brief = get_object_or_404(owned_briefs(request), pk=pk)
    form = BriefForm(request.POST if request.method == "POST" else None, instance=brief, owner=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, _("Brief mis à jour."))
        return redirect("social_studio:brief", pk=pk)
    return render(request, "social_studio/brief.html", brief_context(brief, form))


@login_required
@require_POST
@never_cache
def add_channels(request, pk):
    with transaction.atomic():
        brief = get_object_or_404(owned_briefs(request).select_for_update(), pk=pk)
        form = ChannelsForm(request.POST, existing=set(brief.posts.values_list("channel", flat=True)))
        if form.is_valid():
            seed_channels(brief, form.cleaned_data["channels"])
            messages.success(request, _("Les brouillons sont prêts à relire."))
            return redirect("social_studio:brief", pk=pk)
    context = brief_context(brief, BriefForm(instance=brief, owner=request.user), form)
    return render(request, "social_studio/brief.html", context, status=400)


def edit_context(request, post, form, offer):
    can_send = request.user.is_staff and post.channel == Channel.FACEBOOK and post.stage == Stage.PLANNED and not post.facebook_draft_id
    warning = offer_warning(post, offer, post.scheduled_at if post.stage == Stage.PLANNED else None)
    return {
        "post": post, "form": form, "guide": CHANNEL_GUIDES[post.channel],
        "studio_timezone": timezone.get_current_timezone_name(),
        "facebook_form": FacebookDraftForm() if can_send and not warning else None,
        "publish_form": PublishForm() if not warning and not post.facebook_draft_id and post.stage in (Stage.READY, Stage.PLANNED) else None,
        "offer_warning": warning, "offer": offer,
        "share_link": tracked_url(post, offer) if offer and not warning else "",
        "tracking_ready": bool(offer and offer_connection(offer.business)),
    }


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def edit_post(request, pk):
    queryset = owned_posts(request)
    if request.method != "POST":
        post = get_object_or_404(queryset.with_stage().select_related("brief", "facebook_draft__published"), pk=pk)
        offer = current_offer(post.brief)
        form = None if post.stage == Stage.PUBLISHED or post.facebook_draft_id else PostForm(instance=post, offer=offer)
        return render(request, "social_studio/post.html", edit_context(request, post, form, offer))

    with transaction.atomic():
        post = get_object_or_404(queryset.select_for_update(), pk=pk)
        if post.stage == Stage.PUBLISHED or post.facebook_draft_id:
            messages.error(request, "Ce contenu est verrouillé par sa publication ou son transfert.")
            return redirect("social_studio:post", pk=pk)
        revision = post.revision
        offer = current_offer(post.brief)
        form = PostForm(request.POST, instance=post, offer=offer)
        status = 400
        if form.is_valid():
            if form.cleaned_data["revision"] == revision:
                post = form.save(commit=False)
                post.revision = revision + 1
                if offer and form.cleaned_data.get("confirm_price") and form.cleaned_data.get("expected_offer_price") == offer.price:
                    post.reviewed_price = offer.price
                post.save()
                messages.success(request, "Publication enregistrée dans le studio.")
                return redirect("social_studio:post", pk=pk)
            messages.error(request, "Ce contenu a changé depuis l’ouverture de l’éditeur. Rechargez la page avant de modifier.")
            return redirect("social_studio:post", pk=pk)
    return render(request, "social_studio/post.html", edit_context(request, post, form, offer), status=status)


@login_required
@require_POST
@never_cache
def duplicate_version(request, pk):
    with transaction.atomic():
        post = get_object_or_404(owned_posts(request).select_for_update(), pk=pk, version="A")
        variant, created = SocialPost.objects.get_or_create(
            brief_id=post.brief_id, channel=post.channel, version="B",
            defaults={"body": post.body, "media_url": post.media_url},
        )
    if created:
        messages.success(request, "Version B créée. Change l’accroche pour comparer les deux publications.")
    return redirect("social_studio:post", pk=variant.pk)


@login_required
@require_POST
@never_cache
def reopen_facebook(request, pk):
    from facebook_agent.models import ScheduledPost

    with transaction.atomic():
        post = get_object_or_404(owned_posts(request).select_for_update(), pk=pk)
        draft = ScheduledPost.objects.select_for_update().filter(pk=post.facebook_draft_id, status="echec").first()
        if draft and not hasattr(draft, "published"):
            post.facebook_draft = None
            post.stage = Stage.DRAFT
            post.revision += 1
            post.save(update_fields=["facebook_draft", "stage", "revision", "updated_at"])
    return redirect("social_studio:post", pk=pk)


@login_required
@require_POST
@never_cache
def confirm_publication(request, pk):
    with transaction.atomic():
        post = get_object_or_404(owned_posts(request).select_for_update(), pk=pk)
        form = PublishForm(request.POST)
        if form.is_valid():
            try:
                mark_published(post, form.cleaned_data["published_url"])
            except ValidationError as error:
                messages.error(request, error.message)
            else:
                messages.success(request, "Publication confirmée dans le studio.")
        else:
            messages.error(request, "Renseignez un lien HTTP ou HTTPS vers la publication.")
    return redirect("social_studio:post", pk=pk)


@login_required
@require_POST
@never_cache
def send_to_facebook(request, pk):
    if not request.user.is_staff:
        raise PermissionDenied
    with transaction.atomic():
        post = get_object_or_404(owned_posts(request).select_for_update(), pk=pk)
        form = FacebookDraftForm(request.POST)
        if not form.is_valid():
            messages.error(request, "Choisissez une page Facebook active.")
        else:
            try:
                prepare_facebook_draft(post, form.cleaned_data["page"])
            except ValidationError as error:
                messages.error(request, error.message)
            else:
                messages.success(request, "Brouillon envoyé à l’agent Facebook pour approbation.")
    return redirect("social_studio:post", pk=pk)


@login_required
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def distribution(request):
    from adgen.services.studio_offers import owned_offers

    if request.method == "POST":
        offer = find_offer(request.user, request.POST.get("offer", "")[:50])
        channels = list(dict.fromkeys(request.POST.getlist("channels")))
        if not offer or not channels or not set(channels).issubset(Channel.values):
            messages.error(request, "Sélectionne une offre publiée et au moins un canal.")
        else:
            with transaction.atomic():
                brief = EditorialBrief.objects.create(
                    owner=request.user, business=offer.business, title=offer.title[:160],
                    offer_kind=offer.kind, offer_id=offer.pk,
                    message=offer.description[:1200], objective="Présenter une offre et recevoir des demandes",
                    call_to_action="Découvrir l’offre et contacter le prestataire",
                )
                seed_channels(brief, channels)
            return redirect("social_studio:brief", brief.pk)
    ready = owned_posts(request).with_stage().filter(
        brief__business__owner=request.user, brief__offer_id__isnull=False,
        facebook_draft__isnull=True, stage__in=[Stage.READY, Stage.PLANNED],
    ).select_related("brief__business", "brief__owner").order_by("-pk")
    page = Paginator(ready, 8).get_page(request.GET.get("page"))
    for post in page:
        offer = current_offer(post.brief)
        post.warning = offer_warning(post, offer, post.scheduled_at)
        if offer and not post.warning:
            post.link = tracked_url(post, offer)
            post.share_text = post.body + "\n\n" + post.link
    return render(request, "social_studio/distribution.html", {
        "offers": owned_offers(request.user, limit=200), "channels": Channel.choices, "page": page,
    })
