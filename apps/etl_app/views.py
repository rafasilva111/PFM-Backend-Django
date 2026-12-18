###
#       General imports
##


##
#   Default
#

from web_project import TemplateLayout

##
#   Django
#

from django.shortcuts import render, redirect, get_object_or_404
from django.utils.decorators import method_decorator
from django.contrib.auth.decorators import login_required, permission_required
from django.views.decorators.http import require_GET, require_POST
from django.urls import reverse
from django.core.paginator import Paginator
from django.views.generic import TemplateView
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.http import FileResponse, HttpResponse
from django.contrib import messages
from django.http import JsonResponse

##
#   Api Swagger
#


##
#   Extras
#

from os import path
from math import floor

###
#       App specific imports
##


##
#   Models
#

from apps.etl_app.models import Job, Task

##
#   Serializers
#


##
#   Forms
#

from apps.etl_app.forms import  TaskForm, JobForm, TimeConditionForm,ThresholdConditionForm


##
#   Filters
#

from apps.etl_app.filters import JobFilter, TaskFilter, IssueFilter

##
#   Functions
#

from apps.etl_app.functions import tail_colored_log, count_lines


##
#   Contants
#

from apps.common.constants import WEBSOCKET_URL


###
#
#   Jobs
#
##


@method_decorator(login_required, name="dispatch")
class JobTableView(PermissionRequiredMixin, TemplateView):
    """
    A view class that displays a paginated table of jobs with filtering capabilities.
    This view requires user authentication and specific permission to view jobs.
    It extends TemplateView and implements PermissionRequiredMixin for access control.

    Attributes:
        template_name (str): Path to the template used to render the job table.
        page_size (int): Default number of items per page.
        permission_required (str): Permission required to access this view.

    Methods:
        get_context_data(**kwargs): Prepares and returns the context data for template rendering.
            - Initializes template layout.
            - Retrieves and orders all jobs.
            - Applies filtering based on request parameters.
            - Implements pagination.
            - Adds create job permission check.
    """

    template_name = "etl_app/job/table.html"
    permission_required = "etl_app.can_view_jobs"
    page_size = 10

    def get_context_data(self, **kwargs):
        """
        Prepares and returns the context data for template rendering.
        - Initializes template layout.
        - Retrieves and orders all jobs.
        - Applies filtering based on request parameters.
        - Implements pagination.
        - Adds create job permission check.

        Returns:
            dict: Context containing:
                - filter: Filtered queryset of jobs.
                - page_obj: Paginator object with job records.
                - can_create_job: Boolean indicating if user can create jobs.
                - can_edit_job: Boolean indicating if user can edit jobs.
                - can_view_job: Boolean indicating if user can view jobs.
                - can_delete_job: Boolean indicating if user can delete jobs.
        """
        # Initialize template layout
        context = TemplateLayout.init(self, super().get_context_data(**kwargs))

        # Retrieve and order all Instances
        records = Job.objects.all().order_by("-id")
        
        # Apply filtering based on request parameters
        filter = JobFilter(self.request.GET, queryset=records)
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
class JobDetailView(PermissionRequiredMixin, TemplateView):
    """
    A view class for displaying job details.

    This class handles the display of job-specific information and associated log files.
    Requires user authentication to access the view.

    Attributes:
        template_name (str): The template used for rendering the job detail view.
        page_size (int): Number of items to display per page.
        permission_required (str): The required permission to access this view.

    Methods:
        get_context_data(**kwargs): Prepares and returns the context data for template rendering.

    Parameters:
        kwargs["id"] (int): The ID of the job to be displayed.

    Returns:
        dict: Context dictionary containing:
            - record: Job object retrieved from database.
            - log: Content of the job's log file (if exists).
            - WEBSOCKET_URL: WebSocket host configuration.
            - Additional template layout context data.
    """
    
    template_name = "etl_app/job/detail.html"
    permission_required = "etl_app.can_view_job"
    page_size = 10

    def get_context_data(self, **kwargs):
        """
        Prepares and returns the context data for template rendering.
        - Initializes template layout.
        - Retrieves the job by ID.
        - Reads the job's log file if it exists.
        - Adds WebSocket host configuration.

        Returns:
            dict: Context dictionary containing:
                - record: Job object retrieved from database.
                - log: Content of the job's log file (if exists).
                - WEBSOCKET_URL: WebSocket host configuration.
        """
        # Initialize template layout
        context = TemplateLayout.init(self, super().get_context_data(**kwargs))
        
        # Retrieve Instances
        instance = Job.objects.get(id=kwargs["id"])

        # Retrieve the Job's Tasks
        tasks_records = instance.tasks.all().order_by("-started_at")
        trigger_history_records = instance.trigger_history.all().order_by("-created_at")
        
        # Apply filtering based on request parameters
        tasks_filter = TaskFilter(self.request.GET, queryset=tasks_records)
        tasks_filtered_records = tasks_filter.qs
        
        trigger_history_filter = TaskFilter(self.request.GET, queryset=trigger_history_records)
        trigger_history_filtered_records = trigger_history_filter.qs
        
        # Implement Pagination
        paginator = Paginator(
            tasks_filtered_records, 
            self.request.GET.get("page_size", self.page_size)
        )
        tasks_page_obj = paginator.get_page(self.request.GET.get("page"))
        
        
        trigger_history_paginator = Paginator(
            trigger_history_filtered_records, 
            self.request.GET.get("page_size", self.page_size)
        )
        trigger_history_page_obj = trigger_history_paginator.get_page(self.request.GET.get("page"))
        
        # Read the job's log file if it exists
        log_path = instance.log_path
        if log_path and path.isfile(log_path):
            # Last lines only, HTML-escaped, with log levels coloured server-side.
            context["log"] = tail_colored_log(filepath=log_path, offset=0, limit=JOB_LOG_TAIL_LINES)
        
                
        # Create context
        context.update(
            {
                "instance": instance,
                "WEBSOCKET_URL": WEBSOCKET_URL,
                "task_filter": tasks_filter,
                "tasks_page_obj": tasks_page_obj,
                "trigger_history_page_obj": trigger_history_page_obj,
                "trigger_history_filter": trigger_history_filter,
            }
        )

        return context


