from django.contrib import admin
from django.urls import include, path, re_path, reverse
from django.conf import settings
from django.conf.urls.static import static
from django.db import DatabaseError
from django.views.generic import TemplateView
from django.shortcuts import render, redirect
from django.http import HttpResponse
from django.utils import timezone
from business import views as business_views
from business import public_directory as business_public_directory
from business.agent_catalogue import public_agent_catalogue
from business.news import morning_news
from business.sectors import SECTORS
from business.video_ads import video_ads_landing
from billing import views_affiliate
from dashboard.admin_guide import admin_guide
from seo_agent import views as seo_views
from whatsapp_agent import views as whatsapp_agent_views
from whatsapp_commerce import views as whatsapp_commerce_views
import urllib.parse


def _localize_debug_url(url):
    if not url:
        return url
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower()
    public_paths = getattr(settings, "ESHELLE_SUBDOMAIN_PUBLIC_PATHS", {})
    if host in public_paths:
        public_path = public_paths[host]
        if settings.DEBUG:
            if host == "tchaslucpay.e-shelle.com":
                return "http://127.0.0.1:8001/"
            if host == "simplo.e-shelle.com":
                return "http://127.0.0.1:8020/"
        return parsed.path if parsed.path.startswith(public_path) else public_path
    return url


def avatar_redirect(request):
    if settings.DEBUG:
        return redirect('http://127.0.0.1:8002/')
    return redirect('/')


def _allemagne_hub(request):
    """Hub central de la plateforme E-Shelle Allemagne."""
    try:
        from germany_opportunities.models import AusbildungOffer
        total_offers = AusbildungOffer.objects.filter(is_active=True).count()
    except Exception:
        total_offers = 0
    return render(request, "allemagne/hub.html", {"total_offers": total_offers})


def _allemagne_contrat_ausbildung(request):
    """Page d'information sur le contrat de formation Ausbildung."""
    return render(request, "allemagne/contrat_ausbildung.html")


def _allemagne_chancenkarte(request):
    """Page d'information sur la Chancenkarte (carte d'opportunités)."""
    return render(request, "allemagne/chancenkarte.html")


def _canada_landing(request):
    """Landing page premium de E-Shelle Canada."""
    try:
        from jobs.models import CanadaJobOffer
        job_count = CanadaJobOffer.objects.filter(is_active=True).count()
    except Exception:
        job_count = 145  # Fallback si pas encore migré
    return render(request, "canada/landing.html", {"job_count": job_count})


def immigration_view(request):
    """Portail des outils immigration et mobilité internationale E-Shelle."""
    ctx = {
        "canada_jobs_count": 0,
        "canada_scholarships_count": 0,
        "canada_visitor_count": 0,
        "canada_news_count": 0,
        "germany_offers_count": 0,
    }
    try:
        from jobs.models import CanadaJobOffer, CanadaScholarship, CanadaVisitorOpportunity, CanadaNews
        ctx["canada_jobs_count"] = CanadaJobOffer.objects.filter(is_active=True).count()
        ctx["canada_scholarships_count"] = CanadaScholarship.objects.filter(is_active=True).count()
        ctx["canada_visitor_count"] = CanadaVisitorOpportunity.objects.filter(is_active=True).count()
        ctx["canada_news_count"] = CanadaNews.objects.filter(is_active=True).count()
    except Exception:
        pass
    try:
        from germany_opportunities.models import AusbildungOffer
        ctx["germany_offers_count"] = AusbildungOffer.objects.filter(is_active=True).count()
    except Exception:
        pass
    return render(request, "immigration.html", ctx)


def marketing_view(request):
    """Portail central des outils marketing et commerciaux E-Shelle."""
    ctx = {
        "active_businesses_count": 0,
        "published_campaigns_count": 0,
        "business_products_count": 0,
    }
    try:
        from business.models import BusinessProfile, BusinessCatalogItem
        visible_businesses = BusinessProfile.publicly_visible()
        ctx["active_businesses_count"] = visible_businesses.count()
        ctx["business_products_count"] = BusinessCatalogItem.objects.filter(
            is_active=True,
            business__in=visible_businesses,
        ).count()
    except Exception:
        pass
    try:
        from adgen.models import AdCampaign
        ctx["published_campaigns_count"] = AdCampaign.objects.count()
    except Exception:
        pass
    return render(request, "marketing.html", ctx)


def formation_view(request):
    """Portail central des formations, cours et outils d'apprentissage E-Shelle."""
    ctx = {
        "published_formations": [],
        "featured_formations": [],
        "formations_count": 0,
        "categories_count": 0,
        "lessons_count": 0,
    }
    try:
        from django.db.models import Sum
        from formations.models import Categorie, Formation

        formations_qs = Formation.objects.filter(is_published=True).select_related("categorie", "formateur")
        ctx["published_formations"] = formations_qs.order_by("-is_featured", "-created_at")[:9]
        ctx["featured_formations"] = formations_qs.filter(is_featured=True).order_by("-created_at")[:6]
        ctx["formations_count"] = formations_qs.count()
        ctx["categories_count"] = Categorie.objects.filter(active=True).count()
        ctx["lessons_count"] = formations_qs.aggregate(total=Sum("nb_lecons")).get("total") or 0
    except Exception:
        pass
    return render(request, "formation.html", ctx)



