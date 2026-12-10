"""Database backed tests for duplicate protection on the Join page."""

from datetime import timedelta
import time
from unittest import mock

from django.core.signing import TimestampSigner
from django.test import TestCase
from django.utils import timezone

from .models import Registration
from .spam import FORM_TIMESTAMP_SALT


def _valid_post(**overrides):
    data = {
        'parent_name': 'Test Parent',
        'parent_email': 'parent@example.com',
        'parent_phone': '0772 123 456',
        'learner_name': 'Test Learner',
        'learner_age': '10',
        'school_name': '',
        'programme': 'holiday',
        'stage': 'discover',
        'payment_method': 'online',
        'consent': 'on',
        'website': '',
        'form_timestamp': TimestampSigner(
            salt=FORM_TIMESTAMP_SALT
        ).sign(str(int(time.time()) - 4)),
    }
    data.update(overrides)
    return data


class JoinDuplicateProtectionTests(TestCase):
    def test_posting_twice_with_same_token_creates_one_row_and_notifies_once(self):
        token = self.client.get('/join/?programme=holiday').context['submission_token']
        payload = _valid_post(submission_token=token)

        with mock.patch('core.registration.send_registration_notification') as notify:
            first = self.client.post('/join/', payload)
            second = self.client.post('/join/', payload)

        self.assertEqual(Registration.objects.count(), 1)
        self.assertEqual(first.status_code, 302)
        self.assertEqual(second.status_code, 302)
        self.assertEqual(first['Location'], second['Location'])
        self.assertEqual(notify.call_count, 1)

    def test_unique_constraint_race_redirects_to_existing_row(self):
        existing = Registration.objects.create(
            parent_name='Test Parent',
            parent_email='parent@example.com',
            parent_phone='+256772123456',
            learner_name='Test Learner',
            learner_age=10,
            programme='holiday',
            stage='discover',
            payment_method='cash',
            amount_due=150000,
            consent=True,
            submission_token='race-token-123',
        )
        payload = _valid_post(
            submission_token='race-token-123',
            payment_method='online',
        )

        with mock.patch(
            'core.registration._find_by_submission_token',
            side_effect=[None, existing],
        ):
            with mock.patch(
                'core.registration._find_recent_duplicate',
                return_value=None,
            ):
                with mock.patch(
                    'core.registration.send_registration_notification'
                ) as notify:
                    response = self.client.post('/join/', payload)

        self.assertEqual(Registration.objects.count(), 1)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response['Location'],
            '/join/thanks/?programme=holiday&stage=discover&method=cash',
        )
        notify.assert_not_called()

    def test_same_phone_learner_programme_and_stage_within_15_minutes_creates_one_row(self):
        first_token = self.client.get('/join/?programme=holiday').context['submission_token']
        second_token = self.client.get('/join/?programme=holiday').context['submission_token']

        with mock.patch('core.registration.send_registration_notification') as notify:
            first = self.client.post(
                '/join/',
                _valid_post(submission_token=first_token, payment_method='online'),
            )
            second = self.client.post(
                '/join/',
                _valid_post(
                    submission_token=second_token,
                    parent_phone='+256772123456',
                    learner_name='  test   learner ',
                    payment_method='cash',
                ),
            )

        self.assertEqual(Registration.objects.count(), 1)
        self.assertEqual(first.status_code, 302)
        self.assertEqual(second.status_code, 302)
        self.assertEqual(
            second['Location'],
            '/join/thanks/?programme=holiday&stage=discover&method=online',
        )
        self.assertEqual(notify.call_count, 1)

    def test_different_learner_name_within_15_minutes_creates_two_rows(self):
        first_token = self.client.get('/join/?programme=holiday').context['submission_token']
        second_token = self.client.get('/join/?programme=holiday').context['submission_token']

        with mock.patch('core.registration.send_registration_notification') as notify:
            first = self.client.post(
                '/join/',
                _valid_post(submission_token=first_token, learner_name='First Child'),
            )
            second = self.client.post(
                '/join/',
                _valid_post(submission_token=second_token, learner_name='Second Child'),
            )

        self.assertEqual(Registration.objects.count(), 2)
        self.assertEqual(first.status_code, 302)
        self.assertEqual(second.status_code, 302)
        self.assertEqual(notify.call_count, 2)

    def test_same_details_after_more_than_15_minutes_creates_new_row(self):
        first_token = self.client.get('/join/?programme=holiday').context['submission_token']
        second_token = self.client.get('/join/?programme=holiday').context['submission_token']

        with mock.patch('core.registration.send_registration_notification') as notify:
            self.client.post(
                '/join/',
                _valid_post(submission_token=first_token),
            )
            existing = Registration.objects.get()
            Registration.objects.filter(pk=existing.pk).update(
                created_at=timezone.now() - timedelta(minutes=16)
            )
            second = self.client.post(
                '/join/',
                _valid_post(submission_token=second_token),
            )

        self.assertEqual(Registration.objects.count(), 2)
        self.assertEqual(second.status_code, 302)
        self.assertEqual(notify.call_count, 2)

    def test_cancelled_or_anonymised_recent_row_does_not_block_new_registration(self):
        Registration.objects.create(
            parent_name='Test Parent',
            parent_email='parent@example.com',
            parent_phone='+256772123456',
            learner_name='Test Learner',
            learner_age=10,
            programme='holiday',
            stage='discover',
            payment_method='online',
            payment_status='cancelled',
            amount_due=150000,
            consent=True,
        )
        Registration.objects.create(
            parent_name='Removed',
            parent_email='Removed',
            parent_phone='Removed',
            learner_name='Removed',
            learner_age=10,
            programme='holiday',
            stage='discover',
            payment_method='online',
            amount_due=150000,
            consent=True,
        )
        token = self.client.get('/join/?programme=holiday').context['submission_token']

        with mock.patch('core.registration.send_registration_notification') as notify:
            response = self.client.post(
                '/join/',
                _valid_post(submission_token=token),
            )

        self.assertEqual(Registration.objects.count(), 3)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(notify.call_count, 1)
