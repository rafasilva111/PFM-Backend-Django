##
#       General imports
##


##
#   Default
#

from web_project import TemplateLayout

##
#   Django
#

from django.shortcuts import render,redirect,get_object_or_404
from django.utils.decorators import method_decorator
from apps.common.redirects import redirect_back
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.urls import reverse
from django.core.paginator import Paginator
from django.views.generic import TemplateView
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.contrib import messages

from apps.user_app.models import User
from apps.recipe_app.models import Recipe, RecipeReport, RecipeAuditLog
from apps.recipe_app.filters import RecipeFilter, RecipeAuditLogFilter, RecipeAuditLogStatusHistoryFilter, RecipeReportFilter
from apps.recipe_app.forms import RecipeReportForm
from django.contrib.auth.decorators import permission_required
from apps.common.functions import get_bucket




from datetime import  timedelta


###
#
#   Views
#
##



###
#   Recipe
##



def visible_recipes(user):
    """Recipes a dashboard user may see: their company's for company accounts, all for app staff."""
    records = Recipe.objects.all()
    if user.type in [User.UserType.COMPANY_ADMIN, User.UserType.COMPANY_STAFF]:
        records = records.filter(company=user.company)
    return records


def visible_recipe_reports(user):
    """Recipe reports a user may see (same rules as the report table)."""
    records = RecipeReport.objects.all()
    if user.type in [User.UserType.COMPANY_ADMIN, User.UserType.COMPANY_STAFF]:
        records = records.filter(recipe__company=user.company)
    elif user.type == User.UserType.NORMAL:
        records = records.filter(user=user)
    return records


@method_decorator(login_required, name='dispatch')
class RecipeTableView(PermissionRequiredMixin, TemplateView):
    template_name = 'recipe_app/recipe/table.html'
    permission_required = "recipe_app.can_view_recipes"
    page_size = 10

    def get_context_data(self, **kwargs):
        # Initialize template layout
        context = TemplateLayout.init(self, super().get_context_data(**kwargs))

        # Retrieve and order all tasks
        records = Recipe.objects.all().order_by('-id')
        
        # Company users should only see recipes from their own company
        if self.request.user.type in [User.UserType.COMPANY_ADMIN, User.UserType.COMPANY_STAFF]:
            records = records.filter(company=self.request.user.company)
        
        # Apply filtering based on request parameters
        filter = RecipeFilter(self.request.GET, queryset=records)
        filtered_records = filter.qs

        # Implement pagination 
        paginator = Paginator(
            filtered_records, 
            self.request.GET.get("page_size", self.page_size)
        )
        page_obj = paginator.get_page(self.request.GET.get("page"))
        
        # Created context
        context.update(
            {
                "filter": filter,
                "total_count": paginator.count,
                "page_obj": page_obj,
            }
        )
        
        return context

@method_decorator(login_required, name='dispatch')
class RecipeDetailView(PermissionRequiredMixin, TemplateView):
    template_name = 'recipe_app/recipe/detail.html'
    permission_required = "recipe_app.can_view_recipe"
    page_size = 10

    def get_context_data(self, **kwargs):
        
        # Initialize template layout
        context = TemplateLayout.init(self, super().get_context_data(**kwargs))
        
        # Retrieve Recipe instance, if company user filter by company
        filters = {"id": kwargs["id"]}
        if self.request.user.type in [User.UserType.COMPANY_ADMIN, User.UserType.COMPANY_STAFF]:
            filters["company"] = self.request.user.company
        instance = get_object_or_404(Recipe, **filters)

        # Image

        ## Reference to the image file in Firebase Storage
        if instance.image:
            bucket = get_bucket()
            blob = bucket.blob(instance.image)
            
            # Get the download URL
            context['image_url'] = blob.generate_signed_url(timedelta(minutes=15))

        # Retrieve and order all instances
        report_instances = instance.reports.all().order_by('-created_at')
        audit_log_instances = instance.audit_logs.all().order_by('-created_at')
        
        # Apply filtering based on request parameters
        audit_log_filter = RecipeAuditLogFilter(self.request.GET, queryset=audit_log_instances)
        filtered_audit_log_instances = audit_log_filter.qs
        report_filter = RecipeFilter(self.request.GET, queryset=report_instances)
        filtered_report_instances = report_filter.qs
        
        # Implement Pagination
        audit_log_paginator = Paginator(
            filtered_audit_log_instances,
            per_page=self.request.GET.get('page_size',self.page_size)
        )  
        audit_log_page_obj = audit_log_paginator.get_page(
            number = self.request.GET.get('page')
        )
        report_paginator = Paginator(
            filtered_report_instances,
            per_page=self.request.GET.get('page_size',self.page_size)
        )
        report_page_obj = report_paginator.get_page(
            number = self.request.GET.get('page')
        )
        
        # Created context
        context.update(
            {
                "instance": instance,
                "audit_log_filter": audit_log_filter,
                "audit_log_page_obj": audit_log_page_obj,
                "report_filter": report_filter,
                "report_page_obj": report_page_obj,            
            }
        )
        
        return context


