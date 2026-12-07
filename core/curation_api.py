"""Private, token-scoped queue and decision endpoints for scheduled curation."""
import hashlib
import hmac
import json

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as ModelValidationError
from django.db import transaction
from django.db.models import OuterRef, Q, Subquery
from django.db.models.fields.json import KeyTextTransform
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from rest_framework import authentication, exceptions, permissions, serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from .bibliography import plain_text
from .literature_discovery import link_pending_reference
from .metadata_recovery import digest
from .models import DiscoveryReviewEvent, LiteratureCandidate, LiteratureTriage, Reference


CATEGORIES = {
    'heterologous': 'Heterologous expression',
    'msp': 'Microspectrophotometry (MSP)',
    'scp': 'Single-cell photometry (SCP)',
    'erg': 'Electroretinography (ERG)',
    'acuity': 'Visual acuity',
    'other': 'Other relevant measurements',
}
DECISIONS = {'relevant': 'HANDOFF', 'reject': 'REJECTED', 'defer': 'DEFERRED'}
SOURCE_KINDS = {
    'primary': '',
    'secondary': 'Potential secondary source. ',
    'mixed': 'Primary measurements and potential secondary source material. ',
}


class CurationAuthentication(authentication.BaseAuthentication):
    def authenticate_header(self, request):
        return 'Bearer'

    def authenticate(self, request):
        parts = authentication.get_authorization_header(request).split()
        if not parts:
            return None
        expected = settings.VPOD_CURATION_TOKEN_SHA256
        if (len(parts) != 2 or parts[0].lower() != b'bearer' or not settings.VPOD_CURATION_USERNAME
                or not expected or not hmac.compare_digest(hashlib.sha256(parts[1]).hexdigest(), expected)):
            raise exceptions.AuthenticationFailed('Invalid curation credential.')
        user = get_user_model().objects.filter(username=settings.VPOD_CURATION_USERNAME, is_active=True).first()
        if not user:
            raise exceptions.AuthenticationFailed('Invalid curation credential.')
        return user, None


class CanTriage(permissions.BasePermission):
    def has_permission(self, request, view):
        return request.user.has_perm('core.triage_literature') or (
            request.method in permissions.SAFE_METHODS and request.user.has_perm('core.view_literaturecandidate')
        )


class CurationView(APIView):
    authentication_classes = [CurationAuthentication]
    permission_classes = [CanTriage]

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response['Cache-Control'] = 'no-store'
        return response


def rubric():
    with (settings.BASE_DIR / 'config' / 'literature-curation.json').open(encoding='utf-8') as config:
        context = json.load(config)
    return {**context, 'categories': CATEGORIES}


def candidate_snapshot(candidate):
    abstract = candidate.metadata.get('abstract')
    if not isinstance(abstract, str) or not abstract.strip():
        abstract = (candidate.evidence.filter(metadata__has_key='abstract').exclude(metadata__abstract='')
                    .order_by('-retrieved_at', '-pk').values_list('metadata__abstract', flat=True).first())
    return {
        'id': candidate.pk,
        'title': plain_text(candidate.title) or '',
        'abstract': (plain_text(abstract) or '')[:12000] if isinstance(abstract, str) else '',
        'doi': candidate.doi,
        'source_url': candidate.source_url,
        'year': candidate.metadata.get('year_of_publication'),
        'search_categories': candidate.categories,
    }


def snapshot_version(snapshot, candidate, context, triage):
    return digest([snapshot, candidate.decision, candidate.reference_id, context,
                   triage.submission_hash if triage else None])


def eligible_candidates(only_unreviewed=False):
    queue = LiteratureCandidate.objects.filter(reference__isnull=True)
    new = Q(decision='NEW', triage__isnull=True)
    if only_unreviewed:
        return queue.filter(new)

    latest_review = (DiscoveryReviewEvent.objects.filter(candidate_id=OuterRef('pk'))
                     .annotate(actor_kind=KeyTextTransform('actor_kind', 'after'))
                     .order_by('-reviewed_at', '-pk').values('actor_kind')[:1])
    agent_deferred = Q(decision='DEFERRED', triage__recommendation__decision='defer', last_reviewer_kind='agent')
    return queue.alias(last_reviewer_kind=Subquery(latest_review)).filter(new | agent_deferred)


class QueueParameters(serializers.Serializer):
    limit = serializers.IntegerField(default=15, min_value=1, max_value=30)
    only_unreviewed = serializers.BooleanField(default=False)


class CurationQueue(CurationView):
    def get(self, request):
        params = QueueParameters(data=request.query_params)
        params.is_valid(raise_exception=True)
        context = rubric()
        queue = eligible_candidates(params.validated_data['only_unreviewed']).select_related('triage')
        approved = Reference.objects.filter(status='APPROVED').order_by()
        coverage = {
            'approved_references': approved.count(),
            'references_with_heterologous_data': approved.filter(heterologous_assays__status='APPROVED').distinct().count(),
            'references_with_msp_or_scp_data': approved.filter(scp_assays__status='APPROVED').distinct().count(),
            'references_with_acuity_data': approved.filter(acuity_observations__status='APPROVED').distinct().count(),
        }
        candidates = []
        for candidate in queue.order_by('first_seen', 'pk')[:params.validated_data['limit']]:
            snapshot = candidate_snapshot(candidate)
            triage = getattr(candidate, 'triage', None)
            entry = {**snapshot, 'version': snapshot_version(snapshot, candidate, context, triage)}
            if triage:
                entry['previous_defer_reason'] = triage.recommendation['rationale']
            candidates.append(entry)
        return Response({'rubric': context, 'coverage': coverage, 'candidates': candidates})