def home_view(request):
    from django.templatetags.static import static
    from business.home_showcase import home_country_directories, home_listing_example
    from business.models import BusinessProfile
    from core.whatsapp import whatsapp_url

    ctx = {}
    ctx["home_canonical"] = settings.SITE_URL.rstrip("/") + reverse("home")
    ctx["home_logo_url"] = urllib.parse.urljoin(ctx["home_canonical"], static("img/logo.png"))
    if request.LANGUAGE_CODE == "en":
        ctx["home_meta_title"] = "Share your business listing and sell on WhatsApp | E-Shelle"
        ctx["home_meta_description"] = "Show your products, menu or services on a shareable business listing. Customers can reach your own WhatsApp number. For businesses in Africa and entrepreneurs abroad."
    else:
        ctx["home_meta_title"] = "Crée ta fiche entreprise et vends sur WhatsApp | E-Shelle"
        ctx["home_meta_description"] = "Présente tes produits, ton menu ou tes services sur une fiche à partager. Tes clients t’écrivent sur ton WhatsApp. Pour les PME en Afrique et la diaspora."
    ctx["free_visibility_days"] = BusinessProfile.FREE_VISIBILITY_DAYS
    ctx["free_offer_limit"] = BusinessProfile.CATALOG_ITEM_LIMITS[BusinessProfile.Plan.FREE]
    free_listing_path = reverse("business:onboarding", query={"plan": "free"})
    ctx["free_listing_url"] = (
        free_listing_path if request.user.is_authenticated
        else reverse("accounts:register", query={"next": free_listing_path})
    )
    ctx["home_support_url"] = whatsapp_url(
        "Hello E-Shelle, I'd like help creating my business listing."
        if request.LANGUAGE_CODE == "en" else "Bonjour E-Shelle, je souhaite être accompagné pour créer ma fiche."
    )
    try:
        ctx["home_listing_example"] = home_listing_example()
    except DatabaseError:
        ctx["home_listing_example"] = None
    try:
        ctx["home_country_directories"] = home_country_directories()
    except DatabaseError:
        ctx["home_country_directories"] = []
    ctx["academy_formations"] = []
    try:
        from gaz.models import DepotGaz
        ctx["gaz_depots_vedette"] = DepotGaz.objects.filter(
            is_active=True, abonnement_actif=True, is_featured=True
        ).select_related("ville", "quartier")[:3]
    except Exception:
        ctx["gaz_depots_vedette"] = []
    try:
        from django.utils import timezone
        from django.db.models import Q, Sum
        from business.locations import market_country_filter
        from business.models import BusinessCatalogItem, BusinessLeadEvent, BusinessProfile, HomeAdSlide, AppPromotionSlide
        now = timezone.now()
        active_businesses = BusinessProfile.publicly_visible().filter(market_country_filter())
        premium_businesses = list(
            active_businesses.filter(
                plan__in=[BusinessProfile.Plan.PREMIUM, BusinessProfile.Plan.BUSINESS],
            ).order_by("-boost_expires_at", "-subscription_expires_at", "-leads_count", "-updated_at")[:12]
        )
        if len(premium_businesses) < 12:
            featured_business_ids = [business.pk for business in premium_businesses]
            premium_businesses.extend(
                active_businesses
                .exclude(pk__in=featured_business_ids)
                .order_by("-updated_at")[: 12 - len(premium_businesses)]
            )
        business_slides = []
        for business in premium_businesses:
            logo_url = ""
            if business.logo:
                try:
                    logo_url = business.logo.url
                except Exception:
                    logo_url = ""
            display_city = business.city or ("Cameroon" if request.LANGUAGE_CODE == "en" and business.country in ("", "Cameroun", "Cameroon") else business.country or "Cameroun")
            if business.district and business.city:
                display_city = f"{business.district}, {business.city}"
            business_slides.append(
                {
                    "name": business.display_name,
                    "logo": logo_url,
                    "initial": business.display_name[:1].upper() if business.display_name else "B",
                    "city": display_city,
                    "url": business.get_absolute_url(),
                    "tag": business.display_module,
                    "description": business.display_description or business.display_promo_offer or ("Provider listed on E-Shelle." if request.LANGUAGE_CODE == "en" else "Prestataire disponible sur E-Shelle."),
                }
            )
        premium_showcase_items = []
        home_ad_slides = list(
            HomeAdSlide.objects.filter(is_active=True, show_in_restaurant_demos=False, show_in_video_ads=False)
            .filter(starts_at__isnull=True, featured_page="")
            .exclude(ends_at__lt=now)
            .select_related("business")
            .order_by("order", "-created_at")[:12]
        )
        timed_slides = list(
            HomeAdSlide.objects.filter(is_active=True, show_in_restaurant_demos=False, show_in_video_ads=False, starts_at__lte=now)
            .filter(featured_page="")
            .exclude(ends_at__lt=now)
            .select_related("business")
            .order_by("order", "-created_at")[:12]
        )
        slide_ids = set()
        merged_slides = []
        for slide in home_ad_slides + timed_slides:
            if slide.pk not in slide_ids and slide.is_live:
                merged_slides.append(slide)
                slide_ids.add(slide.pk)
        if merged_slides:
            from django.db.models import F
            HomeAdSlide.objects.filter(pk__in=[slide.pk for slide in merged_slides[:10]]).update(
                impressions_count=F("impressions_count") + 1
            )
        for slide in merged_slides:
            slide.cta_url = _localize_debug_url(getattr(slide, "cta_url", ""))
        top_verified_businesses = list(
            active_businesses.filter(is_verified=True)
            .order_by("-leads_count", "-whatsapp_clicks", "-views_count", "-updated_at")[:6]
        )
        if len(top_verified_businesses) < 6:
            extra_ids = [business.pk for business in top_verified_businesses]
            top_verified_businesses += list(
                active_businesses.exclude(pk__in=extra_ids)
                .order_by("-leads_count", "-whatsapp_clicks", "-views_count", "-updated_at")[: 6 - len(top_verified_businesses)]
            )
        lead_total = active_businesses.aggregate(total=Sum("leads_count"))["total"] or 0
        whatsapp_total = active_businesses.aggregate(total=Sum("whatsapp_clicks"))["total"] or 0
        ctx["live_needs"] = [
            {"need": "Je cherche un restaurant ouvert a Makepe", "module": "Resto", "city": "Douala", "url": "/chat/?q=restaurant%20ouvert%20a%20Makepe"},
            {"need": "Je veux commander du gaz proche", "module": "Gaz", "city": "Bonamoussadi", "url": "/chat/?q=gaz%20proche%20Bonamoussadi"},
            {"need": "Je cherche un appartement a louer", "module": "Immobilier", "city": "Douala", "url": "/chat/?q=appartement%20a%20louer%20Douala"},
            {"need": "Je veux un pressing qui livre", "module": "Pressing", "city": "Yaounde", "url": "/chat/?q=pressing%20livraison%20Yaounde"},
        ]
        ctx["top_verified_businesses"] = top_verified_businesses
        ctx["home_numbers"] = {
            "businesses": active_businesses.count(),
            "premium": active_businesses.filter(plan__in=[BusinessProfile.Plan.BUSINESS, BusinessProfile.Plan.PREMIUM]).count(),
            "products": BusinessCatalogItem.objects.filter(is_active=True, business__is_active=True).count(),
            "leads": lead_total + whatsapp_total,
            "ads": len(merged_slides),
            "events": BusinessLeadEvent.objects.count(),
        }
        from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger
        paginator = Paginator(premium_showcase_items, 30)
        page_num = request.GET.get('page', 1)
        try:
            paginated_items = paginator.page(page_num)
        except PageNotAnInteger:
            paginated_items = paginator.page(1)
        except EmptyPage:
            paginated_items = paginator.page(paginator.num_pages)

        ctx["premium_showcase_items"] = paginated_items
        ctx["business_slides"] = business_slides
        ctx["business_slides_dup"] = business_slides + business_slides
        ctx["home_ad_slides"] = merged_slides[:10]
        app_promo_slides = list(AppPromotionSlide.objects.filter(is_active=True).order_by("order", "-created_at"))
        for slide in app_promo_slides:
            slide.cta_url = _localize_debug_url(slide.cta_url)
        ctx["app_promo_slides"] = app_promo_slides
        try:
            from business.models import PartnerLogo
            ctx["partners"] = list(PartnerLogo.objects.filter(is_active=True).order_by("order", "-created_at"))
        except Exception:
            ctx["partners"] = []
        ctx["hero_businesses"] = [item for item in premium_businesses if item.promo_image][:6] or premium_businesses[:6]
        try:
            from business.seo_geo import _available_cities, SEO_SERVICE_MAP
            ctx["geo_cities"] = _available_cities()[:8]
            ctx["geo_services"] = [
                {"slug": slug, "plural": s["plural"].capitalize(), "intent": s["intent"]}
                for slug, s in SEO_SERVICE_MAP.items()
            ]
        except Exception:
            ctx["geo_cities"] = []
            ctx["geo_services"] = []
    except Exception:
        ctx["premium_businesses"] = []
        ctx["premium_showcase_items"] = []
        ctx["business_slides"] = []
        ctx["business_slides_dup"] = []
        ctx["home_ad_slides"] = []
        ctx["hero_businesses"] = []
        ctx["live_needs"] = []
        ctx["top_verified_businesses"] = []
        ctx["geo_cities"] = []
        ctx["geo_services"] = []
        ctx["home_numbers"] = {"businesses": 0, "premium": 0, "products": 0, "leads": 0, "ads": 0, "events": 0}
    # The homepage demo must be a real public restaurant page, never a fabricated listing.
    try:
        from business.locations import market_inventory
        from resto.models import Restaurant
        ctx["home_pilot_restaurant"] = (
            market_inventory(Restaurant.objects.visible(), "CM")
            .filter(city__slug="douala")
            .select_related("city", "neighborhood")
            .order_by("-is_featured", "-views_count", "name")
            .first()
        )
    except Exception:
        ctx["home_pilot_restaurant"] = None
    try:
        from formations.models import Formation
        ctx["academy_formations"] = list(
            Formation.objects.filter(is_published=True)
            .select_related("categorie")
            .order_by("-is_featured", "-created_at")[:3]
        )
    except Exception:
        # L'indisponibilité du catalogue ne doit pas bloquer la page d'accueil.
        ctx["academy_formations"] = []
    try:
        from business.restaurant_directory import featured_cards

        ctx["directory_cards"] = featured_cards()
    except DatabaseError:
        ctx["directory_cards"] = []
    try:
        from business.models import HomeAdSlide

        live_slides = HomeAdSlide.public_media(timezone.now())
        ctx["home_header_slides"] = list(live_slides.filter(show_in_home_header=True)[:8])
        ctx["restaurant_demo_videos"] = list(
            live_slides.filter(show_in_restaurant_demos=True, media_type=HomeAdSlide.MediaType.VIDEO)
            .exclude(featured_page=HomeAdSlide.FeaturedPage.HOME)
        )
    except DatabaseError:
        ctx["home_header_slides"] = []
        ctx["restaurant_demo_videos"] = []
    return render(request, "home.html", ctx)


