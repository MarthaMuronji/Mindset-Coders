from django.conf import settings
from django.db import models
from django.db.models.signals import post_migrate
from django.dispatch import receiver
from django.utils import timezone
from django.utils.text import slugify


class Post(models.Model):
    CATEGORY_CHOICES = [
        ('education', 'Education'),
        ('ai-technology', 'AI & Technology'),
        ('parenting', 'Parenting'),
        ('curriculum', 'Curriculum'),
        ('african-innovation', 'African Innovation'),
        ('culture-society', 'Culture & Society'),
    ]

    title = models.CharField(max_length=200)
    slug = models.SlugField(max_length=220, unique=True, blank=True)
    excerpt = models.CharField(max_length=300, help_text="Short summary shown on the blog list page")
    category = models.CharField(max_length=30, choices=CATEGORY_CHOICES, blank=True, default='')
    content = models.TextField()
    cover_image = models.ImageField(upload_to='blog/', blank=True, null=True)
    author = models.CharField(max_length=100, default="Mindset Coders Team")
    published = models.BooleanField(default=False)
    published_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        existing_slug = None
        if self.pk:
            existing_slug = type(self).objects.filter(pk=self.pk).values_list('slug', flat=True).first()
        if existing_slug:
            self.slug = existing_slug
        else:
            base_slug = self.slug or slugify(self.title) or 'post'
            self.slug = base_slug
            suffix = 2
            while type(self).objects.filter(slug=self.slug).exclude(pk=self.pk).exists():
                self.slug = '{}-{}'.format(base_slug, suffix)
                suffix += 1
        super().save(*args, **kwargs)


class PostImage(models.Model):
    data = models.BinaryField()
    content_type = models.CharField(max_length=20)
    width = models.PositiveIntegerField()
    height = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)


class Story(models.Model):
    """A story sent through the Share your story form, reviewed in the admin.

    name and email are private: they are only used to reply to the writer
    and are never shown on the website. Only approved stories are shown, and
    the public sees the name exactly the way display_as allows.
    """

    ROLE_CHOICES = [
        ('learner', 'Learner'),
        ('parent', 'Parent or guardian'),
        ('teacher', 'Teacher'),
        ('school', 'School'),
        ('partner', 'Partner'),
        ('other', 'Other'),
    ]

    # The four story categories shown on the Impact and Stories page
    CATEGORY_CHOICES = [
        ('learner', 'Learner stories'),
        ('school', 'School stories'),
        ('teacher', 'Teacher stories'),
        ('competition', 'Competition stories'),
    ]

    DISPLAY_CHOICES = [
        ('anonymous', 'Anonymous'),
        ('first_name', 'First name only'),
        ('full_name', 'Full name'),
    ]

    name = models.CharField(max_length=100)
    email = models.EmailField()
    role = models.CharField(max_length=20, choices=ROLE_CHOICES)
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES)
    story = models.TextField(max_length=2000)
    display_as = models.CharField(max_length=20, choices=DISPLAY_CHOICES, default='anonymous')
    consent = models.BooleanField()
    approved = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    # Review state: a story is waiting while both approved and rejected are False
    rejected = models.BooleanField(default=False)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='reviewed_stories',
    )

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.name

    @property
    def display_name(self):
        """The name shown on the website, exactly as the writer chose it."""
        if self.display_as == 'first_name':
            parts = self.name.split()
            return parts[0] if parts else 'Anonymous'
        if self.display_as == 'full_name':
            return self.name
        return 'Anonymous'