@method_decorator(login_required, name='dispatch')
class JobCreateView(PermissionRequiredMixin, TemplateView):
    """
    Class-based view for creating a new job.

    This view requires users to be authenticated and have the 'etl_app.can_create_job' permission.
    It renders a form for job creation and handles both GET and POST requests.

    Attributes:
        template_name (str): Path to the template used for rendering the job creation form.
        permission_required (str): Permission required to access this view.

    Methods:
        get_context_data(**kwargs): Adds form and layout context to template context.
        post(request, *args, **kwargs): Handles form submission, saves job if valid, 
            and redirects to job detail view.

    Returns:
        GET: Rendered template with job creation form.
        POST: Redirects to job detail view on success, or re-renders form with errors.
    """
    
    template_name = "etl_app/job/create.html"
    permission_required = "etl_app.can_create_job"
    form_class = JobForm
        
    def get_context_data(self, **kwargs):
        """
        Prepares and returns the context data for template rendering.
        - Initializes template layout.
        - Adds job form and time condition forms to context.

        Returns:
            dict: Context dictionary containing:
                - form: JobForm instance.
                - starting_condition_time_form: TimeConditionForm instance for starting condition.
                - stopping_condition_time_form: TimeConditionForm instance for stopping condition.
        """
        # Initialize template layout
        context = TemplateLayout.init(self, super().get_context_data(**kwargs))
        
        # Create context
        context.update({
            "form": self.form_class(),
            "starting_condition_time_form": TimeConditionForm(
                prefix="starting_condition_time_form"
            ),
            "stopping_condition_time_form": TimeConditionForm(
                prefix="stopping_condition_time_form"
            ),
            "stopping_condition_threshold_form": ThresholdConditionForm(
                prefix="stopping_condition_threshold_form"
            ),
        })
        
        return context

    def post(self, request, *args, **kwargs):
        """
        Handles form submission for creating a new job.
        - Validates and saves the job form and time condition forms.
        - Redirects to job detail view on success, or re-renders form with errors.

        Args:
            request (HttpRequest): The HTTP request object.

        Returns:
            HttpResponseRedirect: Redirects to job detail view on success.
            HttpResponse: Re-renders form with errors on failure.
        """

        job_form = self.form_class(request.POST)
        
        starting_time_condition_form = TimeConditionForm(
            request.POST, prefix="starting_condition_time_form"
        )
        stopping_time_condition_form = TimeConditionForm(
            request.POST, prefix="stopping_condition_time_form"
        )
        stopping_condition_threshold_form = ThresholdConditionForm(
            request.POST, prefix="stopping_condition_threshold_form"
        )
        
        
        if job_form.is_valid():
            starting_condition_form = None
            stopping_condition_form = None
            
            # Save the starting condition
            if job_form.instance.starting_condition_type:
                if job_form.instance.starting_condition_type.name == "time condition":
                    
                    starting_time_condition_form = TimeConditionForm(
                        request.POST, prefix="starting_condition_time_form"
                    )
                    if starting_time_condition_form.is_valid():
                        starting_condition_form = starting_time_condition_form
                    else:
                        # Collect all errors if any form is invalid
                        context = self.get_context_data()
                        context.update(
                            {
                                "form": job_form,
                                "starting_condition_time_form": starting_time_condition_form,
                                "stopping_condition_time_form": stopping_time_condition_form,
                            }
                        ) 
                        return self.render_to_response(context)

            # Save the stopping time condition
            if job_form.instance.stopping_condition_type:
                if job_form.instance.stopping_condition_type.name == "time condition":
                    if stopping_time_condition_form.is_valid():
                        stopping_condition_form = stopping_time_condition_form
                    else:
                        # Collect all errors if any form is invalid
                        context = self.get_context_data()
                        context.update(
                            {
                                "form": job_form,
                                "starting_condition_time_form": starting_time_condition_form,
                                "stopping_condition_time_form": stopping_time_condition_form,
                                "stopping_condition_threshold_form": stopping_condition_threshold_form,
                            }
                        ) 
                        return self.render_to_response(context)
                
                if job_form.instance.stopping_condition_type.name == "threshold condition":
                    if stopping_condition_threshold_form.is_valid():
                        stopping_condition_form = stopping_condition_threshold_form
                    else:
                        # Collect all errors if any form is invalid
                        context = self.get_context_data()
                        context.update(
                            {
                                "form": job_form,
                                "starting_condition_time_form": starting_time_condition_form,
                                "stopping_condition_time_form": stopping_time_condition_form,
                                "stopping_condition_threshold_form": stopping_condition_threshold_form,
                            }
                        ) 
                        return self.render_to_response(context)

            job = job_form.save(
                starting_condition_form,
                stopping_condition_form,
                created_by = request.user
            )
            return redirect(reverse("job_detail", args=[job.id]))

        # Create context
        context = self.get_context_data()
        context.update(
            {
                "form": job_form,
                "starting_condition_time_form": starting_time_condition_form,
                "stopping_condition_time_form": stopping_time_condition_form,
                "stopping_condition_threshold_form": stopping_condition_threshold_form,
            }
        )        
        return self.render_to_response(context)