@login_required
@require_POST
@permission_required("recipe_app.can_delete_recipe",raise_exception=True)
def recipe_delete(request, id):
    
    instance = get_object_or_404(Recipe, id=id)
    instance.delete()

    return redirect('recipes')


###
#   Recipe Audit Logs
##


@method_decorator(login_required, name='dispatch')
class AuditLogTableView(PermissionRequiredMixin, TemplateView):
    template_name = 'recipe_app/audit_log/table.html'
    permission_required = "recipe_app.can_view_audit_logs"
    page_size = 10

    def get_context_data(self, **kwargs):
        
        # Initialize template layout
        context = TemplateLayout.init(self, super().get_context_data(**kwargs))
        
        # Retrieve and order all tasks
        records = RecipeAuditLog.objects.all().order_by('-id')
        
        # Apply filtering based on request parameters
        filter = RecipeAuditLogFilter(self.request.GET, queryset=records)
        filtered_records = filter.qs
        
        # Implement pagination 
        paginator = Paginator(
            filtered_records, 
            self.request.GET.get("page_size", self.page_size)
        )
        page_obj = paginator.get_page(self.request.GET.get("page"))

        # Created context
        context.update(
            {
                "filter": filter,
                "total_count": paginator.count,
                "page_obj": page_obj,
            }
        )
        
        return context

@method_decorator(login_required, name='dispatch')
class AuditLogDetailView(PermissionRequiredMixin, TemplateView):
    template_name = 'recipe_app/audit_log/detail.html'
    permission_required = "recipe_app.can_view_audit_log"
    page_size = 10

    def get_context_data(self, **kwargs):
        
        # Initialize template layout
        context = TemplateLayout.init(self, super().get_context_data(**kwargs))
        
        # Retrieve the Job by ID
        instance = RecipeAuditLog.objects.get(id=kwargs["id"])
        
        # Apply filtering based on request parameters
        filter = RecipeAuditLogStatusHistoryFilter(self.request.GET, queryset=instance.status_history.all().order_by('-changed_at'))
        filtered_records = filter.queryset.order_by('-changed_at')
        
        # Implement pagination 
        paginator = Paginator(
            filtered_records, 
            self.request.GET.get("page_size", self.page_size)
        )
        page_obj = paginator.get_page(self.request.GET.get("page"))
        
        # Create context
        context.update(
            {
                "instance": instance,
                "filter": filter,
                "total_count": paginator.count,
                "page_obj": page_obj,
            }
        )
        
        return context
    
@login_required
@require_POST
@permission_required("recipe_app.can_delete_audit_log",raise_exception=True)
def audit_log_delete(request, id):

    instance = get_object_or_404(RecipeAuditLog, id=id)
    
    try:
        instance.delete()
    except ValueError as e:
        messages.error(request, str(e))
        
    return redirect_back(request, 'audit_logs')

@login_required
@require_POST
@permission_required("recipe_app.can_accept_audit_log",raise_exception=True)
def audit_log_accept(request, id):


    instance = get_object_or_404(RecipeAuditLog, id=id)
    instance.accept(changed_by=request.user)
    return redirect_back(request, 'audit_logs')

@login_required
@require_POST
@permission_required("recipe_app.can_unaccept_audit_log",raise_exception=True)
def audit_log_unaccept(request, id):

    instance = get_object_or_404(RecipeAuditLog, id=id)
    instance.unaccept(changed_by=request.user)
    return redirect_back(request, 'audit_logs')

