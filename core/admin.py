from django import forms
from django.contrib import admin
from django.db import transaction
from django.db.models import Exists, OuterRef
from django.urls import reverse
from django.utils.html import format_html

from .models import (Reference, Opsin, HeterologousData, CuratedSCP, DataSubmission, VisualAcuity,
                     ReferenceMetadataAudit, SubmissionReceipt, LiteratureTriage, DiscoveryReviewEvent)
from .curation_api import CATEGORIES
from .literature_discovery import validate_reference_for_extraction

@admin.action(description='Approve selected records')
def approve_records(modeladmin, request, queryset):
    queryset.update(status='APPROVED', approved_by=request.user)

@admin.action(description='Reject selected records')
def reject_records(modeladmin, request, queryset):
    queryset.update(status='REJECTED', approved_by=request.user)

class ApprovalModelAdmin(admin.ModelAdmin):
    list_display = ('__str__', 'status', 'created_at', 'submitted_by')
    list_filter = ('status', 'created_at')
    actions = [approve_records, reject_records]
    
    def save_model(self, request, obj, form, change):
        if getattr(obj, 'submitted_by', None) is None:
            obj.submitted_by = request.user
        obj.save()

@admin.register(Reference)
class ReferenceAdmin(ApprovalModelAdmin):
    list_display = ('refid', 'title', 'doi', 'publication_date', 'year_of_publication', 'status', 'curation_source')
    search_fields = ('=refid', 'doi', 'title', 'source_url', 'raw_citation', 'mom_raw', 'measurement_methods', 'notes')
    readonly_fields = ('source_data', 'agent_handoff')
    actions = ['approve_records', 'reject_records']

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(agent_routed=Exists(
            LiteratureTriage.objects.filter(candidate__reference_id=OuterRef('pk'), recommendation__decision='relevant')
        ))

    @admin.display(description='Curation', empty_value='—')
    def curation_source(self, obj):
        if obj.agent_routed:
            return 'Agent classified · Human approval required' if obj.status == 'PENDING' else 'Agent classified'
        return None

    @admin.display(description='Agent handoff', empty_value='—')
    def agent_handoff(self, obj):
        if obj.pk:
            triage = (LiteratureTriage.objects.filter(candidate__reference=obj, recommendation__decision='relevant')
                      .select_related('candidate').first())
            if triage:
                categories = triage.candidate.curated_categories or triage.recommendation['categories']
                labels = ', '.join(CATEGORIES[key] for key in categories)
                return format_html('<a href="{}">{}</a><br>{}', reverse('admin:core_literaturecandidate_change',
                    args=[triage.candidate_id]), labels, triage.recommendation['rationale'])
        return None

    def record_human_status(self, reference, previous, user):
        if previous == reference.status:
            return
        handoffs = LiteratureTriage.objects.filter(
            candidate__reference=reference, recommendation__decision='relevant')
        for candidate_id in handoffs.values_list('candidate_id', flat=True):
            DiscoveryReviewEvent.objects.create(
                candidate_id=candidate_id, reviewer=user,
                before={'reference_id': reference.pk, 'reference_status': previous},
                after={'reference_id': reference.pk, 'reference_status': reference.status, 'actor_kind': 'human'},
                note=f'Curator changed the linked Reference status to {reference.get_status_display()}.',
            )

    @transaction.atomic
    def change_selected_status(self, request, queryset, status):
        for ref in queryset.exclude(status=status).select_for_update().order_by('pk'):
            previous = ref.status
            ref.status, ref.approved_by = status, request.user
            ref.save(update_fields=['status', 'approved_by', 'updated_at'])
            self.record_human_status(ref, previous, request.user)

    @admin.action(description='Approve selected records')
    def approve_records(self, request, queryset):
        self.change_selected_status(request, queryset, 'APPROVED')

    @admin.action(description='Reject selected records')
    def reject_records(self, request, queryset):
        self.change_selected_status(request, queryset, 'REJECTED')

    def save_model(self, request, obj, form, change):
        from django.utils import timezone
        from .metadata_recovery import digest
        from .management.commands.enrich_references import FIELDS
        previous = Reference.objects.get(pk=obj.pk) if change else None
        if not previous or obj.status != previous.status:
            obj.approved_by = request.user if obj.status in {'APPROVED', 'REJECTED'} else None
        super().save_model(request, obj, form, change)
        if previous:
            self.record_human_status(obj, previous.status, request.user)
        for field in FIELDS:
            old = getattr(previous, field) if previous else None
            new = getattr(obj, field)
            if old != new:
                stamp = timezone.now()
                ReferenceMetadataAudit.objects.create(reference=obj, field=field, original_value=old,
                    recovered_value=new, provider=f'admin user {request.user.pk}', evidence_url=f'/admin/core/reference/{obj.pk}/change/',
                    retrieved_at=stamp, decision='curator', applied=True, reason='Administrator edit',
                    run_id=str(stamp), fingerprint=digest([obj.pk, field, str(stamp), old, new]))