@method_decorator(login_required, name='dispatch')
class JobEditView(PermissionRequiredMixin, TemplateView):
    """
    View for editing a user.

    Inherits from:
        PermissionRequiredMixin: Ensures the user has the required permissions.
        TemplateView: Renders a template.

    Attributes:
        template_name (str): The path to the template used for rendering the view.
        permission_required (str): The permission required to access this view.
        form_class (UserEditForm): The form class used for editing the user.

    Methods:
        get_object(): Retrieves the User object or raises a 404 error.
        get_context_data(**kwargs): Adds the UserEditForm to the context.
        post(request, *args, **kwargs): Handles form submission for editing a user.


        Returns:
            User: The user object retrieved by ID.


        Args:
            **kwargs: Additional context data.

        Returns:
            dict: The context data including the form.


        Args:
            request (HttpRequest): The HTTP request object.
            *args: Additional positional arguments.
            **kwargs: Additional keyword arguments.

        Returns:
            HttpResponse: The HTTP response object.
    """
    template_name = 'etl_app/job/edit.html'
    permission_required = 'etl_app.can_edit_job'
    form_class = JobForm

    
    def get_context_data(self, **kwargs):
        """
        Prepares and returns the context data for template rendering.
        - Initializes template layout.
        - Adds job form and time condition forms to context.
    
        Returns:
            dict: Context dictionary containing:
                - form: JobForm instance.
                - starting_condition_time_form: TimeConditionForm instance for starting condition.
                - stopping_condition_time_form: TimeConditionForm instance for stopping condition.
        """
        # Initialize template layout
        context = TemplateLayout.init(self, super().get_context_data(**kwargs))
        
        return context

    def get(self, request, *args, **kwargs):
        
        # Obtain the context
        context = self.get_context_data(**kwargs)
        
        # Retrieve Instances
        instance = Job.objects.get(id=kwargs["id"])
        
        # Create context
        context.update({
            "form": self.form_class(instance=instance),
            "starting_condition_time_form": TimeConditionForm(
            prefix="starting_condition_time_form",
            instance=instance.starting_condition if instance.starting_condition_type and instance.starting_condition_type.name == "time condition" else None
        ),
            "stopping_condition_time_form": TimeConditionForm(
            prefix="stopping_condition_time_form",
            instance=instance.stopping_condition if instance.stopping_condition_type and instance.stopping_condition_type.name == "time condition" else None
        ), 
            "stopping_condition_threshold_form": ThresholdConditionForm(
                prefix="stopping_condition_threshold_form",
                instance=instance.stopping_condition if instance.stopping_condition_type and instance.stopping_condition_type.name == "threshold condition" else None
            ),
        })
        
        return self.render_to_response(context)
        
    def post(self, request, *args, **kwargs):
        """
        Handles form submission for creating a new job.
        - Validates and saves the job form and time condition forms.
        - Redirects to job detail view on success, or re-renders form with errors.

        Args:
            request (HttpRequest): The HTTP request object.

        Returns:
            HttpResponseRedirect: Redirects to job detail view on success.
            HttpResponse: Re-renders form with errors on failure.
        """
        
        # Retrieve Instances
        instance = Job.objects.get(id=kwargs["id"])
        
        # Create job form
        job_form = self.form_class(request.POST, instance=instance)
        
        # Create Starting forms
        starting_time_condition_form = TimeConditionForm(
            request.POST,
            prefix="starting_condition_time_form",
            instance=instance.starting_condition if instance.starting_condition_type and instance.starting_condition_type.name == "time condition" else None
        )
        
        # Stopping condition forms
        stopping_time_condition_form = TimeConditionForm(
            request.POST,
            prefix="stopping_condition_time_form",
            instance=instance.stopping_condition if instance.stopping_condition_type and instance.stopping_condition_type.name == "time condition" else None
        )
        stopping_condition_threshold_form = ThresholdConditionForm(
            request.POST,
            prefix="stopping_condition_threshold_form",
            instance=instance.stopping_condition if instance.stopping_condition_type and instance.stopping_condition_type.name == "threshold condition" else None
        )
        
        # Validate Job form
        if job_form.is_valid():
            starting_condition_form = None
            stopping_condition_form = None

            # Check if Starting Condition
            if job_form.instance.starting_condition_type:
                # Check if Starting Condition is Time Condition
                if job_form.instance.starting_condition_type.name == "time condition":
                    
                    # Validate Starting Time Condition form
                    if starting_time_condition_form.is_valid():
                        starting_condition_form = starting_time_condition_form
                    else:
                        # Collect all errors if any form is invalid
                        context = self.get_context_data()
                        context.update(
                            {
                                "form": job_form,
                                "starting_condition_time_form": starting_time_condition_form,
                                "stopping_condition_time_form": stopping_time_condition_form,
                            }
                        ) 
                        return self.render_to_response(context)

            # Check if Stopping Condition
            if job_form.instance.stopping_condition_type:
                
                # Check if Stopping Condition is Time Condition
                if job_form.instance.stopping_condition_type.name == "time condition":
                    # Validate Stopping Time Condition form
                    if stopping_time_condition_form.is_valid():
                        stopping_condition_form = stopping_time_condition_form
                    else:
                        # Collect all errors if any form is invalid
                        context = self.get_context_data()
                        context.update(
                            {
                                "form": job_form,
                                "starting_condition_time_form": starting_time_condition_form,
                                "stopping_condition_time_form": stopping_time_condition_form,
                                "stopping_condition_threshold_form": stopping_condition_threshold_form,
                            }
                        ) 
                        return self.render_to_response(context)
                    
                # Check if Stopping Condition is Threshold Condition
                if job_form.instance.stopping_condition_type.name == "threshold condition":
                    # Validate Stopping Threshold Condition form
                    if stopping_condition_threshold_form.is_valid():
                        stopping_condition_form = stopping_condition_threshold_form
                    else:
                        # Collect all errors if any form is invalid
                        context = self.get_context_data()
                        context.update(
                            {
                                "form": job_form,
                                "starting_condition_time_form": starting_time_condition_form,
                                "stopping_condition_time_form": stopping_time_condition_form,
                                "stopping_condition_threshold_form": stopping_condition_threshold_form,
                            }
                        ) 
                        return self.render_to_response(context)
                    
            # Save the Job
            job = job_form.save(
                starting_condition_form,
                stopping_condition_form,
                created_by = request.user
            )
            
            return redirect(reverse("job_detail", args=[job.id]))
        
        # Create context
        context = self.get_context_data()
        context.update(
            {
                "form": job_form,
                "starting_condition_time_form": starting_time_condition_form,
                "stopping_condition_time_form": stopping_time_condition_form,
                "stopping_condition_threshold_form": stopping_condition_threshold_form,
            }
        )        
        return self.render_to_response(context)



