import io

from PIL import Image
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.urls import reverse

from .models import Post, PostImage
from .templatetags.post_content import clean_post_content


def image_file(fmt='JPEG', size=(80, 50), **kwargs):
    image = Image.new('RGBA' if fmt == 'PNG' and kwargs.get('transparent') else 'RGB', size, (20, 80, 120, 100) if kwargs.get('transparent') else (20, 80, 120))
    buffer = io.BytesIO()
    image.save(buffer, format=fmt)
    return SimpleUploadedFile('upload.' + fmt.lower(), buffer.getvalue(), content_type='text/plain')


class BlogImageTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(username='image-owner', password='test-password')
        group, _ = Group.objects.get_or_create(name='Owner')
        self.owner.groups.add(group)
        self.upload_url = reverse('team_blog_image_upload')

    def upload(self, file=None, client=None):
        return (client or self.client).post(self.upload_url, {'image': file or image_file()})

    def test_anonymous_and_non_owner_cannot_upload(self):
        self.assertRedirects(self.upload(), '{}?next={}'.format(reverse('team_login'), self.upload_url))
        self.assertRedirects(
            self.client.get(self.upload_url),
            '{}?next={}'.format(reverse('team_login'), self.upload_url),
        )
        user = get_user_model().objects.create_user(username='writer', password='test-password')
        client = Client()
        client.force_login(user)
        response = self.upload(client=client)
        self.assertEqual(response.status_code, 403)
        self.assertContains(response, 'You do not have access', status_code=403)
        self.assertEqual(client.get(self.upload_url).status_code, 403)

    def test_owner_upload_endpoint_accepts_post_only(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(self.upload_url).status_code, 405)

    def test_upload_requires_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        response = self.upload(client=client)
        self.assertEqual(response.status_code, 403)

    def test_supported_formats_upload_and_return_urls(self):
        self.client.force_login(self.owner)
        for fmt in ('JPEG', 'PNG', 'WEBP'):
            with self.subTest(fmt=fmt):
                response = self.upload(image_file(fmt))
                self.assertEqual(response.status_code, 200)
                self.assertRegex(response.json()['url'], r'^/the-mindset-edit/images/\d+/$')

    def test_invalid_content_and_oversized_upload_are_rejected(self):
        self.client.force_login(self.owner)
        text = SimpleUploadedFile('fake.jpg', b'This is not an image', content_type='image/jpeg')
        self.assertEqual(self.upload(text).status_code, 400)
        large = SimpleUploadedFile('large.jpg', b'x' * (4 * 1024 * 1024 + 1), content_type='image/jpeg')
        self.assertEqual(self.upload(large).status_code, 400)

    def test_output_is_resized_and_metadata_is_removed(self):
        self.client.force_login(self.owner)
        response = self.upload(image_file(size=(1600, 900)))
        stored = PostImage.objects.get()
        self.assertLessEqual(stored.width, 1200)
        with Image.open(io.BytesIO(bytes(stored.data))) as processed:
            self.assertLessEqual(processed.width, 1200)
            self.assertFalse(processed.getexif())

    def test_image_view_serves_bytes_and_missing_id_is_404(self):
        self.client.force_login(self.owner)
        uploaded = self.upload(image_file('PNG'))
        image_url = uploaded.json()['url']
        response = self.client.get(image_url)
        stored = PostImage.objects.get()
        self.assertEqual(response.content, bytes(stored.data))
        self.assertEqual(response['Content-Type'], stored.content_type)
        self.assertIn('max-age=31536000', response['Cache-Control'])
        self.assertEqual(self.client.get('/the-mindset-edit/images/999999/').status_code, 404)

    def test_cleaner_only_keeps_internal_image_source_and_safe_attributes(self):
        cleaned = clean_post_content(
            '<img src="/the-mindset-edit/images/12/" alt="A view" onerror="bad()">'
            '<img src="https://example.com/photo.jpg" alt="outside">'
            '<img src="javascript:alert(1)" alt="bad">'
        )
        self.assertIn('<img src="/the-mindset-edit/images/12/" alt="A view">', cleaned)
        self.assertNotIn('example.com', cleaned)
        self.assertNotIn('onerror', cleaned)
        self.assertNotIn('javascript:', cleaned)

    def test_cleaner_removes_external_src_hidden_in_data_attribute(self):
        cleaned = clean_post_content(
            "<img data-x='src=\"/the-mindset-edit/images/1/\"' "
            'src="https://example.com/pixel.png">'
        )
        self.assertNotIn('<img', cleaned)

    def test_cleaner_removes_external_src_when_alt_contains_internal_path(self):
        cleaned = clean_post_content(
            '<img alt="src=\"/the-mindset-edit/images/1/\"" '
            'src="https://example.com/pixel.png">'
        )
        self.assertNotIn('<img', cleaned)

    def test_cleaner_never_keeps_an_external_duplicate_src(self):
        cleaned = clean_post_content(
            '<img src="/the-mindset-edit/images/1/" '
            'src="https://example.com/pixel.png" alt="A view">'
        )
        self.assertNotIn('example.com', cleaned)
        if '<img' in cleaned:
            self.assertIn('src="/the-mindset-edit/images/1/"', cleaned)

    def test_post_image_renders_in_blog_detail(self):
        self.client.force_login(self.owner)
        uploaded = self.upload()
        post = Post.objects.create(
            title='Post with image', excerpt='Image excerpt',
            content='<p>Intro</p><img src="{}" alt="A small image">'.format(uploaded.json()['url']),
            published=True,
        )
        response = self.client.get(reverse('blog_detail', kwargs={'slug': post.slug}))
        self.assertContains(response, '<img src="{}" alt="A small image">'.format(uploaded.json()['url']))

