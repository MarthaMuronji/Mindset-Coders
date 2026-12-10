"""Send a plain text notification email through Brevo's HTTPS API.

Only the Python standard library is used here, so no package is added to
requirements.txt. Sending is best effort: every problem is logged as a short
warning and the function always returns quietly.
"""
import json
import logging
import os
import urllib.error
import urllib.request

logger = logging.getLogger(__name__)

BREVO_SEND_URL = 'https://api.brevo.com/v3/smtp/email'
SUBJECT = 'New message from the Mindset Coders website'
TIMEOUT_SECONDS = 8
REGISTRATION_TIMEOUT_SECONDS = 3


def _build_text(contact_message, team_url, review_url=None):
    """Plain text body for one saved contact message."""
    lines = [
        'You have a new message from the website contact form.',
        '',
        'Name: {}'.format(contact_message.name),
        'Email: {}'.format(contact_message.email),
    ]
    # The phone line belongs to contact messages only: a story carries no
    # phone number, so its email keeps exactly the lines it had before
    phone = getattr(contact_message, 'phone', '')
    if phone:
        lines.append('Phone: {}'.format(phone))
    # Only mention the role when the model actually has that field
    if hasattr(contact_message, 'role'):
        lines.append('Role: {}'.format(contact_message.role))
    lines.append('Sent: {}'.format(getattr(contact_message, 'created_at', None)))
    # A story submission carries its text in "story" instead of "message";
    # contact messages keep exactly the body they had before
    if hasattr(contact_message, 'story'):
        body = contact_message.story
    else:
        body = getattr(contact_message, 'message', '')
    team_link_label = (
        'All messages are in the admin: {}'.format(team_url)
        if hasattr(contact_message, 'story')
        else 'All messages are in the team area: {}'.format(team_url)
    )
    lines.extend([
        '',
        'Message:',
        str(body),
        '',
        team_link_label,
    ])
    # Stories also get the review page link, so the team can read and
    # publish them on the site. Contact messages never get this line.
    if review_url:
        lines.extend([
            '',
            'Review this story: {}'.format(review_url),
        ])
    return '\n'.join(lines)


def send_contact_notification(contact_message, team_url, review_url=None):
    """Email the team about one saved contact message. Never raises."""
    api_key = os.environ.get('BREVO_API_KEY')
    notify_raw = os.environ.get('CONTACT_NOTIFY_EMAIL')
    from_email = os.environ.get('CONTACT_FROM_EMAIL')
    recipients = [a.strip() for a in notify_raw.split(',') if a.strip()] if notify_raw else []

    # Without these three the feature is off, so local development needs no setup
    if not api_key or not recipients or not from_email:
        return

    try:
        payload = {
            'sender': {
                'name': os.environ.get('CONTACT_FROM_NAME', 'Mindset Coders Website'),
                'email': from_email,
            },
            'to': [{'email': address} for address in recipients],
            'replyTo': {
                'email': contact_message.email,
                'name': contact_message.name,
            },
            'subject': SUBJECT,
            'textContent': _build_text(contact_message, team_url, review_url),
        }
        request = urllib.request.Request(
            BREVO_SEND_URL,
            data=json.dumps(payload).encode('utf-8'),
            headers={
                'api-key': api_key,
                'content-type': 'application/json',
                'accept': 'application/json',
            },
            method='POST',
        )
        response = urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS)
        try:
            response.read()
        finally:
            response.close()
    except urllib.error.HTTPError as exc:
        # Log only the status, never the api key or the message content
        logger.warning('Contact notification email failed with HTTP status %s', exc.code)
    except Exception as exc:
        logger.warning('Contact notification email failed (%s)', type(exc).__name__)


def send_team_invite(email, invite_url):
    """Send only a short instruction and the one-time team invitation link."""
    api_key = os.environ.get('BREVO_API_KEY')
    from_email = os.environ.get('CONTACT_FROM_EMAIL')
    if not api_key or not from_email or not email:
        return False
    try:
        payload = {
            'sender': {
                'name': os.environ.get('CONTACT_FROM_NAME', 'Mindset Coders Website'),
                'email': from_email,
            },
            'to': [{'email': email}],
            'subject': 'Mindset Coders team invitation',
            'textContent': 'Set your password using this one-time team invitation link:\n\n{}'.format(
                invite_url
            ),
        }
        request = urllib.request.Request(
            BREVO_SEND_URL,
            data=json.dumps(payload).encode('utf-8'),
            headers={
                'api-key': api_key,
                'content-type': 'application/json',
                'accept': 'application/json',
            },
            method='POST',
        )
        response = urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS)
        try:
            response.read()
        finally:
            response.close()
        return True
    except urllib.error.HTTPError as exc:
        logger.warning('Team invitation email failed with HTTP status %s', exc.code)
    except Exception as exc:
        logger.warning('Team invitation email failed (%s)', type(exc).__name__)
    return False


def send_team_password_reset(email, username, reset_url):
    """Send a short password reset message without logging account details."""
    api_key = os.environ.get('BREVO_API_KEY')
    from_email = os.environ.get('CONTACT_FROM_EMAIL')
    if not api_key or not from_email or not email:
        logger.warning(
            'Team password reset email not sent because Brevo is not configured'
        )
        return False

    try:
        payload = {
            'sender': {
                'name': os.environ.get('CONTACT_FROM_NAME', 'Mindset Coders Website'),
                'email': from_email,
            },
            'to': [{'email': email}],
            'subject': 'Reset your Mindset Coders team password',
            'textContent': (
                'Hello. Someone asked to reset the password for the Mindset Coders '
                'team account that uses this email address. Your username is: '
                '{}. Open this link to set a new password: {}. If you did not ask '
                'for this, you can ignore this email and your password will stay '
                'the same.'
            ).format(username, reset_url),
        }
        request = urllib.request.Request(
            BREVO_SEND_URL,
            data=json.dumps(payload).encode('utf-8'),
            headers={
                'api-key': api_key,
                'content-type': 'application/json',
                'accept': 'application/json',
            },
            method='POST',
        )
        response = urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS)
        try:
            response.read()
        finally:
            response.close()
        return True
    except urllib.error.HTTPError as exc:
        logger.warning(
            'Team password reset email failed with HTTP status %s', exc.code
        )
    except Exception as exc:
        logger.warning(
            'Team password reset email failed (%s)', type(exc).__name__
        )
    return False