###
#
#   Actions
#

JOB_LOG_TAIL_LINES = 5000


def _log_download(log_path, filename):
    """Stream a log file instead of reading it into memory."""
    if not log_path or not path.isfile(log_path):
        return None
    return FileResponse(open(log_path, 'rb'), as_attachment=True, filename=filename, content_type='text/plain')


@login_required
@require_POST
@permission_required("etl_app.can_disable_job", raise_exception=True)
def job_disable(request, id):
    """
    Disable a job (stops scheduling new tasks) and redirect to the job detail page.

    Requires login, POST and the 'etl_app.can_disable_job' permission.
    """
    job = get_object_or_404(Job, id=id)
    job.disable()
    return redirect("job_detail", id=job.id)


@login_required
@require_POST
@permission_required("etl_app.can_enable_job", raise_exception=True)
def job_enable(request, id):
    """
    Enable a job (resumes scheduling) and redirect to the job detail page.

    Requires login, POST and the 'etl_app.can_enable_job' permission.
    """
    job = get_object_or_404(Job, id=id)
    job.enable()
    return redirect("job_detail", id=job.id)


@login_required
@require_POST
@permission_required("etl_app.can_force_start_job", raise_exception=True)
def job_force_start(request, id):
    """Queue a run of the job now. Requires the 'etl_app.can_force_start_job' permission."""
    instance = get_object_or_404(Job, id=id)
    instance.force_start()
    messages.success(request, "Job queued to start.")
    return redirect("job_detail", id=instance.id)


