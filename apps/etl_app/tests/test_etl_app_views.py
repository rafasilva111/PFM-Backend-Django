
###
#       General imports
##


##
#   Default
#

from django.urls import reverse
##
#   Extras
#



###
#       App specific imports
##


##
#   Models
#
from apps.common.tests.models import _BaseViewTestCase


##
#   Serializers
#


##
#   Forms
#


##
#   Functions
#

from apps.common.tests.functions import print_prologue


##
#   Contants
#


###
#
#       Task Views 
#   
##


class TaskTableViewTestCase(_BaseViewTestCase):
    
    def setUp(self):
        """Set up a user for testing."""

        super().setUp()
        self.url = reverse('tasks')
        self.template_name = 'etl_app/task/table.html'     
        

    ##
    #   Testing View permissions
    #
    
    def _task_perms(self, user):
        return {code: user.has_perm(f"etl_app.{code}") for code in
                ("can_create_task", "can_edit_task", "can_view_task", "can_delete_task")}

    def test_view_permissions_for_normal_user(self):
        """Normal (mobile) accounts cannot use the dashboard at all."""
        print_prologue()
        self.client.force_login(self.normal_user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 403)

    def test_view_permissions_for_staff_user(self):
        """App staff can view tasks but not create, edit or delete them."""
        print_prologue()
        self.client.force_login(self.app_staff_user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, self.template_name)
        self.assertEqual(self._task_perms(self.app_staff_user), {
            "can_create_task": False, "can_edit_task": False, "can_view_task": True, "can_delete_task": False,
        })
        self.assertNotContains(response, f'href="{reverse("task_create")}"')

    def test_view_permissions_for_super_user(self):
        """App admins (superusers) can view, create, edit and delete tasks."""
        print_prologue()
        self.client.force_login(self.app_admin_user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, self.template_name)
        self.assertTrue(all(self._task_perms(self.app_admin_user).values()))

    ##
    #   Testing View pagination
    #
    
    def test_pagination(self):
        """Test that pagination returns the correct page of results."""
        from apps.etl_app.models import Task
        print_prologue()
        
        # Log in as the normal user
        self.client.force_login(self.app_admin_user)
        
        # Create 25 tasks
        for i in range(25):
            Task.objects.create(type = Task.TaskType.EMPTY, company=self.company)   

        # Use the Django test client to hit the URL
        response = self.client.get(self.url, {'page': 2, 'page_size': 5})
        
        # Assertions
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, self.template_name)
        
        self.assertEqual(len(response.context['page_obj']), 5)
        
        print("\n")
        