def presentation_view(request):
    ctx = {}
    try:
        from django.db.models import Sum
        from business.models import BusinessProfile, BusinessCatalogItem, BusinessLeadEvent, PresentationSlide
        active_businesses = BusinessProfile.publicly_visible()
        lead_total = active_businesses.aggregate(total=Sum("leads_count"))["total"] or 0
        whatsapp_total = active_businesses.aggregate(total=Sum("whatsapp_clicks"))["total"] or 0
        ctx["home_numbers"] = {
            "businesses": active_businesses.count(),
            "premium": active_businesses.filter(plan__in=[BusinessProfile.Plan.BUSINESS, BusinessProfile.Plan.PREMIUM]).count(),
            "products": BusinessCatalogItem.objects.filter(is_active=True, business__is_active=True).count(),
            "leads": lead_total + whatsapp_total,
            "events": BusinessLeadEvent.objects.count(),
        }
        slides = list(PresentationSlide.objects.filter(is_active=True).order_by("order", "-created_at"))
        for slide in slides:
            slide.cta_url = _localize_debug_url(getattr(slide, "cta_url", ""))
        ctx["slides"] = slides
    except Exception:
        ctx["home_numbers"] = {"businesses": 0, "premium": 0, "products": 0, "leads": 0, "events": 0}
        ctx["slides"] = []
    return render(request, "presentation.html", ctx)


