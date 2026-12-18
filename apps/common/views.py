###
#       General imports
##


##
#   Default
#

from django.views.generic import TemplateView
from django.utils.decorators import method_decorator
from django.contrib.auth.decorators import login_required
import markdown
from django.db.models import Count, Q
from django.db.models.functions import ExtractMonth
from django.utils import timezone
from django.views.decorators.http import require_GET
from django.http import JsonResponse

##
#   Extras
#

from web_project import TemplateLayout, TemplateHelper
from datetime import timedelta

###
#       App specific imports
##


##
#   Models
#

from apps.etl_app.models import Task, Job

##
#   Serializers
#


##
#   Forms
#



##
#   Functions
#


##
#   Contants
#




###
#
#       Others Views 
#   
##



TASK_TYPE_LABELS = [
    (Task.TaskType.EXTRACT, "Extract"),
    (Task.TaskType.TRANSFORM, "Transform"),
    (Task.TaskType.LOAD, "Load"),
    (Task.TaskType.FULL_PROCESS, "Full Process"),
    (Task.TaskType.TEST, "Test"),
    (Task.TaskType.FAILURE, "Failure"),
    (Task.TaskType.EMPTY, "Empty"),
]


@method_decorator(login_required, name="dispatch")
class DashboardsView(TemplateView):
    template_name = "dashboard_analytics.html" 
    # Predefined function
    def get_context_data(self, **kwargs):
        context = TemplateLayout.init(self, super().get_context_data(**kwargs))
        context["user"] = self.request.user

        now = timezone.localtime()
        this_month = Q(created_at__year=now.year, created_at__month=now.month)
        same_month_last_year = Q(created_at__year=now.year - 1, created_at__month=now.month)

        # One query per model for the totals and monthly comparisons
        task_stats = Task.objects.aggregate(
            total=Count('id'),
            this_month=Count('id', filter=this_month),
            last_year=Count('id', filter=same_month_last_year),
        )
        job_stats = Job.objects.aggregate(
            total=Count('id'),
            this_month=Count('id', filter=this_month),
            last_year=Count('id', filter=same_month_last_year),
        )

        context["tasks_count_in_this_month"] = task_stats["this_month"]
        context["jobs_count_in_this_month"] = job_stats["this_month"]
        context["tasks_count_growth"] = task_stats["this_month"] / max(task_stats["last_year"], 1) * 100
        context["jobs_count_growth"] = job_stats["this_month"] / max(job_stats["last_year"], 1) * 100

        #   Tasks Statistics
        context["tasks_count"] = task_stats["total"]
        context["jobs_count"] = job_stats["total"]

        counts_by_type = dict(Task.objects.values_list('type').annotate(c=Count('id')).order_by())
        task_counts = [
            (counts_by_type.get(task_type, 0), f"{label} Tasks")
            for task_type, label in TASK_TYPE_LABELS
        ]
        task_counts.sort(key=lambda x: x[0], reverse=True)
        context["task_counts_statistics"] = task_counts

        # Lastest Activities
        latest_tasks = list(Task.objects.all().order_by("-created_at",)[:10])
        latest_jobs = list(Job.objects.all().order_by("-created_at")[:10])
        latest_activities = sorted(latest_tasks + latest_jobs, key=lambda x: x.created_at, reverse=True)[:7]
        context["latest_activities"] = latest_activities
        
        return context


###
#
#   Error Views
#
##


class Custom403View(TemplateView):
    template_name = "common/page_error.html"
    status_code = 403

    def dispatch(self, request, *args, **kwargs):
        # Error handlers must answer every method (a 403 on a POST is still a 403).
        return self.get(request, *args, **kwargs)

    def get(self, request, *args, **kwargs):
        context = TemplateLayout.init(self, super().get_context_data(**kwargs))
        context.update({
            "layout_path": TemplateHelper.set_layout("layout_blank.html", context),
            "title": "403 Forbidden 🚫",
            "description": "Oops! You don’t have permission to access this page.\n\
              If you think this is a mistake, please contact support.",
        })
        
        return self.render_to_response(context, status=403)
    