@login_required
@require_POST
@permission_required("etl_app.can_delete_job", raise_exception=True)
def job_delete(request, id):
    """
    Delete a job (with its periodic task and conditions) and redirect to the jobs list.

    Requires login, POST and the 'etl_app.can_delete_job' permission.
    """
    instance = get_object_or_404(Job, id=id)
    instance.delete()
    return redirect("jobs")


@login_required
@require_GET
@permission_required("etl_app.can_view_job", raise_exception=True)
def job_log_download(request, id):
    job = get_object_or_404(Job, id=id)
    response = _log_download(job.log_path, f"job_{id}_log.txt")
    return response or HttpResponse('Log file not found.', status=404)


@login_required
@require_POST
@permission_required("etl_app.can_edit_job", raise_exception=True)
def job_log_clear(request, id):
    """Truncate the job's log file. Requires the 'etl_app.can_edit_job' permission."""
    job = get_object_or_404(Job, id=id)
    if job.log_path and path.isfile(job.log_path):
        open(job.log_path, 'w').close()
        messages.success(request, "Log cleared.")
    return redirect("job_detail", id=job.id)

@login_required
@require_GET
@permission_required("etl_app.can_view_job", raise_exception=True)
def job_issues_data(request, id):
    job = get_object_or_404(Job, id=id)  
    
    issues={
        "infos": [],
        "warnings": [],
        "errors": [],
    }
    
    completed_tasks = job.tasks.filter(status=Task.Status.FINISHED).order_by("-started_at")
    
    for task in completed_tasks:
        date = floor(task.started_at.timestamp() * 1000)
        
        for level in ["infos","warnings","errors"]:
            issues[level].append([date, getattr(task, level)])
    
    return JsonResponse({"issues": issues})