@login_required
@require_POST
@permission_required("recipe_app.can_review_audit_log",raise_exception=True)
def audit_log_review(request, id):

    instance = get_object_or_404(RecipeAuditLog, id=id)
    instance.review(changed_by=request.user)
    return redirect_back(request, 'audit_logs')

@login_required
@require_POST
@permission_required("recipe_app.can_unreview_audit_log",raise_exception=True)
def audit_log_unreview(request, id):

    instance = get_object_or_404(RecipeAuditLog, id=id)
    instance.unreview(changed_by=request.user)
    return redirect_back(request, 'audit_logs')


###
#   Recipe Reports
##



@method_decorator(login_required, name='dispatch')
class RecipeReportTableView(PermissionRequiredMixin, TemplateView):
    template_name = 'recipe_app/report/table.html'
    permission_required = "recipe_app.can_view_recipe_reports"
    page_size = 10

    def get_context_data(self, **kwargs):
        # Initialize template layout
        context = TemplateLayout.init(self, super().get_context_data(**kwargs))

        # Retrieve and order the recipe reports this user may see
        records = visible_recipe_reports(self.request.user).order_by('-id')
        
        # Apply filtering based on request parameters
        filter = RecipeReportFilter(self.request.GET, queryset=records)
        filtered_records = filter.qs

        # Implement pagination
        paginator = Paginator(
            filtered_records,
            self.request.GET.get("page_size", self.page_size)
        )
        page_obj = paginator.get_page(self.request.GET.get("page"))

        # Update context with filter, pagination, and permissions
        context.update(
            {
                "filter": filter,
                "total_count": paginator.count,
                "page_obj": page_obj,
            }
        )

        return context

@method_decorator(login_required, name='dispatch')
class RecipeReportDetailView(PermissionRequiredMixin, TemplateView):
    template_name = 'recipe_app/report/detail.html'
    permission_required = "recipe_app.can_view_recipe_report"

    def get_context_data(self, **kwargs):
        context = TemplateLayout.init(self, super().get_context_data(**kwargs))
        context['instance'] = get_object_or_404(
            visible_recipe_reports(self.request.user).select_related('recipe', 'user', 'reviewed_by'),
            id=kwargs['id'],
        )
        return context

@method_decorator(login_required, name='dispatch')
class RecipeReportCreateView(PermissionRequiredMixin, TemplateView):
    """Create a report; ?recipe=<id> preselects the recipe."""
    template_name = 'recipe_app/report/create.html'
    permission_required = "recipe_app.can_create_recipe_report"

    def get_form(self, data=None):
        form = RecipeReportForm(data, initial={'recipe': self.request.GET.get('recipe')})
        form.fields['recipe'].queryset = visible_recipes(self.request.user)
        return form

    def get_context_data(self, **kwargs):
        context = TemplateLayout.init(self, super().get_context_data(**kwargs))
        context.setdefault('form', self.get_form())
        return context

    def post(self, request, *args, **kwargs):
        form = self.get_form(request.POST)
        if form.is_valid():
            instance = form.save(commit=False)
            instance.user = request.user
            instance.save()
            return redirect(reverse('recipe_report_detail', args=[instance.id]))
        return render(request, self.template_name, self.get_context_data(form=form, **kwargs))

@login_required
@require_POST
@permission_required("recipe_app.can_delete_recipe_report",raise_exception=True)
def recipe_report_delete(request, id):
    
    instance = get_object_or_404(RecipeReport, id=id)
    instance.delete()
    return redirect('recipe_reports')

@login_required
@require_POST
@permission_required("recipe_app.can_review_recipe_report",raise_exception=True)
def recipe_report_review(request, id):

    instance = get_object_or_404(RecipeReport, id=id)
    instance.review(reviewed_by=request.user)
    return redirect_back(request, 'recipe_reports')

@login_required
@require_POST
@permission_required("recipe_app.can_unreview_recipe_report",raise_exception=True)
def recipe_report_unreview(request, id):

    instance = get_object_or_404(RecipeReport, id=id)
    instance.unreview()
    return redirect_back(request, 'recipe_reports')

