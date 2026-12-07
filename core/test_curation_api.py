import hashlib

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from .models import DiscoveryIdentifier, LiteratureCandidate, LiteratureTriage, Reference, VisualAcuity
from .literature_discovery import review_candidate
from .metadata_recovery import digest


TOKEN = 'test-credential'
HEADERS = {'HTTP_AUTHORIZATION': f'Bearer {TOKEN}'}


@override_settings(VPOD_CURATION_USERNAME='curation-worker',
                   VPOD_CURATION_TOKEN_SHA256=hashlib.sha256(TOKEN.encode()).hexdigest())
class CurationAPITests(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.worker = users.create_user('curation-worker')
        self.worker.user_permissions.add(Permission.objects.get(codename='triage_literature'))
        self.curator = users.create_superuser('human')
        self.api = APIClient()
        self.paper = LiteratureCandidate.objects.create(
            doi='10.1234/assays',
            title='Spectral sensitivity in a decapod visual pigment',
            source_url='https://europepmc.org/article/MED/123',
            metadata={'abstract': 'We measured absorbance after heterologous expression.',
                      'year_of_publication': 2026},
            categories=['Opsin search'],
        )
        DiscoveryIdentifier.objects.create(candidate=self.paper, value='doi:10.1234/assays',
                                           key=digest('doi:10.1234/assays'))
        self.queue_url = reverse('curation-queue')
        self.decision_url = reverse('curation-decision', args=[self.paper.pk])

    def decision(self, **changes):
        batch = self.api.get(self.queue_url, **HEADERS).json()
        self.assertEqual(batch['candidates'][0]['id'], self.paper.pk)
        paper = batch['candidates'][0]
        return {
            'version': paper['version'], 'decision': 'relevant', 'categories': ['heterologous'],
            'rationale': 'The abstract reports absorbance measurements after expression.',
            'evidence': [{'field': 'abstract', 'quote': 'measured absorbance after heterologous expression'}],
            **changes,
        }

    def test_api_requires_token_scoped_to_the_configured_user(self):
        self.assertEqual(self.api.get(self.queue_url).status_code, 401)
        payload = self.decision()
        self.api.force_login(self.curator)
        self.assertEqual(self.api.get(self.queue_url).status_code, 401)
        self.worker.user_permissions.clear()
        self.assertEqual(self.api.get(self.queue_url, **HEADERS).status_code, 403)
        self.worker.user_permissions.add(Permission.objects.get(codename='view_literaturecandidate'))
        self.assertEqual(self.api.get(self.queue_url, **HEADERS).status_code, 200)
        self.assertEqual(self.api.post(self.decision_url, payload, format='json', **HEADERS).status_code, 403)

    def test_relevant_handoff_is_private_pending_and_idempotent(self):
        payload = self.decision(status='APPROVED', approved_by=self.worker.pk)
        saved = self.api.post(self.decision_url, payload, format='json', **HEADERS)
        self.assertEqual(saved.status_code, 201, saved.json())
        self.assertEqual(saved.json()['reference_status'], 'PENDING')
        self.assertEqual(self.api.post(self.decision_url, payload, format='json', **HEADERS).status_code, 200)
        self.paper.refresh_from_db()
        self.assertEqual(self.paper.decision, 'HANDOFF')
        self.assertEqual(self.paper.reference.status, 'PENDING')
        self.assertIsNone(self.paper.reference.approved_by)
        self.assertIsNone(self.paper.reference.measurement_methods)
        self.assertEqual(self.paper.categories, ['Opsin search'])
        self.assertEqual(self.paper.triage.actor, self.worker)
        self.assertEqual(self.paper.triage.recommendation['categories'], ['heterologous'])
        self.assertEqual(self.paper.review_history.count(), 1)
        self.assertEqual(self.paper.review_history.get().after['actor_kind'], 'agent')
        self.assertEqual(Reference.objects.count(), 1)
        self.assertEqual(self.api.get(self.queue_url, **HEADERS).json()['candidates'], [])
        self.assertEqual(self.api.get('/api/references/').json(), [])
        self.assertEqual(self.api.patch(f'/api/references/{self.paper.reference_id}/',
                         {'status': 'APPROVED'}, format='json', **HEADERS).status_code, 405)

    def test_stale_snapshot_and_fabricated_quote_cannot_create_reference(self):
        payload = self.decision(evidence=[{'field': 'title', 'quote': 'unreported result'}])
        self.assertEqual(self.api.post(self.decision_url, payload, format='json', **HEADERS).status_code, 400)
        payload = self.decision()
        LiteratureCandidate.objects.filter(pk=self.paper.pk).update(decision='REJECTED')
        self.assertEqual(self.api.post(self.decision_url, payload, format='json', **HEADERS).status_code, 409)
        self.assertEqual(Reference.objects.count(), 0)
        self.assertEqual(LiteratureTriage.objects.count(), 0)

    def test_human_approval_releases_linked_data_submission(self):
        result = self.api.post(self.decision_url, self.decision(), format='json', **HEADERS)
        self.assertEqual(result.status_code, 201)
        measurement = {'submission_type': 'DATA', 'data_type': 'Visual Acuity', 'doi': self.paper.doi,
                       'genus': 'Example', 'species': 'example', 'cpd': 1.5}
        self.assertEqual(self.api.post('/api/submissions/', measurement, format='json').status_code, 400)
        self.assertEqual(VisualAcuity.objects.count(), 0)
        self.client.force_login(self.curator)
        response = self.client.post(reverse('admin:core_reference_changelist'), {
            'action': 'approve_records', '_selected_action': result.json()['reference_id'],
        })
        self.assertEqual(response.status_code, 302)
        self.paper.refresh_from_db()
        self.assertEqual(self.paper.reference.approved_by, self.curator)
        approval = self.paper.review_history.get(after__actor_kind='human')
        self.assertEqual(approval.after['reference_status'], 'APPROVED')
        self.assertEqual(self.api.post('/api/submissions/', measurement, format='json').status_code, 201)
        self.assertEqual(VisualAcuity.objects.get().status, 'PENDING')

    def test_rejected_archive_suppresses_repeat_public_submissions(self):
        payload = self.decision(decision='reject', categories=[], rationale='Outside the current scope.')
        self.assertEqual(self.api.post(self.decision_url, payload, format='json', **HEADERS).status_code, 201)
        alias = 'doi:10.1234/earlier-provider-alias'
        DiscoveryIdentifier.objects.create(candidate=self.paper, value=alias, key=digest(alias))
        for identifier in ('https://doi.org/10.1234/ASSAYS', 'https://EuropePMC.org:443/article/MED/123#section',
                           '10.1234/earlier-provider-alias'):
            response = self.api.post('/api/submissions/', {'submission_type': 'PUBLICATION', 'doi': identifier}, format='json')
            self.assertEqual(response.status_code, 400, response.json())
        self.assertEqual(Reference.objects.count(), 0)
        self.client.force_login(self.curator)
        inbox = reverse('admin:core_literaturecandidate_changelist')
        self.assertNotContains(self.client.get(inbox), self.paper.title)
        archive = self.client.get(inbox, {'queue': 'rejected'})
        self.assertContains(archive, self.paper.title)
        self.assertContains(archive, 'Rejected by agent curation-worker')

    def test_handoff_reuses_a_pending_reference(self):
        ref = Reference.objects.create(doi='https://doi.org/10.1234/ASSAYS', status='PENDING')
        result = self.api.post(self.decision_url, self.decision(), format='json', **HEADERS)
        self.assertEqual(result.status_code, 201)
        self.assertEqual(result.json()['reference_id'], ref.pk)
        self.assertEqual(Reference.objects.count(), 1)

    def test_human_deferred_papers_are_outside_the_agent_queue(self):
        payload = self.decision()
        self.paper.decision = 'DEFERRED'
        self.paper.save(update_fields=['decision'])
        self.assertEqual(self.api.get(self.queue_url, **HEADERS).json()['candidates'], [])
        self.assertEqual(self.api.post(self.decision_url, payload, format='json', **HEADERS).status_code, 409)

    def test_unreviewed_filter_skips_saved_agent_deferrals(self):
        payload = self.decision(decision='defer', categories=[], evidence=[], rationale='The method is unclear.')
        self.assertEqual(self.api.post(self.decision_url, payload, format='json', **HEADERS).status_code, 201)
        only_unreviewed = self.api.get(self.queue_url, {'only_unreviewed': 'true'}, **HEADERS).json()
        self.assertEqual(only_unreviewed['candidates'], [])
        batch = self.api.get(self.queue_url, **HEADERS).json()['candidates']
        self.assertEqual(batch[0]['id'], self.paper.pk)
        self.assertEqual(batch[0]['previous_defer_reason'], 'The method is unclear.')
        self.assertNotEqual(batch[0]['version'], payload['version'])

    def test_agent_can_revisit_a_deferral_and_preserve_previous_reasoning(self):
        first = self.decision(decision='defer', categories=[], evidence=[], rationale='The method is unclear.')
        self.assertEqual(self.api.post(self.decision_url, first, format='json', **HEADERS).status_code, 201)
        revisited = self.decision(source_kind='primary')
        result = self.api.post(self.decision_url, revisited, format='json', **HEADERS)
        self.assertEqual(result.status_code, 201, result.data)
        self.assertEqual(result.json()['reference_status'], 'PENDING')
        self.assertEqual(self.api.post(self.decision_url, revisited, format='json', **HEADERS).status_code, 200)
        self.assertEqual(self.api.post(self.decision_url, first, format='json', **HEADERS).status_code, 409)
        self.assertEqual(self.paper.review_history.count(), 2)
        self.assertEqual(self.paper.review_history.get(after__decision='HANDOFF').before['agent_recommendation']['rationale'],
                         'The method is unclear.')

    def test_human_review_protects_a_previous_agent_deferral_from_reevaluation(self):
        first = self.decision(decision='defer', categories=[], evidence=[], rationale='The method is unclear.')
        self.assertEqual(self.api.post(self.decision_url, first, format='json', **HEADERS).status_code, 201)
        revisit = self.decision()
        review_candidate(self.paper.pk, 'DEFERRED', 'NEEDS_DATA', 'Hold for human review.', self.curator)
        self.assertEqual(self.api.get(self.queue_url, **HEADERS).json()['candidates'], [])
        self.assertEqual(self.api.post(self.decision_url, revisit, format='json', **HEADERS).status_code, 409)

    def test_secondary_source_is_named_in_notes_and_handed_off_for_review(self):
        self.paper.title = 'Published visual acuity measurements across reef fish'
        self.paper.metadata['abstract'] = 'We compiled previously published visual acuity estimates.'
        self.paper.save(update_fields=['title', 'metadata'])
        payload = self.decision(
            categories=['acuity'], source_kind='secondary', rationale='The authors compiled published measurements.',
            evidence=[{'field': 'abstract', 'quote': 'compiled previously published visual acuity estimates'}],
        )
        result = self.api.post(self.decision_url, payload, format='json', **HEADERS)
        self.assertEqual(result.status_code, 201, result.data)
        self.paper.refresh_from_db()
        self.assertTrue(self.paper.review_note.startswith('Potential secondary source.'))
        self.assertEqual(self.paper.triage.recommendation['source_kind'], 'secondary')
        self.assertEqual(self.paper.review_history.get().note, self.paper.review_note)
        self.assertEqual(self.paper.reference.status, 'PENDING')

    def test_compilation_can_also_be_labeled_as_lambda_max_predictions(self):
        self.paper.title = 'Predicting opsin peak sensitivity across reef fish'
        self.paper.metadata['abstract'] = 'We compiled published pigment spectra and predicted opsin λmax from sequence.'
        self.paper.save(update_fields=['title', 'metadata'])
        payload = self.decision(
            categories=['other'], source_kind='secondary', predicts_lambda_max=True,
            rationale='The study combines published spectra with model estimates.',
            evidence=[{'field': 'abstract', 'quote': 'compiled published pigment spectra and predicted opsin λmax from sequence'}],
            priorities=['opsin-spectral-sensitivity', 'opsin-lambda-max-predictions'],
        )
        result = self.api.post(self.decision_url, payload, format='json', **HEADERS)
        self.assertEqual(result.status_code, 201, result.data)
        self.paper.refresh_from_db()
        self.assertTrue(self.paper.review_note.startswith('Potential secondary source. Predictions of λmax.'))
        self.assertTrue(self.paper.triage.recommendation['predicts_lambda_max'])
        self.assertEqual(self.paper.reference.status, 'PENDING')
        self.assertIsNone(self.paper.reference.measurement_methods)

    def test_human_rejection_in_references_moves_agent_handoff_to_rejected_view(self):
        result = self.api.post(self.decision_url, self.decision(), format='json', **HEADERS)
        self.assertEqual(result.status_code, 201)
        self.client.force_login(self.curator)
        self.client.post(reverse('admin:core_reference_changelist'), {
            'action': 'reject_records', '_selected_action': result.json()['reference_id'],
        })
        inbox = reverse('admin:core_literaturecandidate_changelist')
        self.assertNotContains(self.client.get(inbox, {'queue': 'references'}), self.paper.title)
        archive = self.client.get(inbox, {'queue': 'rejected'})
        self.assertContains(archive, self.paper.title)
        self.assertContains(archive, 'Rejected by human')

    def test_curator_can_correct_categories_without_rewriting_agent_decision(self):
        result = self.api.post(self.decision_url, self.decision(), format='json', **HEADERS)
        self.assertEqual(result.status_code, 201)
        self.client.force_login(self.curator)
        change_url = reverse('admin:core_literaturecandidate_change', args=[self.paper.pk])
        page = self.client.get(change_url)
        management = {}
        for inline in page.context['inline_admin_formsets']:
            form = inline.formset.management_form
            management.update({form.add_prefix(name): value for name, value in form.initial.items()})
        response = self.client.post(change_url, {**management,
            'decision': 'HANDOFF', 'data_status': 'NEEDS_DATA',
            'curated_categories': ['msp'], 'review_note': 'The measurements appear to use MSP.',
        })
        self.assertEqual(response.status_code, 302, response.context.get('errors') if response.context else None)
        self.paper.refresh_from_db()
        self.assertEqual(self.paper.curated_categories, ['msp'])
        self.assertEqual(self.paper.triage.recommendation['categories'], ['heterologous'])
        self.assertEqual(self.paper.reference.status, 'PENDING')
        self.assertContains(self.client.get(result.json()['reference_path']), 'Microspectrophotometry (MSP)')