def tarifs_view(request):
    ctx = {}
    try:
        from django.db.models import Sum
        from business.models import BusinessProfile
        active_businesses = BusinessProfile.publicly_visible()
        lead_total = active_businesses.aggregate(total=Sum("leads_count"))["total"] or 0
        whatsapp_total = active_businesses.aggregate(total=Sum("whatsapp_clicks"))["total"] or 0
        ctx["home_numbers"] = {
            "businesses": active_businesses.count(),
            "premium": active_businesses.filter(plan__in=[BusinessProfile.Plan.BUSINESS, BusinessProfile.Plan.PREMIUM]).count(),
            "leads": lead_total + whatsapp_total,
        }
        if request.user.is_authenticated:
            ctx["owned_business"] = BusinessProfile.objects.filter(
                owner=request.user
            ).order_by("-updated_at").first()
    except Exception:
        ctx["home_numbers"] = {"businesses": 0, "premium": 0, "leads": 0}

    try:
        from business.views import BUSINESS_KEY_PRICE_XAF, BUSINESS_KEY_PARTNER_RECRUIT_RATE, BUSINESS_KEY_PROVIDER_RATE
        ctx["business_key_price"] = BUSINESS_KEY_PRICE_XAF
        ctx["partner_recruit_rate"] = BUSINESS_KEY_PARTNER_RECRUIT_RATE
        ctx["provider_rate"] = BUSINESS_KEY_PROVIDER_RATE
    except Exception:
        ctx["business_key_price"] = 9900
        ctx["partner_recruit_rate"] = 50
        ctx["provider_rate"] = 30

    return render(request, "tarifs.html", ctx)


def products_services_view(request):
    ctx = {}
    try:
        from django.utils import timezone
        from django.db.models import Q
        from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger
        from business.models import BusinessCatalogItem
        from dashboard.models import ParametrePlateforme
        now = timezone.now()
        platform_config = ParametrePlateforme.get_config()

        from business.locations import (
            PROFILE_COUNTRY_CODES, country_code, country_label, market_country_choices,
            market_country_filter, market_inventory,
        )
        from business.product_seo import offer_path
        from business.public_directory import published_providers

        selected_country = country_code((request.GET.get("pays") or request.GET.get("country") or "").strip()[:100])
        selected_city = request.GET.get("city", "").strip()[:100]
        selected_district = request.GET.get("district", "").strip()[:120]
        businesses_qs = published_providers().filter(market_country_filter(code=selected_country))
        available_countries = market_country_choices(english=request.LANGUAGE_CODE == "en")
        if selected_city:
            businesses_qs = businesses_qs.filter(city__iexact=selected_city)
        if selected_district:
            businesses_qs = businesses_qs.filter(district__iexact=selected_district)
        active_businesses = list(businesses_qs.order_by("-updated_at")[:24])

        business_slides = []
        for b in active_businesses:
            logo_url = ""
            if b.logo:
                try:
                    logo_url = b.logo.url
                except Exception:
                    logo_url = ""
            business_slides.append({
                "name": b.display_name,
                "logo": logo_url,
                "initial": b.display_name[:1].upper() if b.display_name else "B",
                "city": b.display_location,
                "district": b.district,
                "url": b.get_absolute_url(),
                "tag": b.display_module,
                "description": b.display_description or ("No description available." if request.LANGUAGE_CODE == "en" else "Aucune description disponible."),
            })

        # 2. Products Block: Individual products/services added by businesses.
        catalog_items_qs = BusinessCatalogItem.objects.filter(is_active=True, business__in=businesses_qs)
        recent_catalog_items = list(catalog_items_qs.select_related("business").order_by("-created_at"))

        recent_immo_items = []
        if not selected_country or selected_country in PROFILE_COUNTRY_CODES:
            try:
                from immobilier_cameroun.models import Bien, StatutBien
                properties = market_inventory(
                    Bien.objects.filter(statut=StatutBien.PUBLIE), selected_country, agency_field="agence",
                )
                if selected_city:
                    properties = properties.filter(ville__iexact=selected_city)
                if selected_district:
                    properties = properties.filter(quartier__iexact=selected_district)
                recent_immo_items = list(
                    properties
                    .filter(Q(est_mis_en_avant=True) | Q(est_coup_de_coeur=True))
                    .prefetch_related("photos")
                    .order_by("-date_publication", "-updated_at")
                )
            except Exception:
                recent_immo_items = []

        recent_dishes = []
        if not selected_country or selected_country in PROFILE_COUNTRY_CODES:
            try:
                from resto.models import Dish, Restaurant
                restaurants = market_inventory(Restaurant.objects.visible(), selected_country)
                if selected_city:
                    restaurants = restaurants.filter(city__name__iexact=selected_city)
                if selected_district:
                    restaurants = restaurants.filter(neighborhood__name__iexact=selected_district)
                recent_dishes = list(
                    Dish.objects.filter(is_active=True, restaurant__in=restaurants)
                    .select_related("restaurant", "restaurant__city", "restaurant__neighborhood")
                    .order_by("-id")[:30]
                )
            except Exception:
                recent_dishes = []

        premium_showcase_items = []
        for item in recent_catalog_items:
            business = item.business
            premium_showcase_items.append(
                {
                    "_rank": item.created_at,
                    "tag": item.display_item_type,
                    "category": "Plat" if item.item_type == BusinessCatalogItem.ItemType.MENU else item.get_item_type_display(),
                    "title": item.display_title,
                    "title_en": item.title_en,
                    "description": item.display_description,
                    "description_en": item.description_en,
                    "kind": business.display_name,
                    "meta": business.display_location,
                    "price": item.formatted_price,
                    "image": item.image_url,
                    "initial": item.title[:1],
                    "url": offer_path(business.public_slug, item.pk),
                    "views": item.views_count,
                    "leads": business.leads_count,
                }
            )
        for bien in recent_immo_items:
            photo = getattr(bien, "photo_principale", None)
            image = ""
            if photo and getattr(photo, "image", None):
                try:
                    image = photo.image.url
                except Exception:
                    image = ""
            try:
                contact_url = bien.get_whatsapp_url()
            except Exception:
                contact_url = bien.get_absolute_url()
            premium_showcase_items.append(
                {
                    "_rank": bien.date_publication or bien.updated_at,
                    "tag": "Immobilier",
                    "category": "Immobilier",
                    "title": bien.titre,
                    "description": bien.description,
                    "kind": f"{bien.get_type_bien_display()} · {bien.ville}",
                    "meta": ", ".join(part for part in (bien.quartier, bien.get_ville_display(), country_label("CM")) if part),
                    "price": bien.prix_formate,
                    "image": image,
                    "initial": bien.titre[:1],
                    "url": bien.get_absolute_url(),
                    "contact_url": contact_url,
                    "views": bien.vues,
                    "leads": 0,
                }
            )
        for dish in recent_dishes:
            image_url = ""
            if dish.image:
                try:
                    image_url = dish.image.url
                except Exception:
                    image_url = ""
            contact_url = dish.restaurant.whatsapp_url(dish.name)
            try:
                from django.urls import reverse
                detail_url = reverse("resto:restaurant_detail", kwargs={"slug": dish.restaurant.slug})
            except Exception:
                detail_url = f"/resto/restaurant/{dish.restaurant.slug}/"
            premium_showcase_items.append(
                {
                    "_rank": dish.restaurant.created_at,
                    "tag": "Plat",
                    "category": "Plat",
                    "title": dish.name,
                    "description": dish.description,
                    "kind": f"{dish.restaurant.name} · {dish.restaurant.city.name}",
                    "meta": ", ".join(part for part in (
                        dish.restaurant.neighborhood.name if dish.restaurant.neighborhood else "",
                        dish.restaurant.city.name, country_label("CM"),
                    ) if part),
                    "price": dish.formatted_price,
                    "image": image_url,
                    "initial": dish.name[:1],
                    "url": detail_url,
                    "contact_url": contact_url,
                    "views": dish.restaurant.views_count,
                    "leads": 0,
                }
            )
        premium_showcase_items = sorted(
            premium_showcase_items,
            key=lambda entry: entry.get("_rank") or now,
            reverse=True,
        )

        # Filters by category
        cat_filter = request.GET.get("categorie")
        if cat_filter:
            premium_showcase_items = [
                item for item in premium_showcase_items
                if cat_filter.casefold() in item["category"].casefold() or cat_filter.casefold() in item["tag"].casefold()
            ]

        # Search filter
        search_query = request.GET.get("q")
        if search_query:
            q_lower = search_query.lower()
            premium_showcase_items = [
                item for item in premium_showcase_items
                if q_lower in item["title"].lower()
                or (item["description"] and q_lower in item["description"].lower())
                or (item.get("title_en") and q_lower in item["title_en"].lower())
                or (item.get("description_en") and q_lower in item["description_en"].lower())
            ]

        paginator = Paginator(premium_showcase_items, 30)
        page_num = request.GET.get('page', 1)
        try:
            paginated_items = paginator.page(page_num)
        except PageNotAnInteger:
            paginated_items = paginator.page(1)
        except EmptyPage:
            paginated_items = paginator.page(paginator.num_pages)

        ctx["business_slides"] = business_slides
        # Double the list to ensure smooth continuous horizontal marquee
        ctx["business_slides_dup"] = business_slides + business_slides
        ctx["premium_showcase_items"] = paginated_items
        ctx["current_category"] = cat_filter or ""
        ctx["search_query"] = search_query or ""
        ctx["available_countries"] = available_countries
        ctx["selected_country"] = selected_country if selected_country in PROFILE_COUNTRY_CODES else ""
        ctx["selected_city"] = selected_city
        ctx["selected_district"] = selected_district
        ctx["produits_services_hero_image"] = platform_config.produits_services_hero_image
    except Exception as e:
        ctx["business_slides"] = []
        ctx["business_slides_dup"] = []
        ctx["premium_showcase_items"] = []
        ctx["current_category"] = ""
        ctx["search_query"] = ""
        ctx["available_countries"] = []
        ctx["selected_country"] = ""
        ctx["selected_city"] = ""
        ctx["selected_district"] = ""
        ctx["produits_services_hero_image"] = None

    return render(request, "produits_services.html", ctx)


