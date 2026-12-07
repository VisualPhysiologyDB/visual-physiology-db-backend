"""Human moderation with no publish action and an immutable decision history."""
from django import forms
from django.contrib import admin
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Exists, OuterRef, Q
from django.urls import reverse
from django.utils.dateparse import parse_datetime
from django.utils.html import format_html

from .bibliography import safe_url
from .curation_api import CATEGORIES
from .literature_discovery import review_candidate, validate_review
from .models import (LiteratureCandidate, DiscoveryRun, DiscoveryCheckpoint,
                     DiscoveryEvidence, DiscoveryReviewEvent)

PROVIDER_LABELS = {'europepmc': 'Europe PMC', 'crossref': 'Crossref'}


class EvidenceProviderFilter(admin.SimpleListFilter):
    title = 'provider'
    parameter_name = 'provider'

    def lookups(self, request, model_admin):
        return tuple(PROVIDER_LABELS.items())

    def queryset(self, request, queryset):
        if self.value() in PROVIDER_LABELS:
            return queryset.filter(**{f'has_{self.value()}': True})
        return queryset


class LiteratureQueueFilter(admin.SimpleListFilter):
    title = 'queue'
    parameter_name = 'queue'

    def lookups(self, request, model_admin):
        return (('active', 'Needs review'), ('references', 'Sent to References'), ('rejected', 'Rejected'))

    def queryset(self, request, queryset):
        rejected = Q(decision='REJECTED') | Q(reference__status='REJECTED')
        if self.value() == 'rejected':
            return queryset.filter(rejected)
        if self.value() == 'references':
            return queryset.filter(decision__in=['HANDOFF', 'ACCEPTED']).exclude(rejected)
        return queryset.filter(decision__in=['NEW', 'DEFERRED']).exclude(rejected)


class ReadOnlyDiscoveryAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class EvidenceInline(admin.StackedInline):
    model = DiscoveryEvidence
    extra = 0
    can_delete = False
    fields = ('provider', 'provider_id', 'retrieved_at', 'query', 'rationale', 'evidence_url', 'metadata', 'run')
    readonly_fields = fields
    classes = ('collapse',)

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


class HistoryInline(EvidenceInline):
    model = DiscoveryReviewEvent
    fields = ('reviewer', 'reviewed_at', 'before', 'after', 'note')
    readonly_fields = fields


class LiteratureReviewForm(forms.ModelForm):
    curated_categories = forms.MultipleChoiceField(label='Curator categories', choices=CATEGORIES, required=False,
        help_text='Leave blank to use the agent categories.')


