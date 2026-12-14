from html import unescape
from pathlib import Path
from unittest import mock

from django.core.exceptions import ImproperlyConfigured
from django.db import OperationalError
from django.test import SimpleTestCase, TestCase

from .models import Post
from .sitemaps import PostSitemap, StaticViewSitemap


class BlogTests(TestCase):
    def make_post(self, **values):
        defaults = {
            'title': 'A first story',
            'excerpt': 'A short summary for readers.',
            'content': 'The story body.',
        }
        defaults.update(values)
        return Post.objects.create(**defaults)

    def test_new_posts_get_unique_slugs_and_keep_them_on_later_saves(self):
        first = self.make_post(title='Same title')
        second = self.make_post(title='Same title')
        blank = self.make_post(title='!!!')

        self.assertEqual(first.slug, 'same-title')
        self.assertEqual(second.slug, 'same-title-2')
        self.assertEqual(blank.slug, 'post')
        self.assertTrue(first.slug and second.slug and blank.slug)

        first.title = 'Changed title'
        first.save()
        first.refresh_from_db()
        self.assertEqual(first.slug, 'same-title')

    def test_only_published_posts_appear_on_list_detail_and_sitemap(self):
        draft = self.make_post(title='Draft story')
        published = self.make_post(title='Published story', published=True)

        listing = self.client.get('/the-mindset-edit/')
        self.assertContains(listing, 'Published story')
        self.assertNotContains(listing, 'Draft story')
        self.assertEqual(
            self.client.get('/the-mindset-edit/{}/'.format(draft.slug)).status_code,
            404,
        )
        self.assertContains(
            self.client.get('/the-mindset-edit/{}/'.format(published.slug)),
            'Published story',
        )

        self.assertNotIn(draft, PostSitemap().items())
        self.assertIn(published, PostSitemap().items())
        self.assertEqual(PostSitemap().lastmod(published), published.updated_at)
        xml = self.client.get('/sitemap.xml').content.decode()
        self.assertIn('/the-mindset-edit/', xml)
        self.assertIn('/the-mindset-edit/{}/'.format(published.slug), xml)
        self.assertNotIn('/blog/{}/'.format(published.slug), xml)
        self.assertNotIn('/blog/{}/'.format(draft.slug), xml)

    def test_new_addresses_work_and_the_old_addresses_redirect_for_good(self):
        post = self.make_post(title='Moved story', published=True)

        self.assertEqual(self.client.get('/the-mindset-edit/').status_code, 200)
        self.assertEqual(
            self.client.get('/the-mindset-edit/{}/'.format(post.slug)).status_code,
            200,
        )

        old_list = self.client.get('/blog/')
        self.assertRedirects(
            old_list,
            '/the-mindset-edit/',
            status_code=301,
            fetch_redirect_response=False,
        )
        old_detail = self.client.get('/blog/{}/'.format(post.slug))
        self.assertRedirects(
            old_detail,
            '/the-mindset-edit/{}/'.format(post.slug),
            status_code=301,
            fetch_redirect_response=False,
        )

    def test_blog_index_only_enters_sitemap_when_a_post_is_published(self):
        self.make_post(published=False)
        self.assertNotIn('blog', StaticViewSitemap().items())
        self.make_post(title='Published', published=True)
        self.assertIn('blog', StaticViewSitemap().items())

    def test_footer_link_is_hidden_without_posts_and_shown_with_published_post(self):
        self.make_post(published=False)
        self.assertNotContains(self.client.get('/'), '>The Mindset Edit</a>')
        self.make_post(title='Published', published=True)
        self.assertContains(
            self.client.get('/'),
            '<a href="/the-mindset-edit/">The Mindset Edit</a>',
        )

    def test_list_page_copy_title_description_and_empty_state(self):
        response = self.client.get('/the-mindset-edit/')
        body = unescape(response.content.decode())

        self.assertContains(
            response,
            '<title>The Mindset Edit | Mindset Coders Uganda</title>',
        )
        self.assertContains(
            response,
            '<meta name="description" content="Stories, ideas and perspectives on '
            'learning, innovation and human potential, from Africa to the world.">',
        )
        self.assertContains(
            response,
            '<link rel="canonical" href="http://testserver/the-mindset-edit/">',
        )
        self.assertContains(
            response,
            '<meta property="og:url" content="http://testserver/the-mindset-edit/">',
        )
        self.assertContains(response, '<h1>The Mindset Edit</h1>')
        self.assertIn(
            "Education. Technology. And everything we're not asking enough questions about.",
            body,
        )
        self.assertIn(
            'Stories, ideas and perspectives on learning, innovation and human '
            'potential, from Africa to the world.',
            body,
        )
        self.assertIn('Our first post is on the way.', body)

    def test_category_filter_shows_one_category_and_unknown_slug_shows_all(self):
        education = self.make_post(
            title='Education story', category='education', published=True,
        )
        parenting = self.make_post(
            title='Parenting story', category='parenting', published=True,
        )
        self.make_post(
            title='Draft education story', category='education', published=False,
        )

        response = self.client.get('/the-mindset-edit/?category=education')
        self.assertContains(response, education.title)
        self.assertNotContains(response, parenting.title)
        self.assertNotContains(response, 'Draft education story')
        self.assertContains(
            response,
            'href="/the-mindset-edit/?category=education" aria-current="page"',
        )

        unknown = self.client.get('/the-mindset-edit/?category=unknown-slug')
        self.assertContains(unknown, education.title)
        self.assertContains(unknown, parenting.title)
        self.assertContains(
            unknown,
            'href="/the-mindset-edit/" aria-current="page"',
        )

    def test_category_filters_keep_their_pill_classes_and_styles(self):
        response = self.client.get('/the-mindset-edit/')
        stylesheet = (
            Path(__file__).resolve().parents[1] / 'static' / 'css' / 'style.css'
        ).read_text(encoding='utf-8')

        self.assertContains(response, '<nav class="blog-filter-pills blog-filters"')
        self.assertContains(
            response,
            '<a class="blog-filter-pill" href="/the-mindset-edit/" aria-current="page">All</a>',
        )
        self.assertIn('.blog-filter-pill {', stylesheet)
        self.assertIn('border-radius: 999px;', stylesheet)
        self.assertIn('.blog-filter-pill[aria-current="page"] {', stylesheet)
        self.assertIn('background: var(--navy);', stylesheet)

    def test_post_page_shows_linked_category_and_new_back_link(self):
        post = self.make_post(
            title='Coded story',
            category='ai-technology',
            published=True,
        )
        response = self.client.get('/the-mindset-edit/{}/'.format(post.slug))

        self.assertContains(
            response,
            '<a class="badge" href="/the-mindset-edit/?category=ai-technology">'
            'AI &amp; Technology</a>',
        )
        self.assertContains(response, 'Back to The Mindset Edit')

    def test_post_metadata_and_body_cleaning(self):
        post = self.make_post(
            title='Metadata story', excerpt='Description from the excerpt.',
            content='<p>Safe body</p><script>alert("no")</script>', published=True,
        )
        response = self.client.get('/the-mindset-edit/{}/'.format(post.slug))
        self.assertContains(response, '<meta name="description" content="Description from the excerpt.">')
        self.assertContains(response, '<link rel="canonical" href="http://testserver/the-mindset-edit/{}/">'.format(post.slug))
        self.assertContains(response, '<meta property="og:url" content="http://testserver/the-mindset-edit/{}/">'.format(post.slug))
        self.assertContains(response, '<meta property="og:type" content="article">')
        self.assertContains(response, '<meta name="twitter:description" content="Description from the excerpt.">')
        self.assertContains(response, '<p>Safe body</p>')
        self.assertNotContains(response, '<script>alert')
        self.assertNotContains(response, 'alert(&quot;no&quot;)')


class BlogDatabaseUnavailableTests(SimpleTestCase):
    @mock.patch('core.context_processors.Post.objects.filter', side_effect=OperationalError('offline'))
    def test_footer_hides_blog_link_on_database_errors(self, _filter):
        self.assertNotContains(self.client.get('/'), '>The Mindset Edit</a>')

    @mock.patch('core.sitemaps.Post.objects.filter', side_effect=ImproperlyConfigured('no database'))
    def test_sitemap_skips_blog_pages_without_a_database(self, _filter):
        self.assertNotIn('blog', StaticViewSitemap().items())
        self.assertEqual(PostSitemap().items(), [])
