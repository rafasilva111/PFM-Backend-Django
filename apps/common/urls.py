###
#       General imports
##

##
#   Django 
#

from django.contrib import admin
from django.urls import  path, include
from django.views.static import serve
from django.conf import settings

##
#   Third Party
#

import os

##
#   Views 
#

from apps.common.views import DashboardsView, ReadMeView,TermsAndConditionsView, total_task_chart_data,total_task_report_chart_data, health
from apps.user_app.views import LoginView,LogoutView,\
    PasswordResetView,PasswordResetDoneView,PasswordResetConfirmView,PasswordResetCompleteView
from django.views.generic import TemplateView
from apps.user_app.vault_login import vault_login
##
#   Views 
#

from django.contrib.admin.views.decorators import staff_member_required


def _docs_view(view):
    """Staff only unless PUBLIC_API_DOCS is on (checked per request)."""
    protected = staff_member_required(view, login_url='login')

    def wrapper(request, *args, **kwargs):
        if settings.PUBLIC_API_DOCS:
            return view(request, *args, **kwargs)
        return protected(request, *args, **kwargs)

    return wrapper


urlpatterns = [
    path("health", health, name="health"),
    
    
    
    
    ###
    #
    #       Common App
    #   
    ##

    path("", DashboardsView.as_view(), name="home"),
    
    path('login', LoginView.as_view(), name="login"),
    path('logout', LogoutView.as_view(), name="logout"), 
    path('auth/vault-login', vault_login, name="vault_login"),
    
    path('password_reset', PasswordResetView.as_view(), name="password_reset"),
    path('password_reset/done', PasswordResetDoneView.as_view(), name="password_reset_done"),
    path('reset/<uidb64>/<token>', PasswordResetConfirmView.as_view(), name="password_reset_confirm"),
    path('reset/done', PasswordResetCompleteView.as_view(), name="password_reset_complete"),
    

    ###
    #   Misc
    ##

    path("readme", ReadMeView.as_view(), name="readme"),
    path("terms_and_conditions", TermsAndConditionsView.as_view(), name="terms_and_conditions"),
    
    path("total-task-chart-data", total_task_chart_data, name="total_task_chart_data"),
    path("total-task-report-chart-data", total_task_report_chart_data, name="total_task_report_chart_data"),
    
    # Internal (Sphinx) docs: staff only unless PUBLIC_API_DOCS is on.
    path('docs/', _docs_view(TemplateView.as_view(template_name='index.html')), name='general_docs'),
    path('docs/<path:path>', _docs_view(serve), {
        'document_root': os.path.join(settings.BASE_DIR, 'docs/build/html'),
    }),
    
    
    ###
    #   Admin Routes
    ##
    
    path("admin/", admin.site.urls),


    ###
    #
    #       API App
    #   
    ##
    
    path("api/v1/", include("apps.api.urls")),

    
    ###
    #
    #       User App
    #   
    ##
    
    path("", include("apps.user_app.urls")),
    
    
    ###
    #
    #       ETL App
    #   
    ##
    
    path("", include("apps.etl_app.urls")),
    
    ###
    #
    #       Recipe App
    #   
    ##
    
    path("", include("apps.recipe_app.urls")),
    
    
]

from apps.common.views import Custom403View, Custom500View

#handler400 = Custom500View.as_view(status_code=400)
handler403 = Custom403View.as_view()
handler404 = Custom500View.as_view(status_code=404)
handler500 = Custom500View.as_view(status_code=500)
