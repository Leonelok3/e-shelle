from django.db.models import F

from adgen.film_models import FilmAccess

from .film_script import FilmError


def can_use_film(user):
    return user.is_authenticated and user.is_active and (
        user.is_staff or FilmAccess.objects.filter(user=user, enabled=True).exists()
    )


def consume(user, resource, amount):
    if user.is_staff:
        return
    if not FilmAccess.objects.filter(user=user, enabled=True, **{f"{resource}__gte": amount}).update(
        **{resource: F(resource) - amount},
    ):
        raise FilmError("Le crédit de production du compte est épuisé. Demandez un nouveau crédit pour reprendre.")


def restore(user, resource, amount):
    if not user.is_staff:
        FilmAccess.objects.filter(user=user).update(**{resource: F(resource) + amount})