class EvidenceInput(serializers.Serializer):
    field = serializers.ChoiceField(choices=('title', 'abstract'))
    quote = serializers.CharField(max_length=500, min_length=4)


class DecisionInput(serializers.Serializer):
    version = serializers.RegexField(r'^[a-f0-9]{64}\Z', max_length=64)
    decision = serializers.ChoiceField(choices=DECISIONS)
    categories = serializers.ListField(child=serializers.ChoiceField(choices=CATEGORIES), max_length=len(CATEGORIES))
    rationale = serializers.CharField(max_length=1500)
    evidence = EvidenceInput(many=True, max_length=5)
    priorities = serializers.ListField(child=serializers.CharField(max_length=100), default=list, max_length=10)
    source_kind = serializers.ChoiceField(choices=SOURCE_KINDS, required=False)
    predicts_lambda_max = serializers.BooleanField(required=False)
    model = serializers.CharField(max_length=100, required=False)

    def validate(self, attrs):
        relevant = attrs['decision'] == 'relevant'
        if relevant != bool(attrs['categories']):
            raise serializers.ValidationError({'categories': 'Supply categories for relevant papers only.'})
        if len(set(attrs['categories'])) != len(attrs['categories']):
            raise serializers.ValidationError({'categories': 'Each category may appear once.'})
        if attrs['decision'] != 'defer' and not attrs['evidence']:
            raise serializers.ValidationError({'evidence': 'Cite a title or abstract excerpt.'})
        if not relevant and attrs['priorities']:
            raise serializers.ValidationError({'priorities': 'Match priorities only for relevant papers.'})
        if not relevant and 'source_kind' in attrs:
            raise serializers.ValidationError({'source_kind': 'Classify sources only for relevant papers.'})
        if not relevant and attrs.get('predicts_lambda_max'):
            raise serializers.ValidationError({'predicts_lambda_max': 'Label predictions only for relevant papers.'})
        return attrs


class CurationConflict(exceptions.APIException):
    status_code = 409
    default_detail = 'This paper changed after it was read. Fetch a fresh batch.'


class CurationDecision(CurationView):
    @transaction.atomic
    def post(self, request, pk):
        serializer = DecisionInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        decision = serializer.validated_data
        fingerprint = digest(dict(decision))
        candidate = get_object_or_404(LiteratureCandidate.objects.select_for_update(), pk=pk)
        existing = LiteratureTriage.objects.filter(candidate=candidate).first()
        retry = existing and existing.submission_hash == fingerprint and existing.actor_id == request.user.pk
        if not retry:
            self.record(candidate, request.user, decision, fingerprint, existing)
        return Response({
            'candidate_id': candidate.pk,
            'decision': candidate.decision,
            'reference_id': candidate.reference_id,
            'reference_status': candidate.reference.status if candidate.reference_id else None,
            'reference_path': reverse('admin:core_reference_change', args=[candidate.reference_id]) if candidate.reference_id else None,
        }, status=200 if retry else 201)

    def record(self, candidate, user, decision, fingerprint, existing):
        context = rubric()
        snapshot = candidate_snapshot(candidate)
        if (decision['version'] != snapshot_version(snapshot, candidate, context, existing)
                or not eligible_candidates().filter(pk=candidate.pk).exists()):
            raise CurationConflict()
        priority_ids = {priority['id'] for priority in context['priorities']}
        if not set(decision['priorities']) <= priority_ids:
            raise serializers.ValidationError({'priorities': 'Use IDs from the current rubric.'})
        for item in decision['evidence']:
            if ' '.join(item['quote'].split()) not in ' '.join(snapshot[item['field']].split()):
                raise serializers.ValidationError({'evidence': 'Quote the supplied title or abstract verbatim.'})

        before = {'decision': candidate.decision, 'reference_id': candidate.reference_id}
        if existing:
            before.update(agent_id=existing.actor_id, agent_recommendation=existing.recommendation)
        candidate.decision = DECISIONS[decision['decision']]
        if candidate.decision == 'HANDOFF':
            try:
                candidate.reference = link_pending_reference(candidate, user, by_agent=True)
            except ModelValidationError as exc:
                raise serializers.ValidationError({'reference': exc.messages}) from exc
        prefix = SOURCE_KINDS.get(decision.get('source_kind'), '')
        if decision.get('predicts_lambda_max'):
            prefix += 'Predictions of λmax. '
        candidate.review_note = prefix + decision['rationale']
        candidate.save(update_fields=['decision', 'reference', 'review_note'])
        triage = existing or LiteratureTriage(candidate=candidate)
        triage.actor = user
        triage.submission_hash = fingerprint
        triage.recommendation = {
            **decision, 'rationale': candidate.review_note, 'rubric': context,
            'reference_id': candidate.reference_id, 'reviewed_at': timezone.now().isoformat(),
        }
        triage.save()
        DiscoveryReviewEvent.objects.create(
            candidate=candidate, reviewer=user, before=before,
            after={'decision': candidate.decision, 'reference_id': candidate.reference_id, 'actor_kind': 'agent'},
            note=candidate.review_note,
        )
