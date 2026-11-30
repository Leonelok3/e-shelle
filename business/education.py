import re

from .models import BusinessCatalogItem, BusinessProfile


MAPEX_PROGRAMS = (
    ("MAPEX-MATH-PHYSIQUE", "Mathématiques et physique", "10 000 XAF / mois", "Soutien en mathématiques et en physique. Demandez au centre les classes et les créneaux concernés."),
    ("MAPEX-ANGLAIS", "Anglais", "25 000 XAF / mois", "Cours d’anglais. Le centre précise le niveau du groupe et les horaires avant l’inscription."),
    ("MAPEX-REPETITION", "Répétition complète", "15 000 XAF / mois", "Programme de soutien au centre. Demandez quelles matières et combien de séances sont comprises pour votre classe."),
    ("MAPEX-DOMICILE", "Répétition à domicile", "25 000 XAF / mois", "Soutien à domicile. Le centre confirme la zone desservie, les matières et les créneaux."),
)

MONTHLY_SUFFIX = re.compile(r"\s*(?:/\s*mois|par\s+mois)$", re.I)


def monthly_course_label(item):
    if item.item_type != BusinessCatalogItem.ItemType.SERVICE or item.business.module != BusinessProfile.Module.EDU:
        return ""
    amount, matches = MONTHLY_SUFFIX.subn("", item.price_label.strip())
    return amount.strip() if matches else ""