class Registration(models.Model):
    """A parent's registration for a Mindset Coders programme.

    It arrives through the Join form, is read in the admin, and is never
    shown on the website.
    """

    # The four ways a family can describe the programme they are interested in
    PROGRAMME_CHOICES = [
        ('holiday', 'Holiday STEAM Experience'),
        ('weekend', 'Weekend classes'),
        ('school', 'Through a participating school'),
        ('unsure', 'Not sure yet'),
    ]

    # The four stages of the Holiday STEAM Experience. A stage only ever
    # belongs to that programme, so the field stays blank for the others.
    STAGE_CHOICES = [
        ('discover', 'Discover (2 weeks)'),
        ('build', 'Build (3 weeks)'),
        ('innovate', 'Innovate (4 weeks)'),
        ('full', 'Full journey (paid upfront)'),
    ]

    PAYMENT_METHOD_CHOICES = [
        ('online', 'Online'),
        ('cash', 'Cash'),
    ]

    PAYMENT_METHOD_DISPLAY_CHOICES = [
        ('online', 'Mobile Money (*244*9#)'),
        ('cash', 'Cash at the venue'),
    ]

    PAYMENT_STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('part_paid', 'Part paid'),
        ('paid', 'Paid'),
        ('cancelled', 'Cancelled'),
    ]

    parent_name = models.CharField(max_length=100)
    parent_email = models.EmailField()
    parent_phone = models.CharField(max_length=30)
    learner_name = models.CharField(max_length=100)
    learner_age = models.PositiveSmallIntegerField()
    school_name = models.CharField(max_length=200, blank=True)
    programme = models.CharField(max_length=20, choices=PROGRAMME_CHOICES)
    stage = models.CharField(max_length=20, choices=STAGE_CHOICES, blank=True)
    payment_method = models.CharField(
        max_length=10,
        choices=PAYMENT_METHOD_CHOICES,
        blank=True,
    )
    payment_status = models.CharField(
        max_length=20,
        choices=PAYMENT_STATUS_CHOICES,
        default='pending',
    )
    amount_due = models.PositiveIntegerField(null=True, blank=True)
    amount_paid = models.PositiveIntegerField(default=0)
    receipt_number = models.CharField(max_length=100, blank=True)
    payment_note = models.TextField(blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    payment_recorded_by = models.CharField(max_length=150, blank=True)
    consent = models.BooleanField()
    created_at = models.DateTimeField(auto_now_add=True)
    handled = models.BooleanField(default=False)
    submission_token = models.CharField(
        max_length=64,
        null=True,
        blank=True,
        unique=True,
        db_index=True,
    )

    def get_payment_method_display(self):
        return dict(self.PAYMENT_METHOD_DISPLAY_CHOICES).get(
            self.payment_method,
            self.payment_method,
        )

    class Meta:
        ordering = ['-created_at']
        permissions = [
            ('view_full_registration', 'Can view full registration details'),
            ('view_finance_fields', 'Can view registration finance fields'),
            ('view_roster', 'Can view the learner roster'),
            ('reveal_contact', 'Can reveal parent contact details'),
            ('record_payment', 'Can record registration payments'),
            ('anonymise_registration', 'Can anonymise registrations'),
        ]

    def __str__(self):
        return f'{self.learner_name} ({self.parent_name})'


class ContactMessage(models.Model):
    """A message sent through the contact form, shown in the Django admin."""
    name = models.CharField(max_length=100)
    email = models.EmailField()
    # Optional on the model, so older rows and older code keep working,
    # while the contact form itself always asks for it
    phone = models.CharField(max_length=30, null=True, blank=True)
    role = models.CharField(max_length=20)
    message = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    handled = models.BooleanField(default=False)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.name} ({self.email})'


class JobApplication(models.Model):
    STATUS_CHOICES = [
        ('new', 'New'),
        ('shortlisted', 'Shortlisted'),
        ('declined', 'Declined'),
    ]

    role = models.CharField(max_length=200)
    full_name = models.CharField(max_length=150)
    email = models.EmailField()
    phone = models.CharField(max_length=30)
    cv_link = models.URLField(max_length=500)
    note = models.TextField(max_length=1000, blank=True)
    consent = models.BooleanField(default=False)
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='new',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    informed_at = models.DateTimeField(null=True, blank=True)
    handled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='handled_job_applications',
    )

    class Meta:
        ordering = ['-created_at', '-pk']
        constraints = [
            models.CheckConstraint(
                condition=models.Q(consent=True),
                name='jobapp_consent_true',
            ),
        ]

    def __str__(self):
        return '{} ({})'.format(self.full_name, self.role)


class AuditEvent(models.Model):
    ACTION_CHOICES = [
        ('sign_in', 'Signed in'),
        ('failed_sign_in', 'Failed sign in'),
        ('login_locked', 'Login temporarily locked'),
        ('registration_opened', 'Opened registration'),
        ('contact_revealed', 'Revealed parent contact'),
        ('payment_recorded', 'Recorded payment'),
        ('status_changed', 'Changed registration status'),
        ('anonymised', 'Anonymised registration'),
        ('invite_sent', 'Created invitation link'),
        ('role_changed', 'Changed team role'),
        ('person_switched_off', 'Switched off team member'),
        ('person_switched_on', 'Switched on team member'),
        ('message_followed_up', 'Marked message followed up'),
        ('job_application_status_changed', 'Changed application status'),
        ('career_role_filled', 'Marked role filled'),
        ('career_role_reopened', 'Reopened role'),
        ('application_informed', 'Marked applicant informed'),
        ('application_deleted', 'Deleted application'),
        ('password_reset_requested', 'Requested team password reset'),
        ('password_reset_completed', 'Changed password through reset'),
        ('post_created', 'Created blog post'),
        ('post_updated', 'Updated blog post'),
        ('post_published', 'Published blog post'),
        ('post_unpublished', 'Unpublished blog post'),
        ('post_deleted', 'Deleted blog post'),
        ('order_opened', 'Opened shop order'),
        ('order_status_changed', 'Changed shop order status'),
        ('order_delivery_fee_set', 'Set shop order delivery fee'),
        ('order_paid', 'Marked shop order paid'),
    ]

    created_at = models.DateTimeField(auto_now_add=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='team_audit_events',
    )
    username = models.CharField(max_length=150, blank=True)
    action = models.CharField(max_length=32, choices=ACTION_CHOICES)
    object_type = models.CharField(max_length=100, blank=True)
    object_id = models.CharField(max_length=100, blank=True)
    detail = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ['-created_at', '-pk']
        permissions = [
            ('manage_team', 'Can manage team members'),
            ('view_audit_log', 'Can view the team audit log'),
        ]
        indexes = [models.Index(fields=['-created_at', '-id'])]

    def __str__(self):
        return '{}: {}'.format(self.get_action_display(), self.username or 'Unknown person')


