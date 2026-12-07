from datetime import datetime
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import OperationalError
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from .models import AuditEvent, Post


class BlogEditorTests(TestCase):
    reminder = (
        'Before you publish: no photos of children without parent consent, no school names '
        'or partnership details unless confirmed, and no dates or fees that are not final.'
    )
    fields = {
        'title': 'First editor post',
        'excerpt': 'A short summary for the post.',
        'category': 'education',
        'author': '',
        'content': '<p>Safe body</p><script>alert("example")</script>',
    }

    def setUp(self):
        self.owner = self.make_role_user('Owner')
        self.non_owner = self.make_role_user('Communications')
        self.post = Post.objects.create(
            title='Existing draft',
            excerpt='An existing summary.',
            content='Existing body.',
        )

    def make_role_user(self, role):
        user = get_user_model().objects.create_user(
            username=role.lower().replace(' ', '-'),
            password='team-test-password',
        )
        group, _created = Group.objects.get_or_create(name=role)
        user.groups.add(group)
        return user

    def login_owner(self):
        self.client.force_login(self.owner)

    def editor_urls(self):
        return (
            reverse('team_blog_posts'),
            reverse('team_blog_create'),
            reverse('team_blog_edit', kwargs={'pk': self.post.pk}),
            reverse('team_blog_preview', kwargs={'pk': self.post.pk}),
            reverse('team_blog_delete', kwargs={'pk': self.post.pk}),
        )

    def test_anonymous_visitors_are_redirected_from_every_editor_page(self):
        for url in self.editor_urls():
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertRedirects(
                    response,
                    '{}?next={}'.format(reverse('team_login'), url),
                )

    def test_non_owner_is_refused_on_every_editor_page(self):
        client = Client()
        client.force_login(self.non_owner)
        for url in self.editor_urls():
            with self.subTest(url=url):
                response = client.get(url)
                self.assertEqual(response.status_code, 403)
                self.assertContains(response, 'You do not have access', status_code=403)

    def test_owner_can_create_edit_preview_publish_unpublish_republish_and_delete(self):
        self.login_owner()
        new_url = reverse('team_blog_create')
        response = self.client.get(new_url)
        self.assertContains(response, self.reminder)
        response = self.client.post(new_url, {**self.fields, 'action': 'save_draft'})
        self.assertEqual(response.status_code, 302)
        post = Post.objects.get(title=self.fields['title'])
        self.assertFalse(post.published)
        self.assertEqual(post.author, 'Mindset Coders Team')
        self.assertEqual(post.content, '<p>Safe body</p>')
        slug = post.slug

        edit_url = reverse('team_blog_edit', kwargs={'pk': post.pk})
        self.assertContains(self.client.get(edit_url), self.reminder)
        edit_data = {**self.fields, 'title': 'Edited title', 'action': 'save_draft'}
        self.client.post(edit_url, edit_data)
        post.refresh_from_db()
        self.assertEqual(post.slug, slug)

        preview_url = reverse('team_blog_preview', kwargs={'pk': post.pk})
        preview = self.client.get(preview_url)
        self.assertContains(preview, 'Preview, not published')
        self.assertContains(preview, '<meta name="robots" content="noindex, nofollow">')
        self.assertEqual(preview['X-Robots-Tag'], 'noindex, nofollow')
        self.assertContains(preview, 'Safe body')
        self.assertNotContains(preview, '<script>alert')
        self.assertNotContains(preview, 'alert(&quot;example&quot;)')

        publish_url = reverse('team_blog_edit', kwargs={'pk': post.pk})
        self.client.post(publish_url, {**edit_data, 'action': 'publish'})
        post.refresh_from_db()
        first_published_at = post.published_at
        self.assertTrue(post.published)
        self.assertIsNotNone(first_published_at)
        public_url = reverse('blog_detail', kwargs={'slug': slug})
        public = self.client.get(public_url)
        self.assertContains(public, 'Safe body')
        self.assertNotContains(public, '<script>alert')
        self.assertNotContains(public, 'alert(&quot;example&quot;)')

        self.client.post(publish_url, {**edit_data, 'action': 'unpublish'})
        post.refresh_from_db()
        self.assertFalse(post.published)
        self.assertEqual(post.published_at, first_published_at)
        self.client.post(publish_url, {**edit_data, 'action': 'publish'})
        post.refresh_from_db()
        self.assertTrue(post.published)
        self.assertEqual(post.published_at, first_published_at)

        delete_url = reverse('team_blog_delete', kwargs={'pk': post.pk})
        self.client.get(delete_url)
        self.assertTrue(Post.objects.filter(pk=post.pk).exists())
        response = self.client.post(delete_url, {'confirmed': 'true'})
        self.assertRedirects(response, reverse('team_blog_posts'))
        self.assertFalse(Post.objects.filter(pk=post.pk).exists())

        events = list(AuditEvent.objects.filter(object_type='Post').order_by('pk'))
        self.assertEqual(
            [event.action for event in events],
            [
                'post_created', 'post_updated', 'post_updated', 'post_published',
                'post_updated', 'post_unpublished', 'post_updated',
                'post_published', 'post_deleted',
            ],
        )
        for event in events:
            with self.subTest(action=event.action):
                self.assertEqual(event.username, '')
                self.assertIsNone(event.user_id)
                self.assertNotIn('Edited title', event.detail)
                self.assertNotIn('<script>', event.detail)
                self.assertNotIn('example', event.detail)

    def test_draft_is_not_public_or_in_sitemap_and_filters_work(self):
        self.login_owner()
        listing = self.client.get(reverse('team_blog_posts'))
        self.assertContains(listing, 'Existing draft')
        self.assertContains(listing, 'Drafts')
        self.assertNotContains(self.client.get('/the-mindset-edit/'), 'Existing draft')
        self.assertEqual(
            self.client.get(reverse('blog_detail', kwargs={'slug': self.post.slug})).status_code,
            404,
        )
        self.assertNotContains(self.client.get('/sitemap.xml'), '/the-mindset-edit/')
        self.assertContains(self.client.get(reverse('team_blog_posts') + '?status=draft'), 'Existing draft')
        self.assertNotContains(self.client.get(reverse('team_blog_posts') + '?status=published'), 'Existing draft')

    def test_publish_requires_title_excerpt_category_and_content(self):
        self.login_owner()
        for field, message in (
            ('title', 'Enter a title before publishing.'),
            ('excerpt', 'Enter an excerpt before publishing.'),
            ('category', 'Enter a category before publishing.'),
            ('content', 'Enter content before publishing.'),
        ):
            data = dict(self.fields)
            data[field] = ''
            with self.subTest(field=field):
                response = self.client.post(reverse('team_blog_create'), {**data, 'action': 'publish'})
                self.assertContains(response, message)
                self.assertEqual(Post.objects.filter(title=self.fields['title']).count(), 0)

    def test_draft_saves_without_a_category_and_publishing_then_requires_one(self):
        self.login_owner()
        draft_data = {**self.fields, 'category': ''}
        response = self.client.post(
            reverse('team_blog_create'),
            {**draft_data, 'action': 'save_draft'},
        )
        self.assertEqual(response.status_code, 302)
        post = Post.objects.get(title=self.fields['title'])
        self.assertEqual(post.category, '')
        self.assertFalse(post.published)

        edit_url = reverse('team_blog_edit', kwargs={'pk': post.pk})
        response = self.client.post(edit_url, {**draft_data, 'action': 'publish'})
        self.assertContains(response, 'Enter a category before publishing.')
        post.refresh_from_db()
        self.assertFalse(post.published)

        response = self.client.post(
            edit_url,
            {**self.fields, 'action': 'publish'},
        )
        self.assertEqual(response.status_code, 302)
        post.refresh_from_db()
        self.assertTrue(post.published)
        self.assertEqual(post.category, 'education')
        listing = self.client.get(reverse('team_blog_posts'))
        self.assertContains(listing, 'Education')

    def test_get_requests_do_not_change_post_state(self):
        self.login_owner()
        edit_url = reverse('team_blog_edit', kwargs={'pk': self.post.pk})
        self.client.get(reverse('team_blog_create') + '?action=publish')
        self.client.get(edit_url + '?action=publish')
        self.client.get(edit_url + '?action=unpublish')
        self.client.get(reverse('team_blog_delete', kwargs={'pk': self.post.pk}))
        self.post.refresh_from_db()
        self.assertFalse(self.post.published)
        self.assertEqual(Post.objects.count(), 1)
        self.assertEqual(AuditEvent.objects.filter(object_type='Post').count(), 0)

    def test_csrf_is_required_for_state_changes(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        response = client.post(reverse('team_blog_create'), {**self.fields, 'action': 'publish'})
        self.assertEqual(response.status_code, 403)

    def test_database_save_error_shows_retry_message_and_keeps_typed_values(self):
        self.login_owner()
        with mock.patch('core.views.Post.save', side_effect=OperationalError('database unavailable')):
            response = self.client.post(
                reverse('team_blog_create'),
                {**self.fields, 'action': 'save_draft'},
            )
        self.assertContains(response, 'Sorry, your post could not be saved. Please try again in a moment.')
        self.assertContains(response, self.fields['title'])
        self.assertContains(response, self.fields['excerpt'])
        self.assertContains(response, 'Safe body')
        self.assertNotContains(response, '<script>alert')

    def test_blog_navigation_is_visible_only_to_owner(self):
        owner_client = Client()
        owner_client.force_login(self.owner)
        other_client = Client()
        other_client.force_login(self.non_owner)
        self.assertContains(owner_client.get(reverse('team_home')), 'href="/team/blog/"')
        self.assertContains(owner_client.get(reverse('team_home')), 'The Mindset Edit')
        self.assertNotContains(other_client.get(reverse('team_home')), 'href="/team/blog/"')

    def test_public_blog_uses_published_date_for_display_and_order(self):
        old_published = timezone.make_aware(datetime(2025, 2, 1, 12, 0))
        new_published = timezone.make_aware(datetime(2026, 4, 1, 12, 0))
        old = Post.objects.create(
            title='Older publication', excerpt='Older excerpt', content='Older body',
            published=True, published_at=old_published,
        )
        new = Post.objects.create(
            title='Newer publication', excerpt='Newer excerpt', content='Newer body',
            published=True, published_at=new_published,
        )
        fallback = Post.objects.create(
            title='Created date fallback', excerpt='Fallback excerpt', content='Fallback body',
            published=True, created_at=timezone.make_aware(datetime(2026, 8, 1, 12, 0)),
        )
        listing = self.client.get('/the-mindset-edit/').content.decode()
        self.assertLess(listing.index(fallback.title), listing.index(new.title))
        self.assertLess(listing.index(new.title), listing.index(old.title))
        self.assertIn('April 1, 2026', listing)
        detail = self.client.get(reverse('blog_detail', kwargs={'slug': new.slug}))
        self.assertContains(detail, 'April 1, 2026')