def commercial_pdf_view(request):
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas
    except ImportError:
        return HttpResponse("ReportLab doit etre installe pour generer le PDF commercial.", status=500)

    response = HttpResponse(content_type="application/pdf")
    response["Content-Disposition"] = 'attachment; filename="E-Shelle-presentation-commerciale.pdf"'

    pdf = canvas.Canvas(response, pagesize=A4)
    width, height = A4
    navy = colors.HexColor("#07120D")
    green = colors.HexColor("#16A34A")
    gold = colors.HexColor("#FACC15")
    muted = colors.HexColor("#64748B")
    light = colors.HexColor("#F8FAFC")
    border = colors.HexColor("#D9E2EA")

    def money(value):
        return f"{value:,.0f} FCFA".replace(",", " ")

    def header(title, subtitle=None):
        pdf.setFillColor(navy)
        pdf.rect(0, height - 118, width, 118, stroke=0, fill=1)
        pdf.setFillColor(green)
        pdf.roundRect(42, height - 52, 88, 22, 7, stroke=0, fill=1)
        pdf.setFillColor(colors.white)
        pdf.setFont("Helvetica-Bold", 10)
        pdf.drawString(55, height - 46, "E-SHELLE")
        pdf.setFont("Helvetica-Bold", 22)
        pdf.drawString(42, height - 82, title)
        if subtitle:
            pdf.setFont("Helvetica", 10)
            pdf.setFillColor(colors.Color(1, 1, 1, alpha=.72))
            pdf.drawString(42, height - 100, subtitle)

    def section_title(text, y):
        pdf.setFillColor(green)
        pdf.setFont("Helvetica-Bold", 14)
        pdf.drawString(42, y, text)
        return y - 22

    def paragraph(text, x, y, max_chars=92, leading=14, color=muted):
        pdf.setFillColor(color)
        pdf.setFont("Helvetica", 9.5)
        words = text.split()
        line = ""
        for word in words:
            if len(line + " " + word) > max_chars:
                pdf.drawString(x, y, line.strip())
                y -= leading
                line = word
            else:
                line = f"{line} {word}"
        if line:
            pdf.drawString(x, y, line.strip())
            y -= leading
        return y

    def bullet(text, x, y):
        pdf.setFillColor(green)
        pdf.circle(x, y + 3, 2.4, stroke=0, fill=1)
        return paragraph(text, x + 12, y, max_chars=78, leading=13, color=colors.HexColor("#334155"))

    def card(x, y, w, h, title, body, accent=green):
        pdf.setFillColor(colors.white)
        pdf.setStrokeColor(border)
        pdf.roundRect(x, y - h, w, h, 10, stroke=1, fill=1)
        pdf.setFillColor(accent)
        pdf.roundRect(x + 14, y - 30, 28, 20, 6, stroke=0, fill=1)
        pdf.setFillColor(colors.white)
        pdf.setFont("Helvetica-Bold", 8)
        pdf.drawCentredString(x + 28, y - 24, "IA")
        pdf.setFillColor(navy)
        pdf.setFont("Helvetica-Bold", 12)
        pdf.drawString(x + 50, y - 24, title)
        paragraph(body, x + 14, y - 50, max_chars=38, leading=12)

    header("Presentation commerciale", "Ecosysteme digital et IA pour business africains")
    y = height - 150
    pdf.setFillColor(navy)
    pdf.setFont("Helvetica-Bold", 24)
    pdf.drawString(42, y, "Digitalisez. Automatisez. Grandissez.")
    y -= 24
    y = paragraph(
        "E-Shelle est une plateforme modulaire qui aide les microfinances, cooperatives, agriculteurs, commercants, PME et organisations terrain a gerer leurs operations, vendre plus et produire des rapports fiables.",
        42,
        y,
        max_chars=88,
        leading=14,
    )
    y -= 12
    y = section_title("Modules prioritaires", y)
    card(42, y, 160, 102, "Tchaslucpay", "Collecte terrain, depots, CNI, recus PDF, anti-fraude, rapport agence.")
    card(218, y, 160, 102, "AgroConnect AI", "Marketplace agricole, prix du marche, assistant IA et dashboard producteur.", green)
    card(394, y, 160, 102, "Marketing IA", "Posts, publicites, calendrier editorial et messages WhatsApp prets a vendre.", gold)
    y -= 128
    y = section_title("Valeur pour le client", y)
    for item in [
        "Traçabilite des operations, clients, commandes, paiements et recus.",
        "Reduction des pertes grace aux alertes anti-fraude et rapports journaliers.",
        "Gain de temps avec des dashboards, exports PDF et notifications WhatsApp/SMS.",
        "Modules deployables separement ou comme ecosysteme complet.",
    ]:
        y = bullet(item, 48, y)
        y -= 3
    y -= 8
    y = section_title("Offres commerciales", y)
    offers = [("Starter", money(15000) + " / mois", "Page vitrine, catalogue simple, support WhatsApp."),
              ("Business", money(50000) + " / mois", "Dashboard, clients, commandes, rapports et notifications."),
              ("Pro IA", "Sur devis", "Agents IA, workflows metier, formation et deploiement personnalise.")]
    x = 42
    for title, price, desc in offers:
        pdf.setFillColor(light)
        pdf.setStrokeColor(border)
        pdf.roundRect(x, y - 96, 160, 96, 10, stroke=1, fill=1)
        pdf.setFillColor(navy)
        pdf.setFont("Helvetica-Bold", 13)
        pdf.drawString(x + 14, y - 24, title)
        pdf.setFillColor(green)
        pdf.setFont("Helvetica-Bold", 12)
        pdf.drawString(x + 14, y - 44, price)
        paragraph(desc, x + 14, y - 62, max_chars=34, leading=11)
        x += 176

    pdf.showPage()
    header("Cas concret: Tchaslucpay", "Microfinance digitale, collecteurs, agence et clients")
    y = height - 150
    y = section_title("Ce que la demo montre", y)
    for item in [
        "Creation client avec numero CNI et date d'expiration.",
        "Depot terrain a partir de 500 XAF, retrait uniquement en agence.",
        "Reçu PDF, historique client et solde actualise.",
        "Agent anti-fraude, agent superviseur et coach collecteur.",
        "Rapport agence PDF et notifications WhatsApp/SMS preparees.",
    ]:
        y = bullet(item, 48, y)
        y -= 4
    y -= 8
    y = section_title("Script de vente en 20 secondes", y)
    y = paragraph(
        "E-Shelle n'est pas seulement une application. C'est un systeme digital complet qui transforme une activite locale en organisation moderne, suivie, traçable et capable de prendre de meilleures decisions grace a l'IA.",
        42,
        y,
        max_chars=88,
        leading=15,
        color=colors.HexColor("#334155"),
    )
    y -= 16
    y = section_title("Prochaine etape", y)
    for item in [
        "Programmer une demo de 10 minutes.",
        "Choisir le module prioritaire: Tchaslucpay, AgroConnect AI, Marketing IA ou Marketplace.",
        "Definir le pack et les adaptations metier.",
        "Former l'equipe et lancer un pilote terrain.",
    ]:
        y = bullet(item, 48, y)
        y -= 4

    pdf.setFillColor(navy)
    pdf.roundRect(42, 56, width - 84, 74, 12, stroke=0, fill=1)
    pdf.setFillColor(colors.white)
    pdf.setFont("Helvetica-Bold", 15)
    pdf.drawString(62, 100, "Contact demo")
    pdf.setFont("Helvetica", 10)
    pdf.drawString(62, 82, "WhatsApp: +237 680 625 082   |   E-Shelle par IMAGENAF")
    pdf.setFillColor(colors.Color(1, 1, 1, alpha=.65))
    pdf.drawString(62, 66, f"Document genere le {timezone.localdate().strftime('%d/%m/%Y')}")

    pdf.save()
    return response