###
#
#   Tasks
#
##


@method_decorator(login_required, name="dispatch")
class TaskTableView(PermissionRequiredMixin, TemplateView):
    """
    A view class that displays a paginated table of tasks with filtering capabilities.
    This view requires user authentication and specific permission to view tasks.
    It extends TemplateView and implements PermissionRequiredMixin for access control.
    Attributes:
        template_name (str): Path to the template used to render the task table
        page_size (int): Default number of items per page
        permission_required (str): Permission required to access this view
        raise_exception (bool): Whether to raise exception for unauthorized access
    Methods:
        get_context_data(**kwargs): Prepares and returns the context data for template rendering
            - Initializes template layout
            - Retrieves and orders all tasks
            - Applies filtering based on request parameters
            - Implements pagination
            - Adds create task permission check
    Returns:
        dict: Context containing:
            - filter: Filtered queryset of tasks
            - page_obj: Paginator object with task records
            - can_create_task: Boolean indicating if user can create tasks
    """

    template_name = "etl_app/task/table.html"
    permission_required = "etl_app.can_view_tasks"
    page_size = 10

    def get_context_data(self, **kwargs):
        """
        Prepares and returns the context data for template rendering.
        - Initializes template layout
        - Retrieves and orders all tasks
        - Applies filtering based on request parameters
        - Implements pagination
        - Adds create task permission check

        Returns:
            dict: Context containing:
                - filter: Filtered queryset of tasks
                - page_obj: Paginator object with task records
                - can_create_task: Boolean indicating if user can create tasks
        """
        # Initialize template layout
        context = TemplateLayout.init(self, super().get_context_data(**kwargs))

        # Retrieve and order all tasks
        records = Task.objects.all().order_by('-id')
        
        # Apply filtering based on request parameters
        filter = TaskFilter(self.request.GET, queryset=records)
        filtered_records = filter.qs
        
        # Implement pagination
        paginator = Paginator(
            filtered_records, 
            self.request.GET.get("page_size", self.page_size)
        )
        page_obj = paginator.get_page(self.request.GET.get("page"))
        
        # Create context
        context.update(
            {
                "filter": filter,
                "total_count": paginator.count,
                "page_obj": page_obj,
            }
        )
        
        return context

