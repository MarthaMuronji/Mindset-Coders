from django import forms
from django.core.validators import URLValidator

from .models import JobApplication, Post, Story
from .phone_numbers import PHONE_ERROR, normalize_phone_number
from .templatetags.post_content import clean_post_content


class ContactForm(forms.Form):
    name = forms.CharField(max_length=100)
    email = forms.EmailField()
    phone = forms.CharField(
        max_length=30,
        label='Phone number',
        help_text=(
            'So our team can call you back. For example 0772 123 456 or '
            '+256 772 123 456.'
        ),
        error_messages={
            'required': PHONE_ERROR,
            'max_length': PHONE_ERROR,
        },
    )
    role = forms.ChoiceField(choices=[
        ('school', 'School'),
        ('educator', 'Educator'),
        ('parent', 'Parent/Guardian'),
        ('partner', 'Partner/Organization'),
        ('other', 'Other'),
    ])
    message = forms.CharField(widget=forms.Textarea)
    website = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={
            'tabindex': '-1',
            'autocomplete': 'off',
            'aria-hidden': 'true',
        }),
    )

    def clean_email(self):
        email = self.cleaned_data['email']
        domain = email.rsplit('@', 1)[-1].lower().rstrip('.')
        if domain == 'mindset-group.org' or domain.endswith('.mindset-group.org'):
            raise forms.ValidationError('Please check your email address.')
        return email

    def clean_phone(self):
        try:
            return normalize_phone_number(self.cleaned_data['phone'])
        except ValueError as error:
            raise forms.ValidationError(PHONE_ERROR) from error


class BlogPostForm(forms.ModelForm):
    title = forms.CharField(max_length=200, required=False)
    excerpt = forms.CharField(max_length=300, required=False)
    author = forms.CharField(max_length=100, required=False)
    content = forms.CharField(
        max_length=60000,
        required=False,
        widget=forms.HiddenInput(),
        error_messages={
            'max_length': 'Keep the post content to 60000 characters of HTML or fewer.',
        },
    )

    class Meta:
        model = Post
        fields = ('title', 'excerpt', 'category', 'author', 'content')

    def clean_author(self):
        return self.cleaned_data.get('author') or 'Mindset Coders Team'

    def clean_content(self):
        return clean_post_content(self.cleaned_data.get('content', ''))


class BlogPostFilterForm(forms.Form):
    status = forms.ChoiceField(
        required=False,
        choices=(
            ('all', 'All'),
            ('draft', 'Drafts'),
            ('published', 'Published'),
        ),
    )


class JobApplicationForm(forms.ModelForm):
    role = forms.ChoiceField(choices=(), label='Role')
    cv_link = forms.URLField(
        max_length=500,
        label='Link to your CV',
        help_text='Use a link that anyone with the link can open, such as a shared Google Drive or Dropbox file.',
        validators=[URLValidator(schemes=['http', 'https'])],
        error_messages={
            'invalid': 'Enter a valid link using http:// or https://.',
        },
    )
    consent = forms.BooleanField(
        required=True,
        label='I agree that Mindset Coders may use these details to consider my application.',
    )
    website = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={
            'tabindex': '-1',
            'autocomplete': 'off',
            'aria-hidden': 'true',
        }),
    )

    class Meta:
        model = JobApplication
        fields = (
            'role', 'full_name', 'email', 'phone', 'cv_link', 'note',
            'consent',
        )
        labels = {
            'full_name': 'Full name',
            'email': 'Email',
            'phone': 'Phone',
            'cv_link': 'Link to your CV',
            'note': 'Short note (optional)',
        }
        widgets = {
            'note': forms.Textarea(attrs={'rows': 4}),
        }

    def __init__(self, *args, role_choices=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['role'].choices = [('', 'Choose a role')] + list(role_choices)

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get('website'):
            raise forms.ValidationError(
                'Please check your details and send it again.'
            )
        return cleaned_data


class JobApplicationFilterForm(forms.Form):
    role = forms.ChoiceField(required=False)
    informed = forms.ChoiceField(required=False, choices=(('', 'All applications'), ('declined_uninformed', 'Declined, not yet informed')))
    status = forms.ChoiceField(required=False, choices=(
        ('', 'All statuses'),
    ) + tuple(JobApplication.STATUS_CHOICES))

    def __init__(self, *args, roles=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['role'].choices = [('', 'All roles')] + [
            (role, role) for role in roles
        ]


class JobApplicationStatusForm(forms.Form):
    status = forms.ChoiceField(choices=JobApplication.STATUS_CHOICES)


class StoryForm(forms.ModelForm):
    """The Share your story form.

    The honeypot field is declared but never listed in Meta.fields, so what
    a bot types into it can never reach the model, and there is no file
    field anywhere, so no photo can be uploaded.
    """

    # The model-derived checkbox would come out as required=False (Django
    # allows unchecked checkboxes), so consent is declared here to be a
    # real required checkbox
    consent = forms.BooleanField(
        required=True,
        label='I agree that Mindset Coders may publish my story on this website after reviewing it. If it includes a child under 18, I am their parent or guardian, or I have their permission.',
    )

    # Spam trap, rendered hidden by the .honeypot-field wrapper in the template
    website = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={
            'tabindex': '-1',
            'autocomplete': 'off',
        }),
    )

    class Meta:
        model = Story
        # consent is declared above; approved and created_at stay out
        fields = ('name', 'email', 'role', 'category', 'story', 'display_as', 'consent')
        labels = {
            'name': 'Your name',
            'email': 'Your email (we never show this)',
            'role': 'I am a',
            'category': 'What is your story about?',
            'story': 'Your story',
            'display_as': 'How should we show your name if we publish your story?',
        }
        help_texts = {
            'story': 'A few sentences is enough. Please do not include phone numbers or home addresses.',
        }
        widgets = {
            'story': forms.Textarea(attrs={'rows': 8}),
        }


class ReviewStoryForm(forms.ModelForm):
    """The parts of a story the team may edit, validated like the share form.

    name, email and consent are never editable here: they belong to the
    person who sent the story in.
    """

    class Meta:
        model = Story
        fields = ('story', 'category', 'display_as')
        labels = {
            'story': 'Your story',
            'category': 'What is your story about?',
            'display_as': 'How should we show your name if we publish your story?',
        }
        widgets = {
            'story': forms.Textarea(attrs={'rows': 8}),
        }