class Custom500View(TemplateView):
    template_name = "common/page_error.html"
    status_code = 500 

    def dispatch(self, request, *args, **kwargs):
        # Error handlers must answer every method (a 403 on a POST is still a 403).
        return self.get(request, *args, **kwargs)

    def __init__(self, **kwargs):
        self.status_code = kwargs.pop('status_code', self.status_code)
        super().__init__(**kwargs)

    def get(self, request, *args, **kwargs):
        context = TemplateLayout.init(self, super().get_context_data(**kwargs))
        context.update({
            "layout_path": TemplateHelper.set_layout("layout_blank.html", context),
            "title": "Oops! Something went wrong. ⚠️",
            "description": "We're sorry, but it seems the page you're looking for cannot be found or there was an issue with your request.",
        })
        return self.render_to_response(context, status=self.status_code)


###
#
#   Miscellaneous
#
##

@method_decorator(login_required, name="dispatch")
class ReadMeView(TemplateView):
    template_name = "readme.html" 

    def get_context_data(self, **kwargs):
        context = TemplateLayout.init(self, super().get_context_data(**kwargs))
        
        
        with open("README.md", "r") as f:  # Adjust the file path as needed
            readme_content = f.read()
        html_content = markdown.markdown(readme_content)
        context.update({
            "layout_path": TemplateHelper.set_layout("layout_vertical.html", context),
            "html_content": html_content,
        })
        
    
        return context

class TermsAndConditionsView(TemplateView):
    template_name = "common/miscellaneous/terms_and_conditions.html"
    
    def get_context_data(self, **kwargs):
        context = TemplateLayout.init(self, super().get_context_data(**kwargs))
        context['layout_path']  = TemplateHelper.set_layout("layout_blank.html", context)
        # Add previous page URL to context if available
        context['previous_page'] = self.request.META.get('HTTP_REFERER')
        return context
    
@login_required
@require_GET
def total_task_report_chart_data(request):
    """
    Generates chart data for total tasks report for a given year.

    Args:
        request (HttpRequest): The HTTP request object.
        year (int or str): The year for which the report is generated.

    Returns:
        JsonResponse: A JSON response containing the available years and datasets.
            The response structure is as follows:
                "available_years": [list of years with task data available],
                        "name": "current_year",
                        "data": [list of task counts for each month of the current year]
    """
    current_year = timezone.localdate().year
    five_years_ago = current_year - 5

    available_years = sorted(
        {d.year for d in Task.objects.filter(created_at__year__gte=five_years_ago).dates('created_at', 'year')}
    )

    per_month = dict(
        Task.objects.filter(created_at__year=current_year)
        .annotate(month=ExtractMonth('created_at'))
        .values_list('month')
        .annotate(c=Count('id'))
        .order_by()
    )

    data = {
        "available_years": available_years,
        "datasets": [
            {
                "name": str(current_year),
                "data": [per_month.get(month, 0) for month in range(1, 13)],
            }
        ]
    }
    return JsonResponse(data)


@login_required
@require_GET
def total_task_chart_data(request):
    now = timezone.now()
    one_week_ago = now - timedelta(days=7)
    two_weeks_ago = now - timedelta(days=14)

    last_week = Task.objects.filter(created_at__gte=two_weeks_ago, created_at__lt=one_week_ago).count()
    current_by_type = dict(
        Task.objects.filter(created_at__gte=one_week_ago).values_list('type').annotate(c=Count('id')).order_by()
    )
    current_total = sum(current_by_type.values())

    data = {
        "series": [current_by_type.get(task_type, 0) for task_type, _label in TASK_TYPE_LABELS],
        "total": current_total,
        "growth": current_total / max(last_week, 1) * 100,
    }
    return JsonResponse(data)


@require_GET
def health(request):
    """Liveness/readiness probe for Docker and load balancers: checks the database."""
    from django.db import connection
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except Exception:
        return JsonResponse({"status": "unavailable"}, status=503)
    return JsonResponse({"status": "ok"})
