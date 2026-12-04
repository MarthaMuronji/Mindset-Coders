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

        listing = self.client.get('/blog/')
        self.assertContains(listing, 'Published story')
        self.assertNotContains(listing, 'Draft story')
        self.assertEqual(self.client.get('/blog/{}/'.format(draft.slug)).status_code, 404)
        self.assertContains(self.client.get('/blog/{}/'.format(published.slug)), 'Published story')

        self.assertNotIn(draft, PostSitemap().items())
        self.assertIn(published, PostSitemap().items())
        self.assertEqual(PostSitemap().lastmod(published), published.updated_at)
        xml = self.client.get('/sitemap.xml').content.decode()
        self.assertIn('/blog/', xml)
        self.assertIn('/blog/{}/'.format(published.slug), xml)
        self.assertNotIn('/blog/{}/'.format(draft.slug), xml)

    def test_blog_index_only_enters_sitemap_when_a_post_is_published(self):
        self.make_post(published=False)
        self.assertNotIn('blog', StaticViewSitemap().items())
        self.make_post(title='Published', published=True)
        self.assertIn('blog', StaticViewSitemap().items())

    def test_footer_link_is_hidden_without_posts_and_shown_with_published_post(self):
        self.make_post(published=False)
        self.assertNotContains(self.client.get('/'), '>Blog</a>')
        self.make_post(title='Published', published=True)
        self.assertContains(self.client.get('/'), '<a href="/blog/">Blog</a>')

    def test_post_metadata_and_body_escaping(self):
        post = self.make_post(
            title='Metadata story', excerpt='Description from the excerpt.',
            content='<script>alert("no")</script>', published=True,
        )
        response = self.client.get('/blog/{}/'.format(post.slug))
        self.assertContains(response, '<meta name="description" content="Description from the excerpt.">')
        self.assertContains(response, '<link rel="canonical" href="http://testserver/blog/{}/">'.format(post.slug))
        self.assertContains(response, '<meta property="og:type" content="article">')
        self.assertContains(response, '<meta name="twitter:description" content="Description from the excerpt.">')
        self.assertContains(response, '&lt;script&gt;alert(&quot;no&quot;)&lt;/script&gt;')
        self.assertNotContains(response, '<script>alert')


class BlogDatabaseUnavailableTests(SimpleTestCase):
    @mock.patch('core.context_processors.Post.objects.filter', side_effect=OperationalError('offline'))
    def test_footer_hides_blog_link_on_database_errors(self, _filter):
        self.assertNotContains(self.client.get('/'), '>Blog</a>')

    @mock.patch('core.sitemaps.Post.objects.filter', side_effect=ImproperlyConfigured('no database'))
    def test_sitemap_skips_blog_pages_without_a_database(self, _filter):
        self.assertNotIn('blog', StaticViewSitemap().items())
        self.assertEqual(PostSitemap().items(), [])
