from pathlib import Path

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.template import Context, Template
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from .models import Post
from .templatetags.post_content import clean_post_content


ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / 'templates'


class PostContentCleanerTests(SimpleTestCase):
    def test_keeps_allowed_formatting(self):
        cleaned = clean_post_content(
            '<p>Intro <strong>bold</strong> and <em>italic</em></p>'
            '<h2>Heading</h2><h3>Subheading</h3>'
            '<ul><li>Bullet</li></ul><ol><li>Number</li></ol>'
            '<blockquote>Quote</blockquote>'
        )

        for fragment in (
            '<p>Intro <strong>bold</strong> and <em>italic</em></p>',
            '<h2>Heading</h2>',
            '<h3>Subheading</h3>',
            '<ul><li>Bullet</li></ul>',
            '<ol><li>Number</li></ol>',
            '<blockquote>Quote</blockquote>',
        ):
            with self.subTest(fragment=fragment):
                self.assertIn(fragment, cleaned)

    def test_removes_scripts_event_handlers_styles_images_iframes_and_bad_classes(self):
        cleaned = clean_post_content(
            '<script>alert(1)</script>'
            '<p onclick="bad()" style="color:red">Safe</p>'
            '<img src="x" onerror="bad()">'
            '<iframe src="x">frame</iframe>'
            '<span class="evil other post-navy">Navy</span>'
        )

        self.assertNotIn('<script', cleaned)
        self.assertNotIn('alert(1)', cleaned)
        self.assertNotIn('onclick', cleaned)
        self.assertNotIn('style=', cleaned)
        self.assertNotIn('<img', cleaned)
        self.assertNotIn('<iframe', cleaned)
        self.assertNotIn('evil', cleaned)
        self.assertIn('<span class="post-navy">Navy</span>', cleaned)

    def test_cleans_links_to_http_https_and_mailto_only(self):
        cleaned = clean_post_content(
            '<a href="https://example.com/x" target="_self" rel="bad" class="x">https</a>'
            '<a href="http://example.com">http</a>'
            '<a href="mailto:hello@example.com">mail</a>'
            '<a href="javascript:alert(1)">bad</a>'
            '<a href="data:text/html,hello">data</a>'
        )

        self.assertIn(
            '<a href="https://example.com/x" target="_blank" '
            'rel="noopener noreferrer">https</a>',
            cleaned,
        )
        self.assertIn(
            '<a href="http://example.com" target="_blank" '
            'rel="noopener noreferrer">http</a>',
            cleaned,
        )
        self.assertIn(
            '<a href="mailto:hello@example.com" target="_blank" '
            'rel="noopener noreferrer">mail</a>',
            cleaned,
        )
        self.assertNotIn('javascript:', cleaned)
        self.assertNotIn('data:text/html', cleaned)
        self.assertNotIn('target="_self"', cleaned)
        self.assertNotIn('rel="bad"', cleaned)
        self.assertNotIn('class="x"', cleaned)

    def test_keeps_only_the_three_brand_classes(self):
        cleaned = clean_post_content(
            '<p><span class="post-navy">Navy</span>'
            '<span class="post-green">Green</span>'
            '<span class="post-highlight">Highlight</span>'
            '<span class="post-navy unknown">Mixed</span></p>'
        )

        self.assertIn('<span class="post-navy">Navy</span>', cleaned)
        self.assertIn('<span class="post-green">Green</span>', cleaned)
        self.assertIn('<span class="post-highlight">Highlight</span>', cleaned)
        self.assertIn('<span class="post-navy">Mixed</span>', cleaned)
        self.assertNotIn('unknown', cleaned)

    def test_plain_text_becomes_paragraphs_with_escaped_angle_brackets(self):
        cleaned = clean_post_content('First line\nSecond line\n\n2 < 3')

        self.assertEqual(
            cleaned,
            '<p>First line<br>Second line</p><p>2 &lt; 3</p>',
        )

    def test_empty_editor_markup_is_treated_as_empty(self):
        self.assertEqual(clean_post_content('<p><br></p>'), '')

    def test_filter_cleans_before_marking_content_safe(self):
        rendered = Template(
            '{% load post_content %}{{ value|post_content }}'
        ).render(Context({
            'value': '<p onclick="bad()">Safe</p><script>alert(1)</script>',
        }))

        self.assertEqual(rendered, '<p>Safe</p>')

    def test_blog_templates_do_not_use_the_safe_filter_directly(self):
        for name in ('blog.html', 'blog_detail.html', 'team/blog_post_form.html'):
            with self.subTest(template=name):
                source = (TEMPLATES / name).read_text(encoding='utf-8')
                self.assertNotIn('|safe', source)

        detail = (TEMPLATES / 'blog_detail.html').read_text(encoding='utf-8')
        self.assertIn('{{ post.content|post_content }}', detail)


class PostContentPageTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(
            username='owner',
            password='editor-test-password',
        )
        group, _created = Group.objects.get_or_create(name='Owner')
        self.owner.groups.add(group)
        self.post = Post.objects.create(
            title='Visible post',
            excerpt='A short summary.',
            content='<p>Visible body</p><script>alert(1)</script>',
            published=True,
        )

    def login_owner(self):
        self.client.force_login(self.owner)

    def test_editor_loads_quill_assets_and_public_pages_do_not(self):
        self.login_owner()
        editor = self.client.get(reverse('team_blog_create'))

        self.assertContains(editor, 'vendor/quill/quill.js')
        self.assertContains(editor, 'vendor/quill/quill.snow.css')
        self.assertContains(editor, 'js/post-editor.js')

        listing = self.client.get('/the-mindset-edit/')
        detail = self.client.get(reverse('blog_detail', kwargs={'slug': self.post.slug}))
        for response in (listing, detail):
            with self.subTest(path=response.request['PATH_INFO']):
                self.assertNotContains(response, 'vendor/quill/quill.js')
                self.assertNotContains(response, 'vendor/quill/quill.snow.css')
                self.assertNotContains(response, 'js/post-editor.js')

    def test_saving_a_post_stores_cleaned_content(self):
        self.login_owner()
        response = self.client.post(reverse('team_blog_create'), {
            'title': 'Cleaned post',
            'excerpt': 'A short summary.',
            'category': 'education',
            'author': '',
            'content': (
                '<p>Safe body</p><script>alert(1)</script>'
                '<img src="x" onerror="bad()">'
            ),
            'action': 'save_draft',
        })

        self.assertEqual(response.status_code, 302)
        post = Post.objects.get(title='Cleaned post')
        self.assertEqual(post.content, '<p>Safe body</p>')

    def test_a_stored_script_is_not_shown_publicly(self):
        response = self.client.get(
            reverse('blog_detail', kwargs={'slug': self.post.slug}),
        )

        self.assertContains(response, 'Visible body')
        self.assertNotContains(response, '<script>alert(1)')
        self.assertNotContains(response, 'alert(1)')

    def test_legacy_plain_text_keeps_line_breaks_and_escaped_angle_brackets(self):
        post = Post.objects.create(
            title='Legacy post',
            excerpt='An old post.',
            content='First line\nSecond line\n\n2 < 3',
            published=True,
        )
        response = self.client.get(
            reverse('blog_detail', kwargs={'slug': post.slug}),
        )

        self.assertContains(response, '<p>First line<br>Second line</p>')
        self.assertContains(response, '2 &lt; 3')

    def test_legacy_plain_text_opens_in_the_editor_as_paragraphs(self):
        post = Post.objects.create(
            title='Legacy editor post',
            excerpt='An old post.',
            content='First line\nSecond line',
        )
        self.login_owner()
        response = self.client.get(
            reverse('team_blog_edit', kwargs={'pk': post.pk}),
        )

        self.assertContains(
            response,
            '&lt;p&gt;First line&lt;br&gt;Second line&lt;/p&gt;',
        )

    def test_content_over_the_limit_is_refused_with_a_clear_message(self):
        self.login_owner()
        response = self.client.post(reverse('team_blog_create'), {
            'title': 'Long post',
            'excerpt': 'A short summary.',
            'category': 'education',
            'author': '',
            'content': '<p>{}</p>'.format('a' * 60000),
            'action': 'save_draft',
        })

        self.assertContains(
            response,
            'Keep the post content to 60000 characters of HTML or fewer.',
        )
        self.assertFalse(Post.objects.filter(title='Long post').exists())