import math
@method_decorator(login_required, name="dispatch")
class TaskDetailView(PermissionRequiredMixin,TemplateView):
    """
    A view class for displaying task details.

    This class handles the display of task-specific information and associated log files.
    Requires user authentication to access the view.

    Attributes:
        template_name (str): The template used for rendering the task detail view.
        page_size (int): Number of items to display per page.
        permission_required (str): The required permission to access this view.

    Methods:
        get_context_data(**kwargs): Prepares and returns the context data for template rendering.

    Parameters:
        kwargs["id"] (int): The ID of the task to be displayed.

    Returns:
        dict: Context dictionary containing:
            - task: Task object retrieved from database
            - log: Content of the task's log file (if exists)
            - WEBSOCKET_URL: WebSocket host configuration
            - Additional template layout context data
    """
    template_name = "etl_app/task/detail.html"
    permission_required = "etl_app.can_view_task"
    page_size = 10

    def get_context_data(self, **kwargs):
        """
        Prepares and returns the context data for template rendering.
        - Initializes template layout
        - Retrieves the task by ID
        - Reads the task's log file if it exists
        - Adds WebSocket host configuration

        Returns:
            dict: Context dictionary containing:
                - task: Task object retrieved from database
                - log: Content of the task's log file (if exists)
                - WEBSOCKET_URL: WebSocket host configuration
        """
        # Initialize template layout
        context = TemplateLayout.init(self, super().get_context_data(**kwargs))
        
        # Retrieve the task by ID
        instance = Task.objects.get(id=kwargs["id"])
        
        # Retrive te task's Issues
        issues_records = instance.issues.all()
        
        # Apply filtering based on request parameters
        issues_filter = IssueFilter(self.request.GET, queryset=issues_records)
        filtered_records = issues_filter.qs
        
        # Implement pagination
        paginator = Paginator(
            filtered_records, 
            self.request.GET.get("page_size", self.page_size)
        )
        issues_page_obj = paginator.get_page(self.request.GET.get("page"))

        # Read the task's log file if it exists
        # Read the task's log file with pagination
        log_path = instance.log_path
        if log_path and path.isfile(log_path):

            # Count total lines (cached or per request)
            total_lines = count_lines(log_path)

            # Pagination variables for logs
            log_page_size = 5000
            current_page = int(self.request.GET.get("log_page", 1))

            # Calculate offsets
            offset_from_end = (current_page - 1) * log_page_size

            # Extract only needed lines
            log_content = tail_colored_log(
                filepath=log_path,
                offset=offset_from_end,
                limit=log_page_size
            )

            # Add color coding
            context["log"] = log_content #mark_safe(log_content)

            # Add pagination info to context
            context["log_page"] = current_page
            context["log_total_pages"] = math.ceil(total_lines / log_page_size)
                
        # Create context
        context.update(
            {
                "WEBSOCKET_URL": WEBSOCKET_URL,
                "instance": instance,
                "filter": issues_filter,
                "total_count": paginator.count,
                "page_obj": issues_page_obj,
            }
        )
        return context


@method_decorator(login_required, name="dispatch")
class TaskCreateView(PermissionRequiredMixin, TemplateView):
    """
    Class-based view for creating a new task.

    This view requires users to be authenticated and have the 'etl_app.can_create_task' permission.
    It renders a form for task creation and handles both GET and POST requests.

    Attributes:
        template_name (str): Path to the template used for rendering the task creation form.
        permission_required (str): Permission required to access this view.

    Methods:
        get_context_data(**kwargs): Adds form and layout context to template context.
        post(request, *args, **kwargs): Handles form submission, saves task if valid, 
            and redirects to task detail view.

    Returns:
        GET: Rendered template with task creation form
        POST: Redirects to task detail view on success, or re-renders form with errors
    """

    template_name = "etl_app/task/create.html"
    permission_required = "etl_app.can_create_task"

    def get_context_data(self, **kwargs):
        # A function to init the global layout. It is defined in web_project/__init__.py file
        context = TemplateLayout.init(self, super().get_context_data(**kwargs))
        context["form"] = TaskForm()

        return context

    def post(self, request, *args, **kwargs):

        form = TaskForm(request.POST)

        if form.is_valid():
            instance = form.save()
            return redirect(reverse("task_detail", args=[instance.id]))

        # Use get_context_data to include layout_path and other context variables
        context = self.get_context_data(**kwargs)
        context["form"] = form

        return render(request, self.template_name, context)


@method_decorator(login_required, name="dispatch")
class TaskEditView(PermissionRequiredMixin, TemplateView):
    """
    View for editing a user.

    Inherits from:
        PermissionRequiredMixin: Ensures the user has the required permissions.
        TemplateView: Renders a template.

    Attributes:
        template_name (str): The path to the template used for rendering the view.
        permission_required (str): The permission required to access this view.
        form_class (UserEditForm): The form class used for editing the user.

    Methods:
        get_object(): Retrieves the User object or raises a 404 error.
        get_context_data(**kwargs): Adds the UserEditForm to the context.
        post(request, *args, **kwargs): Handles form submission for editing a user.


        Returns:
            User: The user object retrieved by ID.


        Args:
            **kwargs: Additional context data.

        Returns:
            dict: The context data including the form.


        Args:
            request (HttpRequest): The HTTP request object.
            *args: Additional positional arguments.
            **kwargs: Additional keyword arguments.

        Returns:
            HttpResponse: The HTTP response object.
    """
    template_name = 'etl_app/task/edit.html'
    permission_required = "etl_app.can_edit_task"
    form_class = TaskForm
    
    def get_context_data(self, **kwargs):

        # Initialize template layout
        context = TemplateLayout.init(self, super().get_context_data(**kwargs))
        
        return context

    def get(self, request, *args, **kwargs):
        
        # Obtain the context
        context = self.get_context_data(**kwargs)
        
        # Retrieve Instances
        instance = Task.objects.get(id=kwargs["id"])
        
        form = self.form_class(instance=instance)
        
        print(form.fields['properties'].initial)
        
        # Create context
        context.update({
            "form": form
        })
        
        return self.render_to_response(context)

    def post(self, request, *args, **kwargs):
        """
        Handle form submission for editing a user.
        """
        
        # Retrieve Instances
        instance = Task.objects.get(id=kwargs["id"])
        
        # Create task form        
        task_form = self.form_class(request.POST, instance=instance)

        # Validate Job form
        if task_form.is_valid():
            task_form.save()
            return redirect(reverse("task_detail", args=[instance.id]))

        # Create context
        context = self.get_context_data()
        context.update(
            {
                "form": task_form
            }
        )  
        return self.render_to_response(context)

