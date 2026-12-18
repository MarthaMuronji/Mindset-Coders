from django.http import HttpResponsePermanentRedirect
from django.urls import path, reverse

from . import orders
from . import registration
from . import team_orders
from . import team
from . import team_people
from . import views
from django.conf import settings
from django.conf.urls.static import static


def _redirect_to(target_name, fragment='', kwargs=None):
    """Permanent redirect to another named route, built with reverse.

    The old page addresses now live inside the new pages, so each one
    hands the visitor straight to the section that replaced it.
    """
    def redirect_view(request, **request_kwargs):
        url = reverse(target_name, kwargs=kwargs or request_kwargs)
        if fragment:
            url = '{}#{}'.format(url, fragment)
        return HttpResponsePermanentRedirect(url)
    return redirect_view


urlpatterns = [
    path('', views.home, name='home'),
    # Mindset Learn now leads straight to the Join form, so the old address
    # keeps working as a permanent redirect for every link already out there
    path('mindset-learn/', _redirect_to('join'), name='mindset_learn'),
    path('join/', registration.join, name='join'),
    path('join/thanks/', registration.join_thanks, name='join_thanks'),
    path('about/', views.about, name='about'),
    path('programs/', _redirect_to('for_schools', 'programs'), name='programs'),
    path('contact/', views.contact, name='contact'),
    path('competitions/', _redirect_to('global_opportunities', 'how-competitions-work'), name='competitions'),
    path('global-opportunities/', views.global_opportunities, name='global_opportunities'),
    path('for-schools/', views.for_schools, name='for_schools'),
    path('for-educators/', _redirect_to('for_schools', 'teacher-training'), name='for_educators'),
    path('events/', _redirect_to('global_opportunities'), name='events'),
    path('for-learners/', _redirect_to('join'), name='for_learners'),
    path('partners/', views.partners, name='partners'),
    path('innovators-circle/', views.innovators_circle, name='innovators_circle'),
    path('university-preparation/', _redirect_to('home'), name='university_preparation'),
    path('privacy/', views.privacy, name='privacy'),
    path('careers/', views.careers, name='careers'),
    path('careers/apply/', views.careers_apply, name='careers_apply'),
    path('refund-policy/', views.refund_policy, name='refund_policy'),
    path('shop/', views.shop, name='shop'),
    path('shop/cart/', views.shop_cart, name='shop_cart'),
    path('shop/order/', orders.shop_order, name='shop_order'),
    path('shop/order/thanks/', orders.shop_order_thanks, name='shop_order_thanks'),
    path('shop/<slug:slug>/', views.shop_product_detail, name='shop_product_detail'),
    path('steam-experience/', views.steam_experience, name='steam_experience'),
    path('impact/', views.impact, name='impact'),
    path('share-your-story/', views.share_story, name='share_story'),
    path('review/', views.review_list, name='review_list'),
    path('review/login/', views.ReviewLoginView.as_view(), name='review_login'),
    path('review/logout/', views.review_logout, name='review_logout'),
    path('review/password/', views.ReviewPasswordChangeView.as_view(), name='review_password'),
    path('review/story/<int:pk>/', views.review_action, name='review_action'),
    path('resources/', _redirect_to('shop'), name='resources'),
    path('the-mindset-edit/', views.blog, name='blog'),
    path('the-mindset-edit/images/<int:pk>/', views.blog_image, name='blog_image'),
    path('the-mindset-edit/<slug:slug>/', views.blog_detail, name='blog_detail'),
    # The old blog addresses keep working with permanent redirects
    path('blog/', _redirect_to('blog'), name='blog_legacy'),
    path('blog/<slug:slug>/', _redirect_to('blog_detail'), name='blog_legacy_detail'),
    path('team/login/', team.TeamLoginView.as_view(), name='team_login'),
    path(
        'team/password/forgot/',
        team_people.team_password_reset_request,
        name='team_password_reset_request',
    ),
    path(
        'team/password/reset/<str:uidb64>/<str:token>/',
        team_people.team_password_reset_confirm,
        name='team_password_reset_confirm',
    ),
    path('team/logout/', team.team_logout, name='team_logout'),
    path('team/', team.team_home, name='team_home'),
    path('team/blog/', views.team_blog_posts, name='team_blog_posts'),
    path('team/blog/new/', views.team_blog_create, name='team_blog_create'),
    path('team/blog/images/upload/', views.team_blog_image_upload, name='team_blog_image_upload'),
    path('team/blog/<int:pk>/edit/', views.team_blog_edit, name='team_blog_edit'),
    path('team/blog/<int:pk>/preview/', views.team_blog_preview, name='team_blog_preview'),
    path('team/blog/<int:pk>/delete/', views.team_blog_delete, name='team_blog_delete'),
    path('team/registrations/', team.registration_list, name='team_registrations'),
    path(
        'team/registrations/<int:pk>/',
        team.registration_detail,
        name='team_registration_detail',
    ),
    path(
        'team/registrations/<int:pk>/actions/<slug:action>/',
        team.registration_action,
        name='team_registration_action',
    ),
    path('team/orders/', team_orders.order_list, name='team_orders'),
    path('team/orders/<int:pk>/', team_orders.order_detail, name='team_order_detail'),
    path('team/orders/<int:pk>/actions/<slug:action>/', team_orders.order_action, name='team_order_action'),
    path('team/messages/', team.message_list, name='team_messages'),
    path(
        'team/messages/<int:pk>/follow-up/',
        team.message_follow_up,
        name='team_message_follow_up',
    ),
    path('team/roster/', team.roster_list, name='team_roster'),
    path('team/roster/<int:pk>/', team.roster_detail, name='team_roster_detail'),
    path(
        'team/applications/export/',
        views.team_applications_export,
        name='team_applications_export',
    ),
    path(
        'team/applications/<int:pk>/',
        views.team_application_detail,
        name='team_application_detail',
    ),
    path('team/applications/<int:pk>/delete/', views.team_application_delete, name='team_application_delete'),
    path('team/careers/<slug:slug>/toggle/', views.team_career_role_toggle, name='team_career_role_toggle'),
    path(
        'team/applications/',
        views.team_applications,
        name='team_applications',
    ),
    path('team/people/', team_people.people_list, name='team_people'),
    path(
        'team/welcome/<uidb64>/<token>/',
        team_people.team_welcome,
        name='team_welcome',
    ),
    path('team/audit/', team_people.audit_log, name='team_audit'),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