class CareerRoleState(models.Model):
    slug = models.SlugField(max_length=100, unique=True)
    is_open = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name='updated_career_roles',
    )


class LoginThrottle(models.Model):
    key = models.CharField(max_length=64, unique=True)
    failures = models.PositiveIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)


class Order(models.Model):
    """One shop order from the order form, read in the team area.

    It is never shown on the website. Prices and the total are stored at
    order time, so the record still reads correctly if a price changes later.
    """

    FULFILMENT_CHOICES = [
        ('collect', 'Collect'),
        ('deliver', 'Deliver'),
    ]

    DELIVERY_ZONE_CHOICES = [
        ('kampala', 'Within Kampala'),
        ('outside', 'Outside Kampala'),
    ]

    PAYMENT_METHOD_CHOICES = [
        ('kcb_merchant_pay', 'KCB Merchant Pay'),
        ('kacyberpay', 'Kacyber'),
        ('cash_on_delivery', 'Cash on delivery'),
    ]

    STATUS_CHOICES = [
        ('new', 'New'),
        ('confirmed', 'Confirmed'),
        ('packed', 'Packed'),
        ('completed', 'Completed'),
        ('cancelled', 'Cancelled'),
    ]

    PAYMENT_STATUS_CHOICES = [
        ('unpaid', 'Unpaid'),
        ('paid', 'Paid'),
    ]

    name = models.CharField(max_length=100)
    phone = models.CharField(max_length=30)
    phone_normalised = models.CharField(max_length=30)
    email = models.EmailField()
    fulfilment = models.CharField(max_length=20, choices=FULFILMENT_CHOICES)
    delivery_zone = models.CharField(
        max_length=20, choices=DELIVERY_ZONE_CHOICES, blank=True
    )
    delivery_area = models.CharField(max_length=200, blank=True)
    delivery_address = models.CharField(max_length=300, blank=True)
    delivery_phone = models.CharField(max_length=30, blank=True)
    note = models.TextField(blank=True)
    consent = models.BooleanField()
    payment_method = models.CharField(
        max_length=20, choices=PAYMENT_METHOD_CHOICES
    )
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default='new'
    )
    payment_status = models.CharField(
        max_length=20, choices=PAYMENT_STATUS_CHOICES, default='unpaid'
    )
    paid_at = models.DateTimeField(null=True, blank=True)
    paid_by = models.CharField(max_length=150, blank=True)
    payment_note = models.TextField(blank=True)
    delivery_fee = models.PositiveIntegerField(null=True, blank=True)
    total = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)
    submission_token = models.CharField(
        max_length=64,
        null=True,
        blank=True,
        unique=True,
        db_index=True,
    )
    anonymised = models.BooleanField(default=False)

    class Meta:
        ordering = ['-created_at', '-pk']
        permissions = [
            ('view_full_order', 'Can view full shop order details'),
            ('change_order_status', 'Can change shop order status'),
            ('record_order_payment', 'Can mark shop orders paid'),
            ('change_order_delivery_fee', 'Can set a shop order delivery fee'),
        ]

    def __str__(self):
        return self.name

    @property
    def reference(self):
        return 'MC-ORDER-{}'.format(self.pk) if self.pk else ''

    def items_summary(self):
        return ', '.join(
            '{} x {}'.format(item.product_name, item.quantity)
            for item in self.items.all()
        )


class OrderItem(models.Model):
    order = models.ForeignKey(
        Order, on_delete=models.CASCADE, related_name='items'
    )
    product_slug = models.CharField(max_length=100)
    product_name = models.CharField(max_length=200)
    unit_price = models.PositiveIntegerField()
    quantity = models.PositiveSmallIntegerField()
    line_total = models.PositiveIntegerField()

    def __str__(self):
        return '{} x {}'.format(self.product_name, self.quantity)


@receiver(post_migrate, dispatch_uid='core.create_team_role_groups')
def create_team_role_groups(sender, app_config, using, apps, **kwargs):
    if app_config.label != 'core':
        return
    from .team_people import sync_team_roles

    sync_team_roles(using=using, app_config=app_config, apps=apps)
