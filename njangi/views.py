"""
Njangi+ — Vues
"""
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect
from django.views.generic import TemplateView, DetailView, CreateView, ListView, View
from django.db import transaction
from django.db.models import F, OuterRef, Q, Subquery
from django.http import Http404, HttpResponse, HttpResponseForbidden
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache

from .closing import answer_review, closing_preview, review_matches
from .models import AuditLog, Group, Membership, Session, Contribution, FundDeposit, Loan, LoanRepayment, Notification, SessionStatement, StatementReview, SubscriptionRequest
from .forms import GroupCreateForm, JoinGroupForm, LoanRequestForm, DepositCreateForm, ContributionPayForm, RepaymentForm, SessionFinancialForm


def session_amount(value):
    from decimal import Decimal, InvalidOperation
    try:
        amount = Decimal(value or "")
        if not amount.is_finite() or amount <= 0 or amount != amount.to_integral_value() or amount >= 10 ** 14:
            raise ValueError
        return amount
    except (InvalidOperation, ValueError):
        raise ValueError("Saisissez un montant entier positif en FCFA.")


# ── Mixins ────────────────────────────────────────────────────────────────────

class MembershipRequiredMixin(LoginRequiredMixin):
    """Vérifie que l'utilisateur est membre du groupe passé en URL (slug)."""

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        slug = kwargs.get("slug")
        if slug:
            self.group = get_object_or_404(Group, slug=slug)
            self.membership = get_object_or_404(Membership, group=self.group, user=request.user, is_active=True)
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        if hasattr(self, "group"):
            ctx["group"] = self.group
            ctx["membership"] = self.membership
        return ctx


class BureauRequiredMixin(MembershipRequiredMixin):
    """Restreint aux membres du bureau (président, trésorier, secrétaire)."""

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        self.group = get_object_or_404(Group, slug=kwargs.get("slug"))
        self.membership = get_object_or_404(Membership, group=self.group, user=request.user, is_active=True)
        if not self.membership.is_bureau:
            messages.error(request, "Accès réservé au bureau du groupe.")
            return redirect("njangi:member_dashboard")
        session_pk = kwargs.get("session_pk") or (kwargs.get("pk") if self.lock_session else None)
        if request.method == "POST" and session_pk is not None:
            with transaction.atomic():
                get_object_or_404(Session.objects.select_for_update(), pk=session_pk, group=self.group)
                return super().dispatch(request, *args, **kwargs)
        return super().dispatch(request, *args, **kwargs)

    lock_session = False


@method_decorator(never_cache, name="dispatch")
class AssistantView(MembershipRequiredMixin, TemplateView):
    template_name = "njangi/assistant.html"

    def post(self, request, *args, **kwargs):
        return self.get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        from .assistants import AssistantContext, available_assistants, match_assistant

        ctx = super().get_context_data(**kwargs)
        options = self.request.POST if self.request.method == "POST" else self.request.GET
        today = timezone.localdate()
        sessions = self.group.sessions.exclude(status="cancelled")
        requested_session = options.get("seance", "")
        if requested_session:
            if not requested_session.isascii() or not requested_session.isdecimal() or len(requested_session) > 18:
                raise Http404
            session = get_object_or_404(sessions, pk=requested_session)
        else:
            session = (
                sessions.filter(status="in_progress").first()
                or sessions.filter(status="planned", date__gte=today).order_by("date", "pk").first()
                or sessions.filter(status="completed").first()
            )
        session_options = list(sessions[:30])
        if session and session not in session_options:
            session_options.insert(0, session)

        assistants = available_assistants(self.membership)
        question = self.request.POST.get("question", "").strip()[:160]
        topic = options.get("theme")
        selected = next((assistant for assistant in assistants if assistant.key == topic), None)
        if question:
            selected = match_assistant(question, assistants)
        elif selected is None and not topic:
            selected = assistants[0]
        ctx.update({
            "assistants": assistants,
            "selected_assistant": selected,
            "selected_session": session,
            "session_options": session_options,
            "question": question,
            "result": selected.handler(AssistantContext(self.membership, session, today)) if selected else {},
        })
        return ctx


class AssistantReminderView(BureauRequiredMixin, View):
    def post(self, request, slug, pk):
        from .assistants import send_contribution_reminders
        from django.urls import reverse

        if request.POST.get("confirm") == "on":
            count = send_contribution_reminders(self.group, pk)
            if count is None:
                raise Http404
            if count:
                messages.success(request, f"Rappels publiés dans l’espace Njangi de {count} membre(s).")
            else:
                messages.info(request, "Aucun nouveau rappel de cotisation à publier pour cette séance.")
        else:
            messages.error(request, "Confirmez la publication des rappels dans Mon espace Njangi.")
        return redirect(reverse("njangi:assistant", kwargs={"slug": slug}) + f"?theme=rappels&seance={pk}")


# ── Pages publiques ───────────────────────────────────────────────────────────

class LandingView(TemplateView):
    template_name = "njangi/landing.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["features"] = [
            {
                "icon": "💰",
                "title": "Cotisations suivies",
                "desc": "Chaque membre, chaque séance et chaque paiement sont tracés clairement, sans cahier papier.",
            },
            {
                "icon": "🏆",
                "title": "Gestion des mains",
                "desc": "Planifiez les bénéficiaires, ouvrez les séances et clôturez les réunions avec les bons montants.",
            },
            {
                "icon": "🏦",
                "title": "Fond commun",
                "desc": "Séparez tontine, dépôts, prêts, remboursements, intérêts et réserve de sécurité.",
            },
            {
                "icon": "📋",
                "title": "Prêts aux membres",
                "desc": "Demande, approbation, décaissement, remboursement et garant sont gérés dans le même espace.",
            },
            {
                "icon": "📄",
                "title": "Rapports PDF",
                "desc": "Exportez les relevés membres et l'état du fond commun pour rassurer tout le bureau.",
            },
            {
                "icon": "🔍",
                "title": "Audit & réconciliation",
                "desc": "Le président et le trésorier voient qui a fait quoi, quand, et où se trouve chaque écart.",
            },
        ]
        ctx["demo_group"] = (
            Group.objects.filter(slug="reunion-demo-e-shelle").first()
            or Group.objects.filter(status="active").order_by("-created_at").first()
        )
        if self.request.user.is_authenticated:
            ctx["memberships"] = Membership.objects.filter(
                user=self.request.user, is_active=True
            ).select_related("group")
        return ctx


class GroupDetailView(DetailView):
    model = Group
    template_name = "njangi/group_detail.html"
    context_object_name = "group"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        group = self.object
        ctx["members"] = group.memberships.filter(is_active=True).select_related("user")
        ctx["recent_sessions"] = group.sessions.order_by("-date")[:5]
        ctx["active_loans"] = Loan.objects.filter(membership__group=group, status="active").select_related("membership__user")
        if self.request.user.is_authenticated:
            ctx["my_membership"] = Membership.objects.filter(
                group=group, user=self.request.user, is_active=True
            ).first()
        return ctx


class JoinGroupView(LoginRequiredMixin, View):
    template_name = "njangi/join.html"

    def get(self, request):
        from django.shortcuts import render
        return render(request, self.template_name, {"form": JoinGroupForm()})

    def post(self, request):
        messages.error(
            request,
            "L'adhésion par code d'invitation est désactivée pour des raisons de sécurité. "
            "Veuillez demander au créateur du groupe de vous ajouter."
        )
        return redirect("njangi:member_dashboard")



class CreateGroupView(LoginRequiredMixin, CreateView):
    model = Group
    form_class = GroupCreateForm
    template_name = "njangi/group_form.html"

    def form_valid(self, form):
        group = form.save(commit=False)
        group.created_by = self.request.user
        group.save()
        Membership.objects.create(
            user=self.request.user,
            group=group,
            role="president",
            hand_order=1,
            is_active=True,
        )
        messages.success(self.request, f"Groupe « {group.name} » créé avec succès !")
        return redirect("njangi:bureau_dashboard", slug=group.slug)


# ── Dashboard membre ──────────────────────────────────────────────────────────

class MemberDashboardView(LoginRequiredMixin, TemplateView):
    template_name = "njangi/member/dashboard.html"

    def get_context_data(self, **kwargs):
        from njangi.models.wallet import MemberMonthlyStatement

        ctx = super().get_context_data(**kwargs)
        memberships = list(Membership.objects.filter(
            user=self.request.user, is_active=True
        ).select_related("group"))
        membership_ids = [m.id for m in memberships]

        latest_statements = {}
        statements = MemberMonthlyStatement.objects.filter(
            membership_id__in=membership_ids
        ).select_related("monthly_record").order_by(
            "-monthly_record__year", "-monthly_record__month"
        )
        for stmt in statements:
            if stmt.membership_id not in latest_statements:
                latest_statements[stmt.membership_id] = stmt

        for membership in memberships:
            membership.latest_session = membership.group.sessions.order_by("-date").first()
            membership.latest_monthly_statement = latest_statements.get(membership.id)

        ctx["memberships"] = memberships
        ctx["my_active_loans"] = Loan.objects.filter(
            membership__in=memberships, status="active"
        ).select_related("membership__group")
        ctx["unread_count"] = Notification.objects.filter(
            membership__user=self.request.user, is_read=False
        ).count()
        return ctx