admin.site.index_template = "admin/eshelle_index.html"

urlpatterns = [
    path("<slug:sector>/espace-pro/<int:business_id>/catalogue/", business_views.catalog_manage, name="sector_catalog_manage"),
    path("health/whatsapp", whatsapp_agent_views.whatsapp_health, name="whatsapp_health"),
    path("i18n/", include("django.conf.urls.i18n")),
    path("avatar/", avatar_redirect, name="avatar_redirect"),
    path("e-shelle-commercial.pdf", commercial_pdf_view, name="commercial_pdf"),
    path("admin/guide/", admin.site.admin_view(admin_guide), name="admin_guide"),
    path("admin/", admin.site.urls),

    # Authentification (vues custom E-Shelle)
    path("accounts/", include("accounts.urls")),
    # Allauth account URLs (account_inactive, etc.)
    path("accounts/", include("allauth.account.urls")),
    # Social Auth — URLs de base (connections, disconnect, signup)
    path("accounts/social/", include("allauth.socialaccount.urls")),
    # Social Auth — OAuth2 Google : google/ est déjà dans le module
    path("accounts/social/", include("allauth.socialaccount.providers.google.urls")),
    # Social Auth — OAuth2 Facebook : facebook/ est déjà dans le module
    path("accounts/social/", include("allauth.socialaccount.providers.facebook.urls")),

    # Anciens dashboards (compatibilité)
    path("dash/", include("progress.urls")),

    # Modules E-Shelle SaaS
    re_path(
        rf"^(?P<sector>{'|'.join(SECTORS)})/prestataires/$",
        business_public_directory.sector_provider_directory,
        name="sector_provider_directory",
    ),
    path("formations/",  include("formations.urls",  namespace="formations")),
    path("boutique/",    include("boutique.urls",    namespace="boutique")),
    path("services/",    include("services.urls",    namespace="services")),
    path("artisans/",    include("artisans.urls",    namespace="artisans")),
    path("dashboard/",   include("dashboard.urls",   namespace="dashboard")),
    path("marketing/", include("social_studio.urls", namespace="social_studio")),
    path("payments/",    include("payments.urls",    namespace="payments")),
    path("ia/",          include("ai_engine.urls",   namespace="ai_engine")),

    # API REST
    path("api/v1/",      include("api.urls",         namespace="api")),

    # Abonnements
    path("billing/",     include("billing.urls",         namespace="billing")),

    # MathCM — Mathématiques secondaire MINESEC
    path("maths/", include("math_cm.urls", namespace="math_cm")),

    # Hub des langues
    path("langues/", TemplateView.as_view(template_name="langues/hub.html"), name="langues_hub"),
    path("cgu/", TemplateView.as_view(template_name="cgu.html"), name="cgu"),
    path("privacy-policy", TemplateView.as_view(template_name="privacy_policy.html"), name="privacy_policy"),
    path("terms", TemplateView.as_view(template_name="terms_of_service.html"), name="terms"),
    path("terms/", TemplateView.as_view(template_name="terms_of_service.html"), name="terms_slash"),
    path("about", TemplateView.as_view(template_name="about_us.html"), name="about_us"),
    path("llms.txt", TemplateView.as_view(template_name="llms.txt", content_type="text/plain; charset=utf-8"), name="llms_txt"),

    # Cours de langues
    path("anglais/",     include("EnglishPrepApp.urls",    namespace="englishprep")),
    path("allemand/",    include("GermanPrepApp.urls",     namespace="germanprep")),
    path("italien/",     include("italian_courses.urls",   namespace="italian_courses")),
    path("prep/",        include("preparation_tests.urls", namespace="preparation_tests")),

    # ── E-Shelle Allemagne — Hub immigration / Ausbildung / Lebenslauf ──
    path("allemagne/opportunites/", include("germany_opportunities.urls", namespace="germany_opportunities")),
    path("allemagne/mon-cv/",       include("lebenslauf.urls",            namespace="lebenslauf")),
    path("allemagne/chancenkarte/", _allemagne_chancenkarte,              name="allemagne_chancenkarte"),
    path("allemagne/contrat-ausbildung/", _allemagne_contrat_ausbildung,  name="allemagne_contrat_ausbildung"),
    path("allemagne/sw.js",         TemplateView.as_view(template_name="allemagne/sw.js", content_type="application/javascript"), name="allemagne_sw_js"),
    path("allemagne/",              _allemagne_hub,                       name="allemagne_hub"),

    # ── E-Shelle Canada — Hub immigration / Offres / CV Canadien ───────
    path("canada/", include("canada_resume.journey_urls")),
    path("canada/mon-cv/",          include("canada_resume.urls",         namespace="canada_resume")),
    path("canada/",                 _canada_landing,                      name="canada_landing"),

    # Immobilier Cameroun
    path("immobilier/", include("immobilier_cameroun.urls", namespace="immobilier")),

    # Auto Cameroun
    path("auto/", include("auto_cameroun.urls", namespace="auto")),
    path("auto-ecole/", include("auto_ecole.urls", namespace="auto_ecole")),

    # Annonces Cam (marketplace généraliste)
    path("annonces/", include("annonces_cam.urls", namespace="annonces")),

    # ── E-Shelle Love — Rencontres ────────────────────────────────
    path("rencontres/", include("rencontres.urls", namespace="rencontres")),

    # ── E-Shelle Agro — Marketplace Agroalimentaire Africaine ────────
    path("agro/", include("agro.urls", namespace="agro")),

    # ── EduCam Pro — Plateforme E-Learning ───────────────────────────
    path("edu/", include("edu_platform.urls", namespace="edu")),

    # ── E-Shelle Resto — Découverte de restaurants au Cameroun ───────
    path("resto/", include("resto.urls", namespace="resto")),

    # ── Njangi Digital — Tontine & Fond commun numérique ─────────────
    path("njangi/", include("njangi.urls", namespace="njangi")),
    # ── SalonHub — Gestion de salons & rendez-vous ───────────────────
    path("salons/", include("salonhub.salons.urls", namespace="salons")),
    path("salonhub/dashboard/", include("salonhub.dashboard.urls", namespace="salonhub_dashboard")),
    path("salonhub/accounts/", include("salonhub.accounts.urls", namespace="salonhub_accounts")),
    path("salonhub/rdv/", include("salonhub.bookings.urls", namespace="bookings")),

    # ── AdGen — Générateur de publicités IA ──────────────────────────
    path("pub/", include("adgen.urls", namespace="adgen")),

    # ── E-Shelle Gaz — Livraison de gaz domestique ───────────────────
    path("gaz/", include("gaz.urls", namespace="gaz")),

    # ── E-Shelle Pharma — Annuaire pharmacies & médicaments ─────────
    path("pharma/", include("pharma.urls", namespace="pharma")),

    # ── E-Shelle Pressing — Pressing & Blanchisserie ─────────────────
    path("pressing/", include("pressing.urls", namespace="pressing")),

    # ── E-Shelle Jobs — Emplois, stages & missions ───────────────────
    path("jobs/", include("jobs.urls", namespace="jobs")),

    # ── E-Shelle Transport — Covoiturage & trajets interurbains ───────
    path("transport/", include("transport_core.urls", namespace="transport")),

    # ── E-Shelle Santé — Produits santé & professionnels ──────────────
    path("sante/", include("sante.urls", namespace="sante")),

    # ── E-Shelle AI — Agent Intelligent Central ───────────────────────
    path("ai/", include("e_shelle_ai.urls", namespace="eshelle_ai")),
    path("chat/", include("chat.urls", namespace="chat")),
    path("business/campagnes/", whatsapp_agent_views.business_campaigns, name="business_whatsapp_campaigns"),
    path(
        "business/campagnes/audience/",
        whatsapp_agent_views.api_business_campaign_audience,
        name="business_whatsapp_campaign_audience",
    ),
    path("special-offer/", business_views.special_offer, name="provider_special_offer"),
    path("business/", include("business.urls", namespace="business")),
    path("api/tech-provider/status", whatsapp_commerce_views.tech_provider_status, name="tech_provider_status"),
    path("b/<slug:public_slug>/", business_views.public_profile, name="business_public_short"),
    path("b/<slug:public_slug>/catalogue/", business_public_directory.public_catalogue, name="business_public_catalogue"),
    path("b/<slug:public_slug>/catalogue/page/<int:page>/", business_public_directory.public_catalogue, name="business_public_catalogue_page"),
    path("b/<slug:public_slug>/commander/", business_public_directory.restaurant_order, name="business_restaurant_order"),
    path("ref/<str:ref_code>/", views_affiliate.ref_redirect, name="public_ref_redirect"),

    # ── Facebook Agent IA — Dashboard auto-publication ────────────────
    path("facebook-agent/", include("facebook_agent.urls", namespace="facebook_agent")),

    # ── WhatsApp Agent IA — Campagnes Meta WhatsApp Business ──────────
    path("r/<str:short_code>/", whatsapp_agent_views.campaign_redirect, name="campaign_redirect"),
    path("whatsapp/", include("whatsapp_agent.urls", namespace="whatsapp_agent")),
    path("api/whatsapp/", include("whatsapp_agent.urls", namespace="whatsapp_agent_api")),
    path("whatsapp-commerce/", include("whatsapp_commerce.urls", namespace="whatsapp_commerce")),

    # ── Agent Commercial IA — Prospection & ventes prestataires ──────
    path("commercial-agent/", include("commercial_agent.urls", namespace="commercial_agent")),

    # ── Phone OCR Agent — Extraction locale de numeros depuis captures ─
    path("phone-ocr/", include("phone_ocr_agent.urls", namespace="phone_ocr_agent")),

    # ── SEO Agent IA — Audit & referencement naturel ────────────────
    path("seo/", include("seo_agent.urls", namespace="seo_agent")),
    path("robots.txt", seo_views.robots_txt, name="robots_txt"),
    path("sitemap.xml", seo_views.sitemap_xml, name="sitemap_xml"),
    path("sitemap-produits.xml", seo_views.product_sitemap_index, name="product_sitemap_index"),
    path("sitemap-produits-<int:page>.xml", seo_views.product_sitemap_page, name="product_sitemap_page"),
    re_path(r"^(?P<key>[A-Za-z0-9-]{8,128})\.txt$", seo_views.indexnow_key_file, name="indexnow_key_file"),

    # ── Audio Studio IA — voix-off et musiques pour video ───────────
    path("audio-studio/", include("audio_studio.urls", namespace="audio_studio")),

    # ── LEBELAGE Importer — test local et import Shopify ─────────────
    path("lebelage-importer/", include("lebelage_importer.urls", namespace="lebelage_importer")),

    # ── Shelle Premium — Formulaire public et dashboard staff ───────
    path("", include("shelle_premium.urls", namespace="shelle_premium")),

    # ── TIBO — Boutique dropshipping premium Canada ───────────────────
    path("tibo/", include("apps.tibo.urls", namespace="tibo")),
    path("api/tibo/", include("apps.tibo.api.urls", namespace="tibo_api")),

    # ── Artist Hub (Group Opus / Casting Fashion Week Douala) ─────────
    path("artist-hub/", include("artist_hub.urls", namespace="artist_hub")),

    # ── OCD LIVE — Réservez votre passage en direct & Vendez sur E-Shelle ──
    path("ocd-live/", include("ocd_live.urls", namespace="ocd_live")),


    # Page d'accueil
    path("actualites/", morning_news, name="business_news"),
    path("", home_view, name="home"),
    path("exemple-fiche/", TemplateView.as_view(template_name="business/home_listing_demo.html"), name="home_listing_demo"),
    path("agents-ia/", public_agent_catalogue, name="public_agents"),
    path("restaurant/", business_views.restaurant_landing, name="restaurant_landing"),
    path("restaurants/", business_views.restaurant_directory, name="restaurant_directory"),
    path("vendeur-whatsapp/", business_views.whatsapp_seller_landing, name="whatsapp_seller_landing"),
    path("on-fait-ta-fiche/", business_views.done_for_you_landing, name="done_for_you_landing"),
    path("boutique-en-ligne/", TemplateView.as_view(template_name="business/shop_landing.html"), name="shop_landing"),
    path("centres-de-soutien/", business_views.education_landing, name="education_landing"),
    path("video-publicitaire/", video_ads_landing, name="video_ads_landing"),
    path("campagnes-whatsapp-sms/", TemplateView.as_view(template_name="business/message_campaigns_landing.html"), name="message_campaigns_landing"),
    path("creation-saas/", TemplateView.as_view(template_name="business/saas_landing.html"), name="saas_landing"),
    path("produits-services/", products_services_view, name="products_services"),
    path("presentation/", presentation_view, name="presentation"),
    path("immigration/", immigration_view, name="immigration"),
    path("applications/", TemplateView.as_view(template_name="applications.html"), name="applications"),
    path("marketing/", marketing_view, name="marketing"),
    path("formation/", formation_view, name="formation"),
    path("tarifs/", tarifs_view, name="tarifs"),
]


if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