@admin.register(LiteratureCandidate)
class LiteratureInboxAdmin(admin.ModelAdmin):
    form = LiteratureReviewForm
    change_list_template = 'admin/core/literaturecandidate/change_list.html'
    list_display = ('title', 'providers', 'curation_decision', 'triage_categories', 'data_status', 'first_seen', 'reference_link')
    list_filter = (LiteratureQueueFilter, 'decision', EvidenceProviderFilter, 'data_status', 'first_seen')
    search_fields = ('title', 'doi', 'review_note', 'metadata', 'categories')
    readonly_fields = ('title', 'doi', 'paper_link', 'providers', 'categories', 'agent_review', 'metadata', 'reference_link',
                       'first_seen', 'last_seen', 'reviewed_by', 'reviewed_at')
    fields = ('title', 'doi', 'paper_link', 'providers', 'categories', 'agent_review', 'curated_categories', 'decision', 'review_note', 'data_status',
              'reference_link', 'metadata', 'first_seen', 'last_seen', 'reviewed_by', 'reviewed_at')
    inlines = [EvidenceInline, HistoryInline]
    actions = None

    def get_queryset(self, request):
        evidence = DiscoveryEvidence.objects.filter(candidate_id=OuterRef('pk'))
        return super().get_queryset(request).select_related('triage__actor', 'reference__approved_by', 'reviewed_by').annotate(**{
            f'has_{provider}': Exists(evidence.filter(provider=provider))
            for provider in PROVIDER_LABELS
        })

    def get_fields(self, request, obj=None):
        fields = super().get_fields(request, obj)
        if not obj or not hasattr(obj, 'triage') or obj.triage.recommendation['decision'] != 'relevant':
            return [field for field in fields if field != 'curated_categories']
        return fields

    @admin.display(description='Providers')
    def providers(self, obj):
        return ', '.join(label for key, label in PROVIDER_LABELS.items() if getattr(obj, f'has_{key}')) or '—'

    @admin.display(description='Decision')
    def curation_decision(self, obj):
        if obj.reference_id and obj.reference.status == 'REJECTED':
            reviewer = obj.reference.approved_by
            return f'Rejected by {reviewer}' if reviewer else 'Rejected in References'
        if obj.decision == 'REJECTED':
            if hasattr(obj, 'triage') and obj.triage.recommendation['decision'] == 'reject':
                if not obj.reviewed_at or obj.reviewed_at < obj.triage.created_at:
                    return f'Rejected by agent {obj.triage.actor}'
            if obj.reviewed_by:
                return f'Rejected by {obj.reviewed_by}'
        return obj.get_decision_display()

    @admin.display(description='Review categories', empty_value='—')
    def triage_categories(self, obj):
        if hasattr(obj, 'triage'):
            return ', '.join(CATEGORIES[key] for key in (obj.curated_categories or obj.triage.recommendation['categories'])) or None
        return None

    @admin.display(description='Agent review', empty_value='—')
    def agent_review(self, obj):
        if hasattr(obj, 'triage'):
            triage = obj.triage
            labels = ', '.join(CATEGORIES[key] for key in triage.recommendation['categories'])
            reviewed_at = parse_datetime(triage.recommendation.get('reviewed_at', '')) or triage.created_at
            return format_html('{} ({}) · {}<br>{}', triage.actor, reviewed_at,
                               labels or triage.recommendation['decision'], triage.recommendation['rationale'])
        return None

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description='Paper')
    def paper_link(self, obj):
        url = safe_url(obj.source_url)
        return format_html('<a href="{}" target="_blank" rel="noopener noreferrer">Open paper / source</a>', url) if url else 'No safe source link'

    @admin.display(description='Reference (review separately before publication)')
    def reference_link(self, obj):
        if not obj.reference_id:
            return 'Accept to create or reuse a pending reference'
        status = 'Human approval required' if obj.decision == 'HANDOFF' and obj.reference.status == 'PENDING' else obj.reference.status
        return format_html('<a href="{}">Ref {} — {}</a>', reverse('admin:core_reference_change', args=[obj.reference_id]), obj.reference_id, status)

    def get_form(self, request, obj=None, **kwargs):
        base = super().get_form(request, obj, **kwargs)
        class ReviewForm(base):
            def clean(self):
                cleaned = super().clean()
                if obj and all(f in cleaned for f in ('decision', 'data_status', 'review_note')):
                    try:
                        current = LiteratureCandidate.objects.get(pk=obj.pk)
                        validate_review(current, cleaned['decision'], cleaned['data_status'], cleaned['review_note'], request.user)
                    except (ValidationError, PermissionDenied) as exc:
                        raise forms.ValidationError(str(exc)) from exc
                return cleaned
        return ReviewForm

    def save_model(self, request, obj, form, change):
        categories = form.cleaned_data.get('curated_categories') if 'curated_categories' in self.get_fields(request, obj) else None
        saved = review_candidate(obj.pk, obj.decision, obj.data_status, obj.review_note, request.user,
                                 curated_categories=categories)
        obj.__dict__.update(saved.__dict__)


@admin.register(DiscoveryRun)
class DiscoveryRunAdmin(ReadOnlyDiscoveryAdmin):
    list_display = ('id', 'started_at', 'finished_at', 'status')
    list_filter = ('status', 'started_at')


@admin.register(DiscoveryCheckpoint)
class DiscoveryCheckpointAdmin(ReadOnlyDiscoveryAdmin):
    list_display = ('provider', 'query_name', 'completed_through', 'window_start', 'updated_at')
    list_filter = ('provider',)