class MemberContributionsView(LoginRequiredMixin, TemplateView):
    template_name = "njangi/member/contributions.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        memberships = Membership.objects.filter(user=self.request.user, is_active=True)
        ctx["contributions"] = Contribution.objects.filter(
            membership__in=memberships
        ).select_related("session", "membership__group").order_by("-session__date")[:50]
        return ctx


class MemberLoansView(LoginRequiredMixin, TemplateView):
    template_name = "njangi/member/loans.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        memberships = Membership.objects.filter(user=self.request.user, is_active=True)
        ctx["loans"] = Loan.objects.filter(
            membership__in=memberships
        ).select_related("membership__group").order_by("-requested_at")
        return ctx


class LoanRequestView(LoginRequiredMixin, View):
    template_name = "njangi/member/loan_request.html"

    def get(self, request):
        from django.shortcuts import render
        return render(request, self.template_name, {
            "form": LoanRequestForm(user=request.user),
        })

    def post(self, request):
        from django.shortcuts import render
        form = LoanRequestForm(request.POST, user=request.user)
        if form.is_valid():
            loan = form.save(commit=False)
            loan.interest_rate = loan.membership.group.fund_loan_rate
            loan.save()
            messages.success(request, "Votre demande de prêt a été soumise au bureau.")
            return redirect("njangi:member_loans")
        return render(request, self.template_name, {"form": form})


class MemberDepositsView(LoginRequiredMixin, TemplateView):
    template_name = "njangi/member/deposits.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        memberships = Membership.objects.filter(user=self.request.user, is_active=True)
        ctx["deposits"] = FundDeposit.objects.filter(
            membership__in=memberships
        ).select_related("membership__group").order_by("-deposited_at")
        return ctx


class DepositCreateView(LoginRequiredMixin, View):
    template_name = "njangi/member/deposit_form.html"

    def get(self, request):
        from django.shortcuts import render
        return render(request, self.template_name, {
            "form": DepositCreateForm(user=request.user)
        })

    def post(self, request):
        from django.shortcuts import render
        form = DepositCreateForm(request.POST, user=request.user)
        if form.is_valid():
            deposit = form.save(commit=False)
            deposit.interest_rate = deposit.membership.group.fund_deposit_rate
            deposit.save()
            from .models import FundTransaction
            FundTransaction.objects.create(
                group=deposit.membership.group,
                type="deposit_in",
                amount=deposit.amount,
                description=f"Dépôt fond commun — {request.user}",
                reference_deposit=deposit,
                created_by=request.user,
            )
            messages.success(request, "Dépôt enregistré avec succès !")
            return redirect("njangi:member_deposits")
        return render(request, self.template_name, {"form": form})


class DepositWithdrawView(LoginRequiredMixin, View):
    def post(self, request, pk):
        deposit = get_object_or_404(FundDeposit, pk=pk, membership__user=request.user, status="active")
        deposit.withdraw(user=request.user)
        messages.success(
            request,
            f"Retrait effectué : {int(deposit.withdrawn_amount):,} FCFA "
            f"(dont {int(deposit.interest_earned):,} FCFA d'intérêts)."
        )
        return redirect("njangi:member_deposits")


@method_decorator(never_cache, name="dispatch")
class MemberNotificationsView(LoginRequiredMixin, TemplateView):
    template_name = "njangi/member/notifications.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        memberships = Membership.objects.filter(user=self.request.user, is_active=True)
        statement = SessionStatement.objects.filter(
            session_id=OuterRef("reference_session_id"), membership_id=OuterRef("membership_id"),
        )
        notifications = Notification.objects.filter(
            membership__in=memberships
        ).annotate(statement_id=Subquery(statement.values("pk")[:1])).select_related("membership__group").order_by("-created_at")[:60]
        Notification.objects.filter(
            membership__in=memberships, is_read=False
        ).update(is_read=True, read_at=timezone.now())
        ctx["notifications"] = notifications
        return ctx


class MemberStatementsMixin(LoginRequiredMixin):
    def get_queryset(self):
        return SessionStatement.objects.filter(
            membership__user=self.request.user, membership__is_active=True,
            session__group_id=F("membership__group_id"), session__status="completed",
        ).select_related("session__group")


@method_decorator(never_cache, name="dispatch")
class MemberSessionStatementsView(MemberStatementsMixin, ListView):
    template_name = "njangi/member/statements.html"
    context_object_name = "statements"
    paginate_by = 24


@method_decorator(never_cache, name="dispatch")
class MemberSessionStatementView(MemberStatementsMixin, TemplateView):
    template_name = "njangi/member/statement.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        statement = get_object_or_404(self.get_queryset(), pk=self.kwargs["pk"])
        reviews = {review.line_key: review for review in statement.reviews.all()}
        ctx["statement"] = statement
        ctx["entries"] = [{**row, "review": reviews.get(row["key"])} for row in statement.rows]
        return ctx

    @transaction.atomic
    def post(self, request, pk):
        statement = get_object_or_404(self.get_queryset(), pk=pk)
        line_key = request.POST.get("line_key", "")
        if not any(row["key"] == line_key for row in statement.rows):
            raise Http404
        question = request.POST.get("question", "").strip()
        if not question or len(question) > 1500:
            messages.error(request, "Saisissez une demande de 1 à 1 500 caractères.")
        else:
            review, created = StatementReview.objects.get_or_create(
                statement=statement, line_key=line_key, defaults={"question": question},
            )
            if created:
                AuditLog.log(
                    statement.session.group, "other", "Demande de vérification d’un relevé.",
                    user=request.user, model_name="StatementReview", object_id=review.pk,
                )
                messages.success(request, "Votre demande a été transmise au bureau.")
            else:
                messages.info(request, "Une demande est déjà enregistrée pour cette opération.")
        return redirect("njangi:member_session_statement", pk=pk)


@method_decorator(never_cache, name="dispatch")
class BureauStatementReviewsView(BureauRequiredMixin, ListView):
    template_name = "njangi/bureau/statement_reviews.html"
    context_object_name = "reviews"
    paginate_by = 24

    def get_queryset(self):
        return StatementReview.objects.filter(
            statement__session__group=self.group, statement__membership__group=self.group,
        ).select_related(
            "statement__session", "statement__membership__user", "answered_by",
        ).order_by(F("answered_at").asc(nulls_first=True), "-created_at", "-pk")

    def post(self, request, slug, pk=None):
        review = get_object_or_404(self.get_queryset(), pk=pk)
        response = request.POST.get("response", "").strip()
        if not response or len(response) > 2000:
            messages.error(request, "Saisissez une réponse de 1 à 2 000 caractères.")
        elif answer_review(review, request.user, response):
            messages.success(request, "Réponse enregistrée dans le relevé du membre.")
        else:
            messages.info(request, "Le bureau a déjà répondu à cette demande.")
        return redirect("njangi:bureau_statement_reviews", slug=slug)

# ── Bureau ────────────────────────────────────────────────────────────────────

class BureauDashboardView(BureauRequiredMixin, TemplateView):
    template_name = "njangi/bureau/dashboard.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        group = self.group
        ctx["pending_loans_count"] = Loan.objects.filter(membership__group=group, status="pending").count()
        ctx["active_loans"] = Loan.objects.filter(membership__group=group, status="active")
        ctx["next_session"] = group.sessions.filter(status__in=("planned", "in_progress")).first()
        ctx["recent_transactions"] = group.fund_transactions.order_by("-created_at")[:10]
        return ctx


@method_decorator(never_cache, name="dispatch")
class BureauMonthlyView(BureauRequiredMixin, TemplateView):
    template_name = "njangi/bureau/monthly.html"

    def get(self, request, *args, **kwargs):
        from .monthly import monthly_csv

        if request.GET.get("format") == "csv":
            if not self.group.has_plus:
                return HttpResponseForbidden("L’export mensuel est réservé aux groupes Njangi Plus.")
            return monthly_csv(self.get_context_data(**kwargs)["summary"])
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        from .monthly import month_start, monthly_summary
        from .premium import PRICE

        ctx = super().get_context_data(**kwargs)
        ctx["summary"] = monthly_summary(self.group, month_start(self.request.GET.get("mois")))
        ctx["price"] = PRICE
        return ctx


