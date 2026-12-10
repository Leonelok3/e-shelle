"""Shared navigation registry; route names keep links and active states in sync."""
from django import template
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

register = template.Library()

GROUPS = (
    ('journey', _('Mon projet Canada'), (
        ('canada_journey:dashboard', _('Mon tableau de bord')),
        ('canada_journey:assessment', _('Mon bilan de départ')),
        ('canada_journey:onboarding', _('Mon objectif et mon rythme')),
    )),
    ('learn', _('Apprendre avec l’IA'), (
        ('preparation_tests:learning_center', _('Mon entraînement IA')),
        ('preparation_tests:tcf_hub', _('Préparation TCF')),
        ('preparation_tests:tef_hub', _('Préparation TEF')),
        ('preparation_tests:dashboard_global', _('Ma progression')),
        ('preparation_tests:level_mock_hub', _('Examens par niveau')),
    )),
    ('coach', _('Mon coach IA'), (
        ('preparation_tests:ai_coach', _('Coach IA de français')),
        ('canada_resume:immigration_coach', _('Coach IA immigration')),
        ('canada_resume:interview_simulation', _('Simulation d’entretien')),
    )),
    ('project', _('Mon dossier Canada'), (
        ('canada_journey:dossier', _('Mes étapes de préparation')),
        ('canada_resume:dashboard', _('Mon CV et ma lettre')),
        ('canada_resume:diagnostic', _('Ma feuille de route')),
        ('canada_resume:manage_projects', _('Mon portfolio')),
        ('canada_resume:canada_resources', _('Guides et ressources')),
    )),
    ('opportunities', _('Opportunités'), (
        ('jobs:canada_jobs', _('Offres d’emploi au Canada')),
        ('canada_journey:opportunities', _('Mes opportunités enregistrées')),
        ('jobs:canada_scholarships', _('Bourses d’études')),
        ('canada_resume:program_study', _('Guide des études')),
        ('canada_resume:program_visit', _('Préparer ma visite')),
        ('jobs:canada_visitor_opps', _('Opportunités de visite')),
        ('canada_resume:programs_hub', _('Programmes d’immigration')),
        ('canada_resume:talents_directory', _('Annuaire des talents')),
        ('jobs:canada_news', _('Actualités et tirages')),
    )),
)

# Put the most frequently requested Canada services directly in the main bar.
# The full module directory below still exposes every other route.
PRIMARY_LINKS = (
    ('preparation_tests:tcf_hub', _('TCF Canada')),
    ('jobs:canada_jobs', _('Offres d’emploi')),
    ('jobs:canada_scholarships', _('Bourses d’études')),
    ('canada_resume:program_ee', _('Entrée express')),
    ('canada_resume:dashboard', _('CV canadien')),
    ('canada_journey:cad_pass', _('Tarifs')),
)


@register.simple_tag(takes_context=True)
def canada_navigation(context):
    request = context.get('request')
    match = getattr(request, 'resolver_match', None)
    name = getattr(match, 'view_name', '')
    namespace = getattr(match, 'namespace', '')
    enabled = (getattr(request, 'is_canada_space', False)
               or name == 'canada_landing' or namespace in ('canada_resume', 'canada_journey')
               or namespace == 'preparation_tests'
               or name in {route for _, _, links in GROUPS for route, _ in links})
    if not enabled:
        return {'enabled': False}
    active = name
    if namespace == 'preparation_tests' and name not in {
        route for _, _, links in GROUPS for route, _ in links
    }:
        active = 'preparation_tests:tcf_hub'
    elif namespace == 'canada_resume':
        leaf = getattr(match, 'url_name', '')
        if leaf == 'program_ee':
            active = 'canada_resume:program_ee'
        elif leaf.startswith('program_') and leaf not in ('program_study', 'program_visit'):
            active = 'canada_resume:programs_hub'
        elif leaf in ('edit_profile', 'manage_experiences', 'manage_education',
                      'manage_languages', 'generate', 'generate_for_offer', 'view_resume'):
            active = 'canada_resume:dashboard'
        elif leaf == 'project_form':
            active = 'canada_resume:manage_projects'
        elif leaf == 'talent_detail':
            active = 'canada_resume:talents_directory'
    groups = []
    current = _('Tarifs') if name == 'canada_journey:cad_pass' else _('Accueil Canada')
    for key, label, links in GROUPS:
        items = [{'url': reverse(route), 'label': title, 'active': route == active,
                  'exact': route == name} for route, title in links]
        selected = any(item['active'] for item in items)
        if selected:
            current = next(item['label'] for item in items if item['active'])
        groups.append({'key': key, 'label': label, 'items': items,
                        'active': selected, 'url': items[0]['url']})
    primary_links = [{'url': reverse(route), 'label': label,
                      'label_en': {'canada_resume:dashboard': 'Canadian CV', 'canada_journey:cad_pass': 'Pricing'}.get(route, ''),
                      'active': route == active, 'exact': route == name}
                     for route, label in PRIMARY_LINKS]
    return {'enabled': True, 'groups': groups, 'primary_links': primary_links,
            'current': current,
            'home': name == 'canada_landing'}