class ExtractionForm(forms.ModelForm):
    def clean_reference(self):
        reference = self.cleaned_data['reference']
        if not self.instance.pk or self.instance.reference_id != getattr(reference, 'pk', None):
            validate_reference_for_extraction(reference)
        return reference


class HeterologousDataInline(admin.TabularInline):
    model = HeterologousData
    form = ExtractionForm
    extra = 1

@admin.register(Opsin)
class OpsinAdmin(ApprovalModelAdmin):
    list_display = ('opsinid', 'genus', 'species', 'gene_family', 'accession', 'status')
    search_fields = ('genus', 'species', 'accession')
    list_filter = ('status', 'gene_family', 'phylum')
    inlines = [HeterologousDataInline] 

@admin.register(HeterologousData)
class HeterologousDataAdmin(ApprovalModelAdmin):
    form = ExtractionForm
    list_display = ('hetid', 'get_opsin_organism', 'lambda_max', 'reference', 'status', 'is_inferred', 'source_dataset', 'duplicate_of')
    search_fields = ('opsin__genus', 'opsin__species', 'opsin__accession', 'reference__doi', 'source_record_id', 'inference_source')
    list_filter = ('status', ('duplicate_of', admin.EmptyFieldListFilter), 'is_inferred', 'source_dataset', 'opsin__gene_family')
    readonly_fields = ('mutation_build',)
    autocomplete_fields = ('opsin', 'reference', 'duplicate_of')
    actions = [approve_records, reject_records, 'repair_accessions']

    @admin.action(description='Repair mutant accession labels / recheck corrected constructs')
    def repair_accessions(self, request, queryset):
        if not request.user.has_perms(['core.add_opsin', 'core.change_opsin']):
            self.message_user(request, 'Repairing mutant proteins requires opsin-add and opsin-change permissions.', level='ERROR')
            return
        from .tuning_mutations import repair_inventory
        report = repair_inventory(apply=True, assay_ids=list(queryset.values_list('pk', flat=True)),
            actor=f'admin:{request.user.pk}', retry_unresolved=True)
        self.message_user(request, f'Accession repair: {report["counts"]}. Rerun the tuning builder to refresh candidate evidence.')

    @admin.display(description='Organism', ordering='opsin__genus')
    def get_opsin_organism(self, obj):
        return f"{obj.opsin.genus} {obj.opsin.species}" if obj.opsin else "Unknown"

@admin.register(CuratedSCP)
class CuratedSCPAdmin(ApprovalModelAdmin):
    form = ExtractionForm
    list_display = ('scpid', 'get_organism', 'phylum', 'photoreceptor_type', 'lambda_max', 'reference', 'status', 'source_dataset', 'duplicate_of')
    search_fields = ('genus', 'species', 'phylum', 'reference__doi', 'source_record_id', 'notes')
    list_filter = ('status', ('duplicate_of', admin.EmptyFieldListFilter), 'source_dataset', 'photoreceptor_type', 'chromophore')
    autocomplete_fields = ('reference', 'duplicate_of')

    @admin.display(description='Organism', ordering='genus')
    def get_organism(self, obj):
        return f"{obj.genus} {obj.species}"

@admin.register(DataSubmission)
class DataSubmissionAdmin(admin.ModelAdmin):
    list_display = ('data_type', 'genus', 'species', 'lambda_max', 'doi', 'status', 'submitted_at')
    list_filter = ('status', 'data_type', 'submitted_at')
    search_fields = ('genus', 'species', 'doi', 'notes', 'submitter_email')
    
    @admin.action(description='Mark selected as Integrated')
    def mark_integrated(self, request, queryset):
        queryset.update(status='APPROVED')
    
    actions = [mark_integrated]


@admin.register(VisualAcuity)
class VisualAcuityAdmin(ApprovalModelAdmin):
    form = ExtractionForm
    list_display = ('acuid', 'genus', 'species', 'eye_type', 'cpd', 'reference', 'status', 'source_record_id')
    list_filter = ('status', 'eye_type', 'source_dataset')
    search_fields = ('genus', 'species', 'source_record_id', 'reference__doi', 'reference__title', 'notes')
    readonly_fields = ('source_data', 'import_baseline', 'quality_flags')
    autocomplete_fields = ('reference',)


class ImmutableAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ReferenceMetadataAudit)
class ReferenceMetadataAuditAdmin(ImmutableAdmin):
    list_display = ('reference', 'field', 'decision', 'provider', 'retrieved_at', 'applied')
    list_filter = ('decision', 'provider', 'applied')
    search_fields = ('=reference__refid', 'field', 'reason', 'run_id')


@admin.register(SubmissionReceipt)
class SubmissionReceiptAdmin(ImmutableAdmin):
    list_display = ('id', 'reference', 'created_at', 'submitter_email')
    list_filter = ('created_at',)
    search_fields = ('reference__doi', 'reference__title', 'submitter_email', 'payload')

# Private literature inbox and run history.
from . import discovery_admin
from . import tuning_admin