class BureauMembersView(BureauRequiredMixin, TemplateView):
    template_name = "njangi/bureau/members.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["members"] = self.group.memberships.filter(is_active=True).select_related("user")
        return ctx

    def post(self, request, *args, **kwargs):
        group = self.group
        
        action = request.POST.get("action", "add_existing")
        
        if action == "create_virtual":
            first_name = request.POST.get("first_name", "").strip()
            last_name = request.POST.get("last_name", "").strip()
            whatsapp = request.POST.get("whatsapp", "").strip()
            
            if not (first_name and last_name):
                messages.error(request, "Veuillez saisir le prénom et le nom du membre virtuel.")
                return redirect("njangi:bureau_members", slug=group.slug)
                
            # Vérifier la limite du plan
            if not group.can_add_member:
                messages.warning(
                    request,
                    f"Le groupe « {group.name} » a atteint la limite de son plan "
                    f"({group.plan_config['max_members']} membres). "
                    f"Le président doit passer à un plan supérieur."
                )
                return redirect("njangi:bureau_members", slug=group.slug)

            import uuid
            from django.contrib.auth import get_user_model
            User = get_user_model()
            
            # Créer l'utilisateur virtuel
            unique_id = uuid.uuid4().hex[:8]
            username = f"virtual_{first_name.lower()}_{last_name.lower()}_{unique_id}"
            email = f"{username}@virtual.e-shelle.com"
            
            from django.db import transaction
            try:
                with transaction.atomic():
                    new_user = User.objects.create_user(
                        username=username,
                        email=email,
                        first_name=first_name,
                        last_name=last_name,
                        password=uuid.uuid4().hex,
                        whatsapp=whatsapp
                    )
                    # Créer le profil
                    from accounts.models import UserProfile
                    UserProfile.objects.create(user=new_user, telephone=whatsapp)
                    
                    # Créer le membership
                    Membership.objects.create(user=new_user, group=group, is_active=True)
                    
                messages.success(request, f"Membre virtuel « {first_name} {last_name} » créé et ajouté avec succès.")
            except Exception as e:
                messages.error(request, f"Erreur lors de la création : {str(e)}")
                
            return redirect("njangi:bureau_members", slug=group.slug)

        # Action par défaut : ajouter un utilisateur existant
        identifier = request.POST.get("username_or_email", "").strip()
        if not identifier:
            messages.error(request, "Veuillez saisir un nom d'utilisateur ou un email.")
            return redirect("njangi:bureau_members", slug=group.slug)

        from django.contrib.auth import get_user_model
        from django.db.models import Q
        User = get_user_model()
        user_to_add = User.objects.filter(Q(username__iexact=identifier) | Q(email__iexact=identifier)).first()

        if not user_to_add:
            messages.error(request, f"Utilisateur « {identifier} » introuvable.")
            return redirect("njangi:bureau_members", slug=group.slug)

        # Vérifier si déjà membre
        existing = Membership.objects.filter(user=user_to_add, group=group).first()
        if existing:
            if existing.is_active:
                messages.info(request, f"{user_to_add.get_full_name() or user_to_add.username} est déjà membre de ce groupe.")
            else:
                # Réactiver le membre s'il était inactif
                if not group.can_add_member:
                    messages.warning(
                        request,
                        f"Le groupe « {group.name} » a atteint la limite de son plan "
                        f"({group.plan_config['max_members']} membres). "
                        f"Le président doit passer à un plan supérieur."
                    )
                    return redirect("njangi:bureau_members", slug=group.slug)
                existing.is_active = True
                existing.save()
                messages.success(request, f"{user_to_add.get_full_name() or user_to_add.username} a été réactivé(e) dans le groupe.")
            return redirect("njangi:bureau_members", slug=group.slug)

        # Vérifier la limite du plan
        if not group.can_add_member:
            messages.warning(
                request,
                f"Le groupe « {group.name} » a atteint la limite de son plan "
                f"({group.plan_config['max_members']} membres). "
                f"Le président doit passer à un plan supérieur."
            )
            return redirect("njangi:bureau_members", slug=group.slug)

        # Créer le membership
        Membership.objects.create(user=user_to_add, group=group, is_active=True)
        messages.success(request, f"{user_to_add.get_full_name() or user_to_add.username} a été ajouté(e) avec succès au groupe.")
        return redirect("njangi:bureau_members", slug=group.slug)


class BureauSessionsView(BureauRequiredMixin, TemplateView):
    template_name = "njangi/bureau/sessions.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["sessions"] = self.group.sessions.order_by("-date")[:30]
        return ctx


class SessionCreateView(BureauRequiredMixin, View):
    template_name = "njangi/bureau/session_form.html"

    def get(self, request, slug):
        from django.shortcuts import render
        from .forms import SessionCreateForm
        return render(request, self.template_name, {
            "form": SessionCreateForm(group=self.group),
            "group": self.group,
            "membership": self.membership,
        })

    def post(self, request, slug):
        from django.shortcuts import render
        from .forms import SessionCreateForm
        form = SessionCreateForm(request.POST, group=self.group)
        if form.is_valid():
            session = form.save(commit=False)
            session.group = self.group
            session.cycle = self.group.current_cycle
            session.created_by = request.user
            session.save()
            members = self.group.memberships.filter(is_active=True)
            Contribution.objects.bulk_create([
                Contribution(
                    membership=m,
                    session=session,
                    amount_due=self.group.contribution_amount,
                )
                for m in members
            ])
            messages.success(request, f"Séance #{session.session_number} créée avec {members.count()} cotisations.")
            return redirect("njangi:session_detail", slug=slug, pk=session.pk)
        return render(request, self.template_name, {"form": form, "group": self.group, "membership": self.membership})


class SessionDetailView(BureauRequiredMixin, TemplateView):
    template_name = "njangi/bureau/session_detail.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        session = get_object_or_404(Session, pk=self.kwargs["pk"], group=self.group)
        
        # S'assurer que tous les membres actifs du groupe ont un enregistrement de cotisation pour cette seance
        members = session.group.memberships.filter(is_active=True)
        existing_mids = set(session.contributions.values_list("membership_id", flat=True))
        missing_members = [m for m in members if m.id not in existing_mids]
        if missing_members and session.status in ("planned", "in_progress"):
            with transaction.atomic():
                session = Session.objects.select_for_update().get(pk=session.pk)
                if session.status in ("planned", "in_progress"):
                    Contribution.objects.bulk_create([
                        Contribution(membership=m, session=session, amount_due=self.group.contribution_amount)
                        for m in missing_members
                    ], ignore_conflicts=True)

        ctx["session"] = session
        ctx["contributions"] = session.contributions.select_related("membership__user").order_by("membership__hand_order")
        ctx["pay_form"] = ContributionPayForm()
        ctx["loan_depositors"] = FundDeposit.objects.filter(
            membership__group=self.group,
            status="active"
        ).select_related("membership__user")
        ctx["active_loans"] = Loan.objects.filter(membership__group=self.group, status="active").select_related("membership__user")
        ctx["borrowers"] = Loan.objects.filter(membership__group=self.group, status="active").select_related("membership__user")
        ctx["loans"] = Loan.objects.filter(membership__group=self.group).select_related("membership__user")
        ctx["pending_loans_session"] = Loan.objects.filter(membership__group=self.group, status="pending").select_related("membership__user")
        ctx["approved_loans_session"] = Loan.objects.filter(membership__group=self.group, status="approved").select_related("membership__user")
        ctx["financial_form"] = SessionFinancialForm(instance=session, group=self.group)
        from dateutil.relativedelta import relativedelta
        interval = {"weekly": {"days": 7}, "biweekly": {"days": 15},
                    "monthly": {"months": 1}, "quarterly": {"months": 3}}
        ctx["default_loan_due_date"] = session.loan_due_date or (
            session.date + relativedelta(**interval.get(self.group.frequency, {"months": 1}))
        )

        # Passer les éléments riches pour le rapport / affichage
        ctx["group_members"] = self.group.memberships.filter(is_active=True).select_related("user").order_by("user__first_name", "user__username")
        ctx["loans_disbursed_session"] = session.loans_granted.select_related("membership__user").all()
        ctx["session_absentees"] = session.contributions.filter(presence="absent").select_related("membership__user")
        ctx["session_penalties"] = session.contributions.filter(penalty_amount__gt=0).select_related("membership__user")
        ctx["session_repayments"] = session.repayments_made
        ctx["session_deposits"] = session.deposits.select_related("membership__user").all()
        ctx["session_beneficiaries"] = session.session_beneficiaries.select_related("membership__user").all()
        ctx["session_base_funds"] = session.base_fund_deposits.select_related("membership__user").all()
        ctx["session_base_funds_total"] = sum(bf.amount for bf in ctx["session_base_funds"])
        return ctx


class SessionFinancialUpdateView(BureauRequiredMixin, View):
    lock_session = True

    def post(self, request, slug, pk):
        session = get_object_or_404(Session, pk=pk, group=self.group)
        form = SessionFinancialForm(request.POST, instance=session, group=self.group)
        if form.is_valid():
            form.save()
            messages.success(request, "Propositions et rapport de séance enregistrés.")
        else:
            messages.error(request, "Veuillez corriger les erreurs du formulaire de finances de la séance.")
            from django.shortcuts import render
            view = SessionDetailView()
            view.setup(request, slug=slug, pk=pk)
            view.group, view.membership = self.group, self.membership
            context = view.get_context_data()
            context["financial_form"] = form
            return render(request, view.template_name, context, status=400)
        return redirect("njangi:session_detail", slug=slug, pk=pk)