###
#
#   Actions
#



@login_required
@require_POST
@permission_required("etl_app.can_restart_task", raise_exception=True)
def task_restart(request, id):
    """Restart a task and redirect to its detail page. Requires 'etl_app.can_restart_task'."""
    instance = get_object_or_404(Task, id=id)
    instance.restart()
    return redirect(reverse("task_detail", args=[instance.id]))


@login_required
@require_POST
@permission_required("etl_app.can_cancel_task", raise_exception=True)
def task_cancel(request, id):
    """Cancel a task and redirect to its detail page. Requires 'etl_app.can_cancel_task'."""
    instance = get_object_or_404(Task, id=id)
    instance.cancel()
    return redirect(reverse("task_detail", args=[instance.id]))


@login_required
@require_POST
@permission_required("etl_app.can_delete_task", raise_exception=True)
def task_delete(request, id):
    """Delete a task and go back to its job (or the task list). Requires 'etl_app.can_delete_task'."""
    instance = get_object_or_404(Task, id=id)
    job_id = instance.parent_job_id
    instance.delete()
    if job_id:
        return redirect("job_detail", id=job_id)
    return redirect("tasks")


@login_required
@require_POST
@permission_required("etl_app.can_pause_task", raise_exception=True)
def task_pause(request, id):
    instance = get_object_or_404(Task, id=id)
    instance.pause()
    return redirect(reverse("task_detail", args=[instance.id]))


@login_required
@require_POST
@permission_required("etl_app.can_resume_task", raise_exception=True)
def task_resume(request, id):
    instance = get_object_or_404(Task, id=id)
    instance.resume()
    return redirect(reverse("task_detail", args=[instance.id]))


def _task_file_download(request, task, file_path, filename, missing_message):
    if task.status in [Task.Status.RUNNING, Task.Status.WAITING]:
        messages.error(request, 'Task is still running. Please wait until it finishes.')
        return redirect("task_detail", id=task.id)

    response = _log_download(file_path, filename)
    if response is None:
        messages.error(request, missing_message)
        return redirect("task_detail", id=task.id)
    return response


@login_required
@require_GET
@permission_required("etl_app.can_view_task", raise_exception=True)
def download_log(request, id):
    task = get_object_or_404(Task, id=id)
    return _task_file_download(request, task, task.log_path, f"task_{id}_log.txt", 'Log file not found.')


@login_required
@require_POST
@permission_required("etl_app.can_edit_task", raise_exception=True)
def task_log_clear(request, id):
    """Truncate a finished task's log file. Requires 'etl_app.can_edit_task'."""
    task = get_object_or_404(Task, id=id)
    if task.status in [Task.Status.RUNNING, Task.Status.WAITING]:
        messages.error(request, 'Task is still running. Please wait until it finishes.')
    elif task.log_path and path.isfile(task.log_path):
        open(task.log_path, 'w').close()
        messages.success(request, "Log cleared.")
    return redirect("task_detail", id=task.id)


@login_required
@require_GET
@permission_required("etl_app.can_view_task", raise_exception=True)
def download_db(request, id):
    task = get_object_or_404(Task, id=id)
    return _task_file_download(request, task, task.sql_path, f"task_{id}_db.sql", 'Database file not found.')