class SessionDirectLoanView(BureauRequiredMixin, View):
    def post(self, request, slug, session_pk):
        from decimal import Decimal
        from datetime import datetime
        from django.db import transaction
        from njangi.models.loan import Loan
        from njangi.models.session import Session
        from njangi.models.group import Membership

        session = get_object_or_404(Session, pk=session_pk, group=self.group, status__in=("planned", "in_progress"))
        membership_pk = request.POST.get("membership_pk")
        amount_str = request.POST.get("amount")
        total_due_str = request.POST.get("total_due")
        due_date_str = request.POST.get("due_date")

        if not (membership_pk and amount_str and total_due_str and due_date_str):
            messages.error(request, "Veuillez remplir tous les champs du prêt accordé.")
            return redirect("njangi:session_detail", slug=slug, pk=session_pk)

        try:
            membership = get_object_or_404(Membership, pk=membership_pk, group=self.group, is_active=True)
            amount = session_amount(amount_str)
            total_due = session_amount(total_due_str)
            due_date = datetime.strptime(due_date_str, "%Y-%m-%d").date()
            if total_due < amount:
                raise ValueError("Le total à rembourser ne peut pas être inférieur au prêt.")
            if due_date < session.date:
                raise ValueError("La date limite doit être égale ou postérieure à la séance.")
            total_interest = total_due - amount

            with transaction.atomic():
                # Calculer la durée en mois estimée
                duration_months = max(1, (due_date - session.date).days // 30)

                # Créer le prêt approuvé
                loan = Loan.objects.create(
                    membership=membership,
                    session=session,
                    amount_requested=amount,
                    amount_approved=amount,
                    interest_rate=self.group.fund_loan_rate,
                    duration_months=duration_months,
                    total_interest=total_interest,
                    total_due=total_due,
                    status="approved",
                )
                
                # Décaisser le prêt (crée le mouvement FundTransaction lié à cette séance)
                loan.disburse(user=request.user)
                
                # Forcer la date butoire exacte sélectionnée par le bureau
                loan.due_date = due_date
                loan.save()

            messages.success(request, f"Prêt de {loan.formatted_amount} accordé et décaissé à {membership.user.get_full_name() or membership.user.username}.")
        except Exception as e:
            messages.error(request, f"Erreur lors de l'enregistrement du prêt : {str(e)}")

        return redirect("njangi:session_detail", slug=slug, pk=session_pk)


class SessionDirectDepositView(BureauRequiredMixin, View):
    def post(self, request, slug, session_pk):
        from decimal import Decimal
        from django.db import transaction
        from njangi.models.fund import FundDeposit, FundTransaction
        from njangi.models.session import Session
        from njangi.models.group import Membership

        session = get_object_or_404(Session, pk=session_pk, group=self.group, status__in=("planned", "in_progress"))
        membership_pk = request.POST.get("membership_pk")
        amount_str = request.POST.get("amount")

        if not (membership_pk and amount_str):
            messages.error(request, "Veuillez remplir tous les champs du dépôt de main levée.")
            return redirect("njangi:session_detail", slug=slug, pk=session_pk)

        try:
            membership = get_object_or_404(Membership, pk=membership_pk, group=self.group, is_active=True)
            amount = session_amount(amount_str)

            with transaction.atomic():
                # Créer le dépôt de main levée
                deposit = FundDeposit.objects.create(
                    membership=membership,
                    session=session,
                    amount=amount,
                    interest_rate=self.group.fund_deposit_rate,
                    status="active",
                    payment_method="cash",
                    transaction_ref=f"Main levée séance #{session.session_number}",
                )

                # Créer le mouvement comptable dans FundTransaction (Dépôt entrant)
                FundTransaction.objects.create(
                    group=self.group,
                    type="deposit_in",
                    amount=amount,
                    description=f"Dépôt main levée — {membership.user.get_full_name() or membership.user.username}",
                    reference_deposit=deposit,
                    created_by=request.user,
                )

            messages.success(request, f"Dépôt de main levée de {deposit.formatted_amount} enregistré pour {membership.user.get_full_name() or membership.user.username}.")
        except Exception as e:
            messages.error(request, f"Erreur lors de l'enregistrement du dépôt : {str(e)}")

        return redirect("njangi:session_detail", slug=slug, pk=session_pk)


class SessionOpenView(BureauRequiredMixin, View):
    lock_session = True

    def post(self, request, slug, pk):
        session = get_object_or_404(Session, pk=pk, group=self.group, status="planned")
        session.open(user=request.user)
        messages.success(request, f"Séance #{session.session_number} ouverte.")
        return redirect("njangi:session_detail", slug=slug, pk=pk)


@method_decorator(never_cache, name="dispatch")
class SessionCloseView(BureauRequiredMixin, TemplateView):
    template_name = "njangi/bureau/session_close.html"
    lock_session = True

    def get(self, request, slug, pk):
        session = get_object_or_404(Session, pk=pk, group=self.group, status__in=("in_progress", "completed"))
        if session.status == "completed":
            return redirect("njangi:session_detail", slug=slug, pk=pk)
        return self.render_to_response(self.get_context_data(session=session, preview=closing_preview(session)))

    def post(self, request, slug, pk):
        session = get_object_or_404(Session, pk=pk, group=self.group, status__in=("in_progress", "completed"))
        if session.status == "completed":
            return redirect("njangi:session_detail", slug=slug, pk=pk)
        preview = closing_preview(session)
        if not review_matches(request.POST.get("review_token", ""), preview):
            context = self.get_context_data(session=session, preview=preview, review_error="La relecture a expiré ou les données ont changé. Vérifiez la version ci-dessous avant de confirmer.")
            return self.render_to_response(context, status=409)
        if request.POST.get("confirm") != "on" or (
            preview["beneficiaries"] and request.POST.get("confirm_beneficiaries") != "on"
        ):
            context = self.get_context_data(session=session, preview=preview, review_error="Cochez les confirmations de clôture.")
            return self.render_to_response(context, status=400)
        session.close(user=request.user)
        messages.success(request, f"Séance n° {session.session_number} clôturée. Les relevés personnels sont disponibles.")
        return redirect("njangi:session_detail", slug=slug, pk=pk)


class BureauLoansView(BureauRequiredMixin, TemplateView):
    template_name = "njangi/bureau/loans.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["pending_loans"] = Loan.objects.filter(membership__group=self.group, status="pending").select_related("membership__user")
        ctx["active_loans"]  = Loan.objects.filter(membership__group=self.group, status="active").select_related("membership__user")
        ctx["closed_loans"]  = Loan.objects.filter(membership__group=self.group, status__in=("completed", "rejected")).select_related("membership__user")[:20]
        ctx["repayment_form"] = RepaymentForm()
        return ctx


class LoanApproveView(BureauRequiredMixin, View):
    def post(self, request, slug, pk):
        loan = get_object_or_404(Loan, pk=pk, membership__group=self.group, status="pending")
        loan.approve(reviewer=request.user)
        messages.success(request, f"Prêt de {loan.formatted_amount} approuvé.")
        referer = request.META.get('HTTP_REFERER')
        if referer:
            return redirect(referer)
        return redirect("njangi:bureau_loans", slug=slug)


class LoanRejectView(BureauRequiredMixin, View):
    def post(self, request, slug, pk):
        loan = get_object_or_404(Loan, pk=pk, membership__group=self.group, status="pending")
        reason = request.POST.get("reason", "")
        loan.reject(reviewer=request.user, reason=reason)
        messages.warning(request, "Demande de prêt refusée.")
        referer = request.META.get('HTTP_REFERER')
        if referer:
            return redirect(referer)
        return redirect("njangi:bureau_loans", slug=slug)


class LoanDisburseView(BureauRequiredMixin, View):
    def post(self, request, slug, pk):
        loan = get_object_or_404(Loan, pk=pk, membership__group=self.group, status="approved")
        try:
            loan.disburse(user=request.user)
            messages.success(request, f"Prêt décaissé : {loan.formatted_amount} versés.")
        except ValueError as exc:
            messages.error(request, str(exc))
        referer = request.META.get('HTTP_REFERER')
        if referer:
            return redirect(referer)
        return redirect("njangi:bureau_loans", slug=slug)


class FundView(BureauRequiredMixin, TemplateView):
    template_name = "njangi/bureau/fund.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        group = self.group
        ctx["transactions"] = group.fund_transactions.order_by("-created_at")[:50]
        ctx["deposits"] = FundDeposit.objects.filter(
            membership__group=group, status="active"
        ).select_related("membership__user")
        ctx["balance"] = group.fund_balance
        ctx["available"] = group.fund_available_for_loans
        return ctx


# ── HTMX partials ─────────────────────────────────────────────────────────────

class HtmxContributionPayView(LoginRequiredMixin, View):
    def post(self, request, pk):
        contribution = get_object_or_404(Contribution, pk=pk, membership__user=request.user)
        form = ContributionPayForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                Session.objects.select_for_update().get(pk=contribution.session_id)
                contribution.refresh_from_db()
                contribution.mark_paid(
                    amount=form.cleaned_data["amount"],
                    method=form.cleaned_data["payment_method"],
                    ref=form.cleaned_data.get("transaction_ref", ""),
                    user=request.user,
                )
        from django.template.loader import render_to_string
        html = render_to_string(
            "njangi/partials/contribution_row.html",
            {"contribution": contribution},
            request=request,
        )
        return HttpResponse(html)


class HtmxBureauContributionToggleView(BureauRequiredMixin, View):
    """Permet au bureau de cocher/decocher le paiement de la cotisation d'un membre."""

    def post(self, request, slug, session_pk, contribution_pk):
        session = get_object_or_404(Session, pk=session_pk, group=self.group, status__in=("planned", "in_progress"))
        contribution = get_object_or_404(Contribution, pk=contribution_pk, session=session)
        
        contribution.toggle_paid(user=request.user)
        
        from django.template.loader import render_to_string
        html = render_to_string(
            "njangi/partials/bureau_contribution_row.html",
            {
                "c": contribution,
                "group": self.group,
                "session": session,
            },
            request=request,
        )
        return HttpResponse(html)


class HtmxBureauMemberRoleView(BureauRequiredMixin, View):
    """Permet au President du bureau de nommer/changer le role d'un membre."""

    def post(self, request, slug, membership_pk):
        if self.membership.role != "president":
            return HttpResponse("Action non autorisée", status=403)
        
        target_membership = get_object_or_404(Membership, pk=membership_pk, group=self.group)
        if target_membership.pk == self.membership.pk:
            return HttpResponse("Vous ne pouvez pas modifier votre propre rôle", status=400)
            
        new_role = request.POST.get("role")
        if new_role in dict(Membership.ROLE_CHOICES):
            target_membership.role = new_role
            target_membership.save(update_fields=["role"])
            
        from django.template.loader import render_to_string
        html = render_to_string(
            "njangi/partials/bureau_member_role_cell.html",
            {
                "ms": target_membership,
                "membership": self.membership,
                "group": self.group,
            },
            request=request,
        )
        return HttpResponse(html)


class HtmxBureauContributionPresenceView(BureauRequiredMixin, View):
    """Permet au bureau de changer le statut de présence d'un membre pour une séance."""

    def post(self, request, slug, session_pk, contribution_pk):
        session = get_object_or_404(Session, pk=session_pk, group=self.group, status__in=("planned", "in_progress"))
        contribution = get_object_or_404(Contribution, pk=contribution_pk, session=session)
        
        new_presence = request.POST.get("presence")
        if new_presence in ("present", "absent", "excused"):
            contribution.presence = new_presence
            # Si absence non signalée (unexcused), on applique une pénalité de 1000 FCFA
            if new_presence == "absent":
                contribution.penalty_amount = 1000
            else:
                contribution.penalty_amount = 0
            contribution.save(update_fields=["presence", "penalty_amount"])
            
        from django.template.loader import render_to_string
        html = render_to_string(
            "njangi/partials/bureau_contribution_row.html",
            {
                "c": contribution,
                "group": self.group,
                "session": session,
            },
            request=request,
        )
        return HttpResponse(html)


class HtmxBureauContributionMethodView(BureauRequiredMixin, View):
    """Permet au bureau de changer le mode de paiement (dépot ou cash) d'une cotisation payée."""

    def post(self, request, slug, session_pk, contribution_pk):
        session = get_object_or_404(Session, pk=session_pk, group=self.group, status__in=("planned", "in_progress"))
        contribution = get_object_or_404(Contribution, pk=contribution_pk, session=session)
        
        new_method = request.POST.get("payment_method")
        if new_method in ("cash", "transfer"):
            contribution.payment_method = new_method
            contribution.transaction_ref = "Validé par le bureau"
            contribution.save(update_fields=["payment_method", "transaction_ref"])
            
        from django.template.loader import render_to_string
        html = render_to_string(
            "njangi/partials/bureau_contribution_row.html",
            {
                "c": contribution,
                "group": self.group,
                "session": session,
            },
            request=request,
        )
        return HttpResponse(html)


class HtmxBureauRepaymentView(BureauRequiredMixin, View):
    """Permet au bureau d'enregistrer manuellement un remboursement de prêt pendant une séance."""

    def post(self, request, slug, session_pk, loan_pk=None):
        session = get_object_or_404(Session, pk=session_pk, group=self.group, status__in=("planned", "in_progress"))
        
        target_loan_pk = loan_pk or request.POST.get("loan_pk")
        if not target_loan_pk:
            messages.error(request, "Veuillez sélectionner un prêt.")
            return redirect("njangi:session_detail", slug=slug, pk=session_pk)
            
        loan = get_object_or_404(Loan, pk=target_loan_pk, membership__group=self.group, status="active")
        
        from django.db import transaction
        try:
            amount = session_amount(request.POST.get("amount"))
            with transaction.atomic():
                Group.objects.select_for_update().get(pk=self.group.pk)
                loan = Loan.objects.select_for_update().get(pk=loan.pk)
                if loan.status != "active" or amount > loan.balance_remaining:
                    raise ValueError("Le remboursement dépasse le montant restant dû.")
                LoanRepayment.objects.create(
                    loan=loan, session=session, amount_paid=amount,
                    payment_method="cash", transaction_ref=f"Validé séance #{session.session_number}",
                    recorded_by=request.user,
                )
            messages.success(request, f"Remboursement de {amount:,} FCFA enregistré.")
        except ValueError as exc:
            messages.error(request, str(exc))

        return redirect("njangi:session_detail", slug=slug, pk=session_pk)


class HtmxRepaymentView(LoginRequiredMixin, View):
    def post(self, request, pk):
        loan = get_object_or_404(Loan, pk=pk, membership__user=request.user, status="active")
        form = RepaymentForm(request.POST)
        if form.is_valid():
            LoanRepayment.objects.create(
                loan=loan,
                amount_paid=form.cleaned_data["amount"],
                payment_method=form.cleaned_data["payment_method"],
                transaction_ref=form.cleaned_data.get("transaction_ref", ""),
                recorded_by=request.user,
            )
            messages.success(request, "Remboursement enregistré.")
        return redirect("njangi:member_loans")


class HtmxMarkNotificationsRead(LoginRequiredMixin, View):
    def post(self, request):
        memberships = Membership.objects.filter(user=request.user, is_active=True)
        Notification.objects.filter(
            membership__in=memberships, is_read=False
        ).update(is_read=True, read_at=timezone.now())
        return HttpResponse("")


@method_decorator(never_cache, name="dispatch")
class PremiumView(TemplateView):
    """Tarif de Njangi Plus et groupes que l’utilisateur peut abonner."""
    template_name = "njangi/premium.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        from .premium import PRICE

        ctx["price"] = PRICE
        if self.request.user.is_authenticated:
            ctx["billing_groups"] = Membership.objects.filter(user=self.request.user, is_active=True).filter(
                Q(role__in=("president", "treasurer")) | Q(group__created_by=self.request.user),
            ).select_related("group").order_by("group__name")
        return ctx


# ── Wallet / Intérêts membres ─────────────────────────────────────────────────

class MemberWalletView(LoginRequiredMixin, TemplateView):
    """Portfolio personnel : dépôts + intérêts cumulés + évolution Chart.js."""
    template_name = "njangi/member/wallet.html"

    def get_context_data(self, **kwargs):
        from njangi.services import InterestCalculationService
        ctx = super().get_context_data(**kwargs)
        memberships = Membership.objects.filter(
            user=self.request.user, is_active=True
        ).select_related("group")

        wallet_data = []
        for ms in memberships:
            evolution = InterestCalculationService.get_member_evolution(ms, last_n_months=12)
            deposits = FundDeposit.objects.filter(
                membership=ms, status="active"
            ).order_by("-deposited_at")
            wallet_data.append({
                "membership": ms,
                "deposits": deposits,
                "evolution": evolution,          # list of dicts: {label, interest, wallet_balance}
                "wallet_balance": ms.wallet_balance,
                "total_interest_earned": ms.total_interest_earned,
                "active_deposit_balance": ms.active_deposit_balance,
                "base_fund_deficit": ms.base_fund_deficit,
            })

        ctx["wallet_data"] = wallet_data
        return ctx


# ── Bureau — Intérêts mensuels ────────────────────────────────────────────────

class BureauMonthlyInterestView(BureauRequiredMixin, TemplateView):
    """Liste des relevés mensuels d'intérêts pour le groupe."""
    template_name = "njangi/bureau/monthly_interest.html"

    def get_context_data(self, **kwargs):
        from njangi.models.wallet import MonthlyGroupInterest
        from njangi.services import InterestCalculationService
        ctx = super().get_context_data(**kwargs)
        group = self.group

        ctx["records"] = MonthlyGroupInterest.objects.filter(
            group=group
        ).prefetch_related("member_statements__membership__user").order_by("-year", "-month")

        # Projection mois suivant
        try:
            ctx["projection"] = InterestCalculationService.simulate_next_month(group)
        except Exception:
            ctx["projection"] = None

        return ctx


class BureauCalculateInterestView(BureauRequiredMixin, View):
    """Déclenche le calcul des intérêts pour un mois donné (POST)."""

    def post(self, request, slug):
        from njangi.services import InterestCalculationService
        import json

        year  = int(request.POST.get("year",  timezone.now().year))
        month = int(request.POST.get("month", timezone.now().month))

        try:
            record = InterestCalculationService.calculate_month(self.group, year, month)
            messages.success(
                request,
                f"Intérêts {month:02d}/{year} calculés : "
                f"{int(record.total_interest_generated):,} FCFA répartis entre "
                f"{record.nb_depositors} déposant(s)."
            )
        except Exception as exc:
            messages.error(request, f"Erreur lors du calcul : {exc}")

        return redirect("njangi:bureau_monthly_interest", slug=slug)


# ── Bureau — Distribution (bouffe / main) ─────────────────────────────────────

class DistributionPreviewView(BureauRequiredMixin, View):
    """Aperçu des déductions avant distribution de la main à un membre."""
    template_name = "njangi/bureau/distribution_preview.html"

    def get(self, request, slug, membership_pk):
        from django.shortcuts import render
        from njangi.services import DistributionCalculator

        member_ms = get_object_or_404(
            Membership, pk=membership_pk, group=self.group, is_active=True
        )
        gross = self.group.contribution_amount * self.group.member_count
        preview = DistributionCalculator.preview(member_ms, gross_amount=gross)

        return render(request, self.template_name, {
            "group": self.group,
            "membership": self.membership,
            "recipient": member_ms,
            "preview": preview,
        })

    def post(self, request, slug, membership_pk):
        """Confirme et enregistre la distribution."""
        from njangi.services import DistributionCalculator
        from njangi.models import Session

        member_ms = get_object_or_404(
            Membership, pk=membership_pk, group=self.group, is_active=True
        )
        gross = self.group.contribution_amount * self.group.member_count
        preview = DistributionCalculator.preview(member_ms, gross_amount=gross)

        if not preview["can_receive"]:
            messages.error(
                request,
                f"Distribution bloquée : {preview.get('blocked', 'conditions non remplies')}."
            )
            return redirect("njangi:bureau_members", slug=slug)

        # Enregistrement dans la session en cours (si existante)
        active_session = self.group.sessions.filter(status="in_progress").first()
        if active_session:
            active_session.beneficiary  = member_ms
            active_session.hand_amount  = preview["net_amount"]
            active_session.save(update_fields=["beneficiary", "hand_amount"])
            member_ms.total_received += preview["net_amount"]
            member_ms.save(update_fields=["total_received"])
            messages.success(
                request,
                f"Distribution confirmée : {int(preview['net_amount']):,} FCFA versés à {member_ms.user}."
            )
        else:
            messages.warning(request, "Aucune séance en cours — distribution non enregistrée.")

        return redirect("njangi:bureau_members", slug=slug)


# ── Abonnement / Upgrade ──────────────────────────────────────────────────────

@method_decorator(never_cache, name="dispatch")
class UpgradeView(MembershipRequiredMixin, TemplateView):
    template_name = "njangi/upgrade.html"

    def get_context_data(self, **kwargs):
        from core.whatsapp import whatsapp_url
        from .premium import OFFER, PRICE, can_manage_billing

        ctx = super().get_context_data(**kwargs)
        ctx["price"] = PRICE
        ctx["can_pay"] = can_manage_billing(self.membership)
        ctx["checkout_available"] = OFFER.available
        if ctx["can_pay"]:
            ctx["support_url"] = whatsapp_url(
                f"Bonjour E-Shelle, comment régler Njangi Plus à {PRICE:.0f} € pour 30 jours "
                f"pour le groupe {self.group.name} ({self.group.slug}) ?",
            )
        ctx["pending_request"] = SubscriptionRequest.objects.filter(
            group=self.group, status="pending"
        ).first()
        return ctx


class SubscriptionRequestView(MembershipRequiredMixin, View):
    """Redirige les anciens liens vers le tarif actuel du groupe."""

    def get(self, request, slug):
        return redirect("njangi:upgrade", slug=slug)

    def post(self, request, slug):
        return self.get(request, slug)


@method_decorator(never_cache, name="dispatch")
class PremiumCheckoutView(MembershipRequiredMixin, View):
    def post(self, request, slug):
        from .premium import OFFER, PRICE, can_manage_billing

        if not can_manage_billing(self.membership):
            return HttpResponseForbidden("Seul un responsable autorisé peut abonner le groupe.")
        return OFFER.checkout(request, lambda user: PRICE, scope={"group_id": self.group.pk}, route_kwargs={"slug": slug})


@method_decorator(never_cache, name="dispatch")
class PremiumReturnView(MembershipRequiredMixin, View):
    def get(self, request, slug):
        from .premium import OFFER

        return OFFER.payment_return(request, scope={"group_id": self.group.pk}, route_kwargs={"slug": slug})


# ── Export PDF ────────────────────────────────────────────────────────────────

class MemberStatementPDFView(LoginRequiredMixin, View):
    """
    Génère un relevé PDF mensuel pour un membre (dépôts + intérêts).
    URL: /njangi/mon-espace/releve-pdf/?group=<slug>&year=<year>&month=<month>
    """

    def get(self, request):
        from io import BytesIO
        from datetime import date
        from njangi.models.wallet import MemberMonthlyStatement, MonthlyGroupInterest
        from reportlab.lib.pagesizes import A4
        from reportlab.lib import colors
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
        from reportlab.lib.units import cm

        slug  = request.GET.get("group")
        year  = int(request.GET.get("year",  date.today().year))
        month = int(request.GET.get("month", date.today().month))

        group      = get_object_or_404(Group, slug=slug)
        membership = get_object_or_404(Membership, group=group, user=request.user, is_active=True)

        MONTHS_FR = ["", "Janvier", "Février", "Mars", "Avril", "Mai", "Juin",
                     "Juillet", "Août", "Septembre", "Octobre", "Novembre", "Décembre"]

        buffer = BytesIO()
        doc = SimpleDocTemplate(
            buffer, pagesize=A4,
            rightMargin=2*cm, leftMargin=2*cm, topMargin=2*cm, bottomMargin=2*cm,
        )
        styles = getSampleStyleSheet()
        PRIMARY = colors.HexColor("#1B6CA8")
        LIGHT   = colors.HexColor("#EFF6FF")

        story = []

        # En-tête
        title_style = ParagraphStyle("title", parent=styles["Title"], textColor=PRIMARY, fontSize=18)
        story.append(Paragraph("Relevé mensuel Njangi+", title_style))
        story.append(Spacer(1, 0.3*cm))
        story.append(Paragraph(f"<b>{group.name}</b> — {MONTHS_FR[month]} {year}", styles["Normal"]))
        story.append(Paragraph(
            f"Membre : <b>{request.user.get_full_name() or request.user.username}</b> | "
            f"Rôle : {membership.get_role_display()}",
            styles["Normal"]
        ))
        story.append(Spacer(1, 0.5*cm))

        # Relevé mensuel
        try:
            record = MonthlyGroupInterest.objects.get(group=group, year=year, month=month)
            stmt   = MemberMonthlyStatement.objects.get(membership=membership, monthly_record=record)

            stmt_data = [
                ["Indicateur", "Valeur"],
                ["Dépôt actif ce mois",       f"{int(stmt.deposit_balance):,} FCFA"],
                ["Part dans le pool",          f"{float(stmt.pool_share_pct):.1f} %"],
                ["Contribution aux prêts",     f"{int(stmt.contribution_to_loans):,} FCFA"],
                ["Intérêts gagnés ce mois",    f"{int(stmt.interest_earned):,} FCFA"],
                ["Intérêts cumulés (total)",   f"{int(stmt.cumulative_interest):,} FCFA"],
                ["Avoirs totaux",              f"{int(stmt.wallet_balance):,} FCFA"],
            ]
            t = Table(stmt_data, colWidths=[10*cm, 7*cm])
            t.setStyle(TableStyle([
                ("BACKGROUND",   (0, 0), (-1, 0), PRIMARY),
                ("TEXTCOLOR",    (0, 0), (-1, 0), colors.white),
                ("FONTNAME",     (0, 0), (-1, 0), "Helvetica-Bold"),
                ("BACKGROUND",   (0, 1), (-1, -1), LIGHT),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT]),
                ("GRID",         (0, 0), (-1, -1), 0.5, colors.grey),
                ("FONTSIZE",     (0, 0), (-1, -1), 10),
                ("PADDING",      (0, 0), (-1, -1), 8),
            ]))
            story.append(Paragraph("Détail du mois", styles["Heading2"]))
            story.append(Spacer(1, 0.3*cm))
            story.append(t)
        except (MonthlyGroupInterest.DoesNotExist, MemberMonthlyStatement.DoesNotExist):
            story.append(Paragraph(
                f"Aucun relevé disponible pour {MONTHS_FR[month]} {year}.",
                styles["Normal"]
            ))

        story.append(Spacer(1, 0.5*cm))

        # Dépôts actifs
        deposits = FundDeposit.objects.filter(membership=membership, status="active")
        if deposits.exists():
            story.append(Paragraph("Dépôts actifs", styles["Heading2"]))
            story.append(Spacer(1, 0.3*cm))
            dep_data = [["Montant", "Taux", "Déposé le", "Intérêt potentiel/mois"]]
            for d in deposits:
                dep_data.append([
                    f"{int(d.amount):,} FCFA",
                    f"{d.interest_rate}%/mois",
                    d.deposited_at.strftime("%d/%m/%Y"),
                    f"{d.monthly_interest_potential:,} FCFA",
                ])
            t2 = Table(dep_data, colWidths=[4*cm, 3*cm, 3.5*cm, 4.5*cm])
            t2.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), PRIMARY),
                ("TEXTCOLOR",  (0, 0), (-1, 0), colors.white),
                ("FONTNAME",   (0, 0), (-1, 0), "Helvetica-Bold"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT]),
                ("GRID",       (0, 0), (-1, -1), 0.5, colors.grey),
                ("FONTSIZE",   (0, 0), (-1, -1), 9),
                ("PADDING",    (0, 0), (-1, -1), 6),
            ]))
            story.append(t2)

        story.append(Spacer(1, 1*cm))
        from datetime import datetime
        story.append(Paragraph(
            f"<font color='grey' size='8'>Document généré le {datetime.now().strftime('%d/%m/%Y à %H:%M')} "
            f"— E-Shelle Njangi+</font>",
            styles["Normal"]
        ))

        doc.build(story)
        buffer.seek(0)
        filename = f"releve_njangi_{membership.user.username}_{year}_{month:02d}.pdf"
        response = HttpResponse(buffer, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response


class FundStatementPDFView(BureauRequiredMixin, View):
    """
    Génère un état complet du fond commun en PDF.
    URL: /njangi/bureau/<slug>/fond/pdf/
    """

    def get(self, request, slug):
        from io import BytesIO
        from datetime import datetime
        from njangi.models.fund import FundTransaction
        from njangi.models.loan import Loan
        from reportlab.lib.pagesizes import A4
        from reportlab.lib import colors
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
        from reportlab.lib.units import cm

        group = self.group
        PRIMARY = colors.HexColor("#1B6CA8")
        LIGHT   = colors.HexColor("#EFF6FF")
        GREEN   = colors.HexColor("#dcfce7")
        RED     = colors.HexColor("#fee2e2")

        buffer = BytesIO()
        doc = SimpleDocTemplate(
            buffer, pagesize=A4,
            rightMargin=2*cm, leftMargin=2*cm, topMargin=2*cm, bottomMargin=2*cm,
        )
        styles = getSampleStyleSheet()
        title_style = ParagraphStyle("title", parent=styles["Title"], textColor=PRIMARY, fontSize=18)

        story = []

        # En-tête
        story.append(Paragraph("État du Fond Commun — Njangi+", title_style))
        story.append(Spacer(1, 0.3*cm))
        story.append(Paragraph(
            f"Groupe : <b>{group.name}</b> | "
            f"Généré le : {datetime.now().strftime('%d/%m/%Y à %H:%M')}",
            styles["Normal"]
        ))
        story.append(Spacer(1, 0.5*cm))

        # KPIs fond
        balance   = int(group.fund_balance)
        available = int(group.fund_available_for_loans)
        kpi_data = [
            ["Indicateur", "Valeur"],
            ["Solde total du fond",            f"{balance:,} FCFA"],
            ["Disponible pour prêts",          f"{available:,} FCFA"],
            ["Réserve obligatoire",            f"{group.fund_reserve_pct}%"],
            ["Taux intérêt prêts",             f"{group.fund_loan_rate}%/mois"],
            ["Taux intérêt dépôts",            f"{group.fund_deposit_rate}%/mois"],
        ]
        t_kpi = Table(kpi_data, colWidths=[10*cm, 7*cm])
        t_kpi.setStyle(TableStyle([
            ("BACKGROUND",     (0, 0), (-1, 0), PRIMARY),
            ("TEXTCOLOR",      (0, 0), (-1, 0), colors.white),
            ("FONTNAME",       (0, 0), (-1, 0), "Helvetica-Bold"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT]),
            ("GRID",           (0, 0), (-1, -1), 0.5, colors.grey),
            ("FONTSIZE",       (0, 0), (-1, -1), 10),
            ("PADDING",        (0, 0), (-1, -1), 8),
        ]))
        story.append(Paragraph("Situation du fond", styles["Heading2"]))
        story.append(Spacer(1, 0.3*cm))
        story.append(t_kpi)
        story.append(Spacer(1, 0.5*cm))

        # Prêts actifs
        active_loans = Loan.objects.filter(
            membership__group=group, status="active"
        ).select_related("membership__user")
        if active_loans.exists():
            story.append(Paragraph("Prêts actifs", styles["Heading2"]))
            story.append(Spacer(1, 0.3*cm))
            loan_data = [["Membre", "Montant", "Reste dû", "Échéance", "Statut"]]
            for loan in active_loans:
                overdue = "EN RETARD" if loan.is_overdue else "OK"
                loan_data.append([
                    loan.membership.user.get_full_name() or loan.membership.user.username,
                    f"{int(loan.amount_approved):,} FCFA",
                    f"{int(loan.balance_remaining):,} FCFA",
                    loan.due_date.strftime("%d/%m/%Y") if loan.due_date else "—",
                    overdue,
                ])
            t_loans = Table(loan_data, colWidths=[4.5*cm, 3.5*cm, 3.5*cm, 3*cm, 2.5*cm])
            t_loans.setStyle(TableStyle([
                ("BACKGROUND",     (0, 0), (-1, 0), PRIMARY),
                ("TEXTCOLOR",      (0, 0), (-1, 0), colors.white),
                ("FONTNAME",       (0, 0), (-1, 0), "Helvetica-Bold"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT]),
                ("GRID",           (0, 0), (-1, -1), 0.5, colors.grey),
                ("FONTSIZE",       (0, 0), (-1, -1), 9),
                ("PADDING",        (0, 0), (-1, -1), 6),
            ]))
            story.append(t_loans)
            story.append(Spacer(1, 0.5*cm))

        # 30 dernières transactions
        transactions = FundTransaction.objects.filter(group=group).order_by("-created_at")[:30]
        if transactions:
            story.append(Paragraph("30 dernières transactions", styles["Heading2"]))
            story.append(Spacer(1, 0.3*cm))
            tx_data = [["Date", "Type", "Montant", "Sens", "Description"]]
            for tx in transactions:
                tx_data.append([
                    tx.created_at.strftime("%d/%m/%Y"),
                    tx.get_type_display(),
                    f"{int(tx.amount):,} FCFA",
                    "+" if tx.is_credit else "−",
                    (tx.description or "")[:40],
                ])
            t_tx = Table(tx_data, colWidths=[2.5*cm, 4*cm, 3.5*cm, 1.5*cm, 5.5*cm])
            t_tx.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), PRIMARY),
                ("TEXTCOLOR",  (0, 0), (-1, 0), colors.white),
                ("FONTNAME",   (0, 0), (-1, 0), "Helvetica-Bold"),
                ("GRID",       (0, 0), (-1, -1), 0.5, colors.lightgrey),
                ("FONTSIZE",   (0, 0), (-1, -1), 8),
                ("PADDING",    (0, 0), (-1, -1), 5),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT]),
            ]))
            story.append(t_tx)

        story.append(Spacer(1, 1*cm))
        story.append(Paragraph(
            f"<font color='grey' size='8'>Document généré le {datetime.now().strftime('%d/%m/%Y à %H:%M')} "
            f"— E-Shelle Njangi+ | {group.name}</font>",
            styles["Normal"]
        ))

        doc.build(story)
        buffer.seek(0)
        filename = f"fond_commun_{group.slug}_{datetime.now().strftime('%Y%m%d')}.pdf"
        response = HttpResponse(buffer, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response


class SessionReportPDFView(BureauRequiredMixin, View):
    def get(self, request, slug, pk):
        from .session_report import build_session_report
        session = get_object_or_404(Session, pk=pk, group=self.group)
        if session.status != "completed":
            messages.error(request, "Le rapport PDF est disponible après clôture de la séance.")
            return redirect("njangi:session_detail", slug=slug, pk=pk)
        response = HttpResponse(build_session_report(session), content_type="application/pdf")
        filename = f"rapport_seance_{self.group.slug}_{session.session_number}_{session.date:%Y%m%d}.pdf"
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response


class FundReconciliationView(BureauRequiredMixin, TemplateView):
    """Vue de réconciliation du fond commun — compare transactions vs états réels."""
    template_name = "njangi/bureau/reconciliation.html"

    def get_context_data(self, **kwargs):
        from njangi.services import FundReconciliationService
        ctx = super().get_context_data(**kwargs)
        ctx["report"] = FundReconciliationService.reconcile(self.group)
        return ctx


# ── Audit trail ────────────────────────────────────────────────────────────────

class AuditTrailView(BureauRequiredMixin, TemplateView):
    """Journal d'audit complet du groupe — qui a fait quoi et quand."""
    template_name = "njangi/bureau/audit_trail.html"

    def get_context_data(self, **kwargs):
        from njangi.models.audit import AuditLog
        ctx = super().get_context_data(**kwargs)
        logs = AuditLog.objects.filter(
            group=self.group
        ).select_related("performed_by").order_by("-created_at")
        ctx["total_count"]  = logs.count()
        # Filtre par action si passé en GET
        action_filter = self.request.GET.get("action", "")
        if action_filter:
            logs = logs.filter(action=action_filter)
            ctx["action_filter"] = action_filter
        ctx["logs"] = logs[:200]
        from njangi.models.audit import AuditLog as AL
        ctx["action_choices"] = AL.ACTION_CHOICES
        return ctx


class SessionAddBeneficiaryView(BureauRequiredMixin, View):
    def post(self, request, slug, session_pk):
        from decimal import Decimal
        from django.db import transaction
        from njangi.models.session import Session, SessionBeneficiary
        from njangi.models.group import Membership

        session = get_object_or_404(Session, pk=session_pk, group=self.group, status__in=("planned", "in_progress"))
        membership_pk = request.POST.get("membership_pk")
        amount_str = request.POST.get("amount")

        if not (membership_pk and amount_str):
            messages.error(request, "Veuillez remplir tous les champs pour le bénéficiaire.")
            return redirect("njangi:session_detail", slug=slug, pk=session_pk)

        try:
            membership = get_object_or_404(Membership, pk=membership_pk, group=self.group, is_active=True)
            amount = session_amount(amount_str)

            with transaction.atomic():
                SessionBeneficiary.objects.create(
                    session=session,
                    membership=membership,
                    amount=amount,
                )
            messages.success(request, f"Bénéficiaire {membership.user.get_full_name() or membership.user.username} enregistré avec {amount:,} FCFA.")
        except Exception as e:
            messages.error(request, f"Erreur lors de l'enregistrement du bénéficiaire : {str(e)}")

        return redirect("njangi:session_detail", slug=slug, pk=session_pk)


class SessionRemoveBeneficiaryView(BureauRequiredMixin, View):
    def post(self, request, slug, session_pk, beneficiary_pk):
        from njangi.models.session import Session, SessionBeneficiary
        session = get_object_or_404(Session, pk=session_pk, group=self.group, status__in=("planned", "in_progress"))
        beneficiary = get_object_or_404(SessionBeneficiary, pk=beneficiary_pk, session=session)
        beneficiary.delete()
        messages.success(request, "Bénéficiaire retiré de la séance.")
        return redirect("njangi:session_detail", slug=slug, pk=session_pk)


class SessionRemoveDepositView(BureauRequiredMixin, View):
    def post(self, request, slug, session_pk, deposit_pk):
        from njangi.models.fund import FundDeposit, FundTransaction
        from njangi.models.session import Session
        from django.db import transaction
        session = get_object_or_404(Session, pk=session_pk, group=self.group, status__in=("planned", "in_progress"))
        deposit = get_object_or_404(FundDeposit, pk=deposit_pk, session=session)
        
        with transaction.atomic():
            FundTransaction.objects.filter(reference_deposit=deposit).delete()
            deposit.delete()
            
        messages.success(request, "Dépôt de main levée retiré.")
        return redirect("njangi:session_detail", slug=slug, pk=session_pk)


class SessionRemoveRepaymentView(BureauRequiredMixin, View):
    def post(self, request, slug, session_pk, repayment_pk):
        from njangi.models.loan import LoanRepayment
        from njangi.models.fund import FundTransaction
        from njangi.models.session import Session
        from django.db import transaction
        session = get_object_or_404(Session, pk=session_pk, group=self.group, status__in=("planned", "in_progress"))
        repayment = get_object_or_404(LoanRepayment, pk=repayment_pk, session=session)
        
        with transaction.atomic():
            # Mettre à jour le montant remboursé du prêt d'abord
            loan = repayment.loan
            loan.total_repaid = max(0, loan.total_repaid - repayment.amount_paid)
            loan.status = "active"  # Au cas où il était complété
            loan.completed_at = None
            loan.save()
            
            # Supprimer les transactions liées
            FundTransaction.objects.filter(
                group=self.group,
                type__in=["repayment", "interest_in"],
                reference_loan=loan,
                reference_session=session
            ).delete()
            repayment.delete()
            
        messages.success(request, "Remboursement retiré.")
        return redirect("njangi:session_detail", slug=slug, pk=session_pk)


class SessionRemoveLoanView(BureauRequiredMixin, View):
    def post(self, request, slug, session_pk, loan_pk):
        from njangi.models.loan import Loan
        from njangi.models.fund import FundTransaction
        from njangi.models.session import Session
        from django.db import transaction
        session = get_object_or_404(Session, pk=session_pk, group=self.group, status__in=("planned", "in_progress"))
        loan = get_object_or_404(Loan, pk=loan_pk, session=session)
        
        with transaction.atomic():
            FundTransaction.objects.filter(reference_loan=loan).delete()
            loan.delete()
            
        messages.success(request, "Prêt direct retiré.")
        return redirect("njangi:session_detail", slug=slug, pk=session_pk)


class SessionAddBaseFundView(BureauRequiredMixin, View):
    def post(self, request, slug, session_pk):
        from decimal import Decimal
        from django.db import transaction
        from njangi.models.session import Session
        from njangi.models.group import Membership
        from njangi.models.fund import BaseFundDeposit

        session = get_object_or_404(Session, pk=session_pk, group=self.group, status__in=("planned", "in_progress"))
        membership_pk = request.POST.get("membership_pk")
        amount_str = request.POST.get("amount")

        if not (membership_pk and amount_str):
            messages.error(request, "Veuillez remplir tous les champs.")
            return redirect("njangi:session_detail", slug=slug, pk=session_pk)

        try:
            membership = get_object_or_404(Membership, pk=membership_pk, group=self.group, is_active=True)
            amount = session_amount(amount_str)

            with transaction.atomic():
                BaseFundDeposit.objects.create(
                    session=session,
                    membership=membership,
                    amount=amount,
                )
            messages.success(request, f"Versement au fond de caisse de {amount:,} FCFA enregistré pour {membership.user.get_full_name() or membership.user.username}.")
        except Exception as e:
            messages.error(request, f"Erreur : {str(e)}")

        return redirect("njangi:session_detail", slug=slug, pk=session_pk)


class SessionRemoveBaseFundView(BureauRequiredMixin, View):
    def post(self, request, slug, session_pk, base_fund_pk):
        from njangi.models.session import Session
        from njangi.models.fund import BaseFundDeposit
        session = get_object_or_404(Session, pk=session_pk, group=self.group, status__in=("planned", "in_progress"))
        deposit = get_object_or_404(BaseFundDeposit, pk=base_fund_pk, session=session)
        
        from django.db import transaction
        with transaction.atomic():
            deposit.delete()
            
        messages.success(request, "Versement de fond de caisse retiré.")
        return redirect("njangi:session_detail", slug=slug, pk=session_pk)


class BureauBaseFundsView(BureauRequiredMixin, TemplateView):
    template_name = "njangi/bureau/base_funds.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["memberships"] = self.group.memberships.filter(is_active=True).select_related("user").prefetch_related("base_fund_withdrawals")
        for m in ctx["memberships"]:
            m.total_withdrawn = sum(w.amount for w in m.base_fund_withdrawals.all())
            m.initial_total = m.base_fund_balance + m.total_withdrawn
        ctx["total_cotise"] = sum(m.initial_total for m in ctx["memberships"])
        ctx["total_retire"] = sum(m.total_withdrawn for m in ctx["memberships"])
        ctx["total_restant"] = sum(m.base_fund_balance for m in ctx["memberships"])
        
        from njangi.models.fund import BaseFundWithdrawal
        ctx["withdrawals"] = BaseFundWithdrawal.objects.filter(membership__group=self.group).select_related("membership__user").order_by("-withdrawn_at")
        
        # Passer la liste des membres actifs pour le formulaire de retrait individuel
        ctx["group_members"] = self.group.memberships.filter(is_active=True).select_related("user").order_by("user__first_name", "user__username")
        return ctx

    def post(self, request, slug):
        from decimal import Decimal
        from django.db import transaction
        from njangi.models.fund import BaseFundWithdrawal
        from njangi.models.group import Membership

        target_type = request.POST.get("target_type")
        amount_str = request.POST.get("amount")
        motif = request.POST.get("motif")

        if not (target_type and amount_str and motif):
            messages.error(request, "Veuillez remplir tous les champs.")
            return redirect("njangi:bureau_base_funds", slug=slug)

        try:
            amount = Decimal(amount_str)
            if amount <= 0:
                raise ValueError("Le montant doit être supérieur à 0.")

            with transaction.atomic():
                if target_type == "all":
                    active_members = self.group.memberships.filter(is_active=True)
                    for m in active_members:
                        BaseFundWithdrawal.objects.create(
                            membership=m,
                            amount=amount,
                            motif=motif
                        )
                    messages.success(request, f"Retrait collectif de {amount:,} FCFA effectué pour tous les membres. Motif : {motif}")
                else:
                    membership_pk = request.POST.get("membership_pk")
                    m = get_object_or_404(Membership, pk=membership_pk, group=self.group)
                    BaseFundWithdrawal.objects.create(
                        membership=m,
                        amount=amount,
                        motif=motif
                    )
                    messages.success(request, f"Retrait de {amount:,} FCFA effectué pour {m.user.get_full_name() or m.user.username}. Motif : {motif}")
        except Exception as e:
            messages.error(request, f"Erreur lors du retrait : {str(e)}")

        return redirect("njangi:bureau_base_funds", slug=slug)


class BureauBaseFundRemoveWithdrawalView(BureauRequiredMixin, View):
    def post(self, request, slug, withdrawal_pk):
        from njangi.models.fund import BaseFundWithdrawal
        withdrawal = get_object_or_404(BaseFundWithdrawal, pk=withdrawal_pk, membership__group=self.group)
        
        from django.db import transaction
        with transaction.atomic():
            withdrawal.delete()
            
        messages.success(request, "Retrait du fond de caisse annulé avec succès.")
        return redirect("njangi:bureau_base_funds", slug=slug)
