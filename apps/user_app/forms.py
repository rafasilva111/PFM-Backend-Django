###
#       General imports
##

## 
#   Default
##


##
#   Django
##
from django import forms
from django.core.exceptions import ValidationError
from django.contrib.auth.forms import UserCreationForm, PasswordResetForm,SetPasswordForm,  password_validation
from django.conf import settings
from apps.common.models import  ProcessType
## 
#   Api Swagger
##


## 
#   Extras
##


###
#       App specific imports
##

##
#   Models
#
from django.contrib.auth.models import Group
from apps.user_app.models import User, Invitation, Company

##
#   Contants
#

from django_recaptcha.fields import ReCaptchaField
from django_recaptcha.widgets import ReCaptchaV2Checkbox


import logging
logger = logging.getLogger(__name__)

###
#
#       Auth Forms 
#   
##
class LoginForm(forms.Form):
    email = forms.EmailField(label='Email', widget=forms.TextInput(attrs={
        'placeholder': 'Enter your email or username',
        'class': 'form-control',
        'autocomplete': 'email'
    }))
    password = forms.CharField(
        label='Password',
        widget=forms.PasswordInput(attrs={
            'placeholder': '********************',
            'class': 'form-control',
            'autocomplete': 'current-password',
        })
    )
    remember_me = forms.BooleanField(label='Remember Me', required=False, widget=forms.CheckboxInput(attrs={
        'class': 'form-check-input'
    }))
    captcha = ReCaptchaField(widget=ReCaptchaV2Checkbox)
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        
        " In Debug mode, we will skip the captcha field "
        if settings.DEBUG:
            self.fields['captcha'] = forms.CharField(required=False, widget=forms.HiddenInput())
    
class ResetForm(PasswordResetForm):
    email = forms.EmailField(widget=forms.EmailInput(attrs={
        'class': 'form-control',
        'placeholder': 'Enter your email',
    }), label="Email Address")

class SetPasswordForm(SetPasswordForm):
    """A custom form for password reset confirmation."""
    
    new_password1 = forms.CharField(
        label="New password",
        widget=forms.PasswordInput(attrs={'class': 'form-control',"autocomplete": "new-password"}),
        strip=False,
        help_text=password_validation.password_validators_help_text_html(),
    )
    new_password2 = forms.CharField(
        label="Confirm new password",
        strip=False,
        widget=forms.PasswordInput(attrs={'class': 'form-control',"autocomplete": "new-password"}),
    )
    
    class Meta:
        fields = ('new_password1', 'new_password2')

    
    def clean_confirm_password(self):
        """Ensure that the two password fields match."""
        password = self.cleaned_data.get('new_password1')
        confirm_password = self.cleaned_data.get('confirm_password')

        if password and confirm_password and password != confirm_password:
            raise forms.ValidationError(("The two password fields didn’t match."))
        
        return confirm_password

##
#     Invitation Forms
#
    
class InvitationForm(forms.ModelForm):
    
    invited = forms.EmailField(
        label='Email:',
        widget=forms.TextInput(attrs={'class': 'form-control', 'value': '', 'placeholder': 'Enter the invited email'})  # Specify widget here
    )
    
    group = forms.ModelChoiceField(
        label='Group:',
        queryset=Group.objects.all(),
        widget=forms.Select(attrs={'class': 'form-select form-select-lg'})
    )
    
    company = forms.ModelChoiceField(
        queryset=Company.objects.all(),
        label='Company:',
        required=False,
        disabled=True,
        widget=forms.Select(attrs={'class': 'form-select form-select-lg'}),
    )

    
    class Meta:
        model = Invitation
        fields = ['company','invited','group']
        
        
    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)
        
        " Initialize the form with the user and company if provided "

            
        " Invited Field"
        self.fields['company'].initial = user.company
        self.fields['company'].disabled = True

        
        " Group field "
        if user.type == user.UserType.APP_ADMIN:
            # Example: Only groups the user belongs to
            self.fields['group'].queryset = Group.objects.filter(name__in=[
                User.UserType.COMPANY_STAFF, User.UserType.COMPANY_ADMIN, User.UserType.APP_STAFF, User.UserType.APP_ADMIN
            ])
            
        elif user.type == user.UserType.COMPANY_ADMIN:
            # Example: Only groups the user belongs to
            self.fields['group'].queryset = Group.objects.filter(name__in=[User.UserType.COMPANY_STAFF, User.UserType.COMPANY_ADMIN])
            
            
            
            
    def clean(self):
        cleaned_data = super().clean()
        
        " Validate email format and uniqueness "
        if User.objects.filter(email=self.cleaned_data['invited']).exists():
            self.add_error('invited', f"This email address ({self.cleaned_data['invited']}) is already in use.")
        
        if Invitation.objects.filter(invited=self.cleaned_data['invited']).exists():
            self.add_error(
                'invited',
                f"This email address ({self.cleaned_data['invited']}) has already been invited. \
                Please ask the recipient to check their inbox or spam folder for the invitation email. \
                If you need to resend the invitation, please do so from the invitation management page."
            )
        
        return cleaned_data
    
    def save(self, user):
        
        instance = super().save(False)
        instance.inviter = user
        instance.company = user.company
        instance.save()
        
        return instance


class InvitationEditForm(forms.ModelForm):
    
    invited = forms.EmailField(
        label='Email:',
        widget=forms.TextInput(attrs={'class': 'form-control', 'value': '', 'placeholder': 'Enter the invited email'})  # Specify widget here
    )
    
    group = forms.ModelChoiceField(
        label='Group:',
        queryset=Group.objects.all(),
        widget=forms.Select(attrs={'class': 'form-select form-select-lg'})
    )
    
    company = forms.ModelChoiceField(
        queryset=Company.objects.all(),
        label='Company:',
        required=False,
        widget=forms.Select(attrs={'class': 'form-select form-select-lg'}),
    )

    
    class Meta:
        model = Invitation
        fields = ['company','invited','group']
        
        
    def __init__(self, user, create= False, *args, **kwargs):
        super().__init__(*args, **kwargs)
        
        " Group field "
        if user.type == user.UserType.APP_ADMIN:
            # Example: Only groups the user belongs to
            self.fields['group'].queryset = Group.objects.filter(name__in=[
                User.UserType.COMPANY_STAFF, User.UserType.COMPANY_ADMIN, User.UserType.APP_STAFF, User.UserType.APP_ADMIN
            ])
            
        elif user.type == user.UserType.COMPANY_ADMIN:
            # Example: Only groups the user belongs to
            self.fields['group'].queryset = Group.objects.filter(name__in=[User.UserType.COMPANY_STAFF, User.UserType.COMPANY_ADMIN])
            
        
        " Invited Field"
        self.fields['invited'].disabled = True
            
            
    def clean(self):
        cleaned_data = super().clean()
        
        
        return cleaned_data
    
    def save(self):
        
        instance = super().save(False)
        instance.save()
        
        return instance

class UserRegisterByInviteForm(UserCreationForm):

    company = forms.ModelChoiceField(
        queryset=Company.objects.all(),
        label='Company:',
        required=False,
        widget=forms.Select(attrs={'class': 'form-select form-select-lg'}),
        help_text='Select the company you are registering for.'
    )
    
    name = forms.CharField(
        label="Name:",
        widget=forms.TextInput(
            attrs={
                "placeholder": "Name",
                "class": "form-control"
            }
        ))
    
    email = forms.CharField(
        label="Email:",
        widget=forms.EmailInput(
            attrs={
                "class": "form-control",
                "readonly": "readonly"
            }
        ))
    
    password1 = forms.CharField(
        label="Password:",
        widget=forms.PasswordInput(
            attrs={
                "placeholder": "Password",
                "class": "form-control"
            }
        ))
    
    password2= forms.CharField(
        label="Confirm Password:",
        widget=forms.PasswordInput(
            attrs={
                "placeholder": "Confirm Password",
                "class": "form-control"
            }
        ))
    
    terms_and_conditions = forms.BooleanField(
        label="I agree to the terms and conditions",
        required=True,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'})
    )
    
    class Meta:
        model = User
        fields = ['company', 'name','password1', 'password2', 'email']

    def __init__(self, token, *args, **kwargs):
        super().__init__(*args, **kwargs)

        try:
            invitation = Invitation.objects.get(token=token)
            company = invitation.company
            email = invitation.invited
        except Invitation.DoesNotExist:
            raise ValidationError("The invitation link is invalid or has expired. Please request a new invitation or contact support for assistance.")
        

        user = User.objects.filter(email=invitation.invited).first()
            
        if user:
            raise ValidationError(f"An account with the email address {email} already exists. Please sign in or use the password reset option if you forgot your password.")
        
        " Company Field"
        self.fields['company'].initial = company
        self.fields['company'].disabled = True

        " Email Field"
        self.fields['email'].initial = email
        self.fields['email'].disabled = True
    
    def clean(self):
        cleaned_data = super().clean()

        " Validate email format and uniqueness "
        if User.objects.filter(email=self.cleaned_data['email']).exists():
            self.add_error('email', f"This email address ({self.cleaned_data['email']}) is already in use. Please sign in instead.")

        if not self.cleaned_data.get('terms_and_conditions'):
            self.add_error('terms_and_conditions', "You must agree to the terms and conditions to register.")
        
        return cleaned_data
    
    def save(self, commit=True):
        instance = super().save(commit=False)
        
        " Delete the invitation after successful registration "
        try:
            invitation = Invitation.objects.get(token=instance.email)
            invitation.delete()
        except Invitation.DoesNotExist:
            logger.error(f"Invitation with token {instance.email} does not exist. It might have already been deleted or is invalid.")


##
#   User Forms
#

class UserEditForm(forms.ModelForm):

    class Meta:
        model = User
        fields = ['name', 'email','sex', 'type']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'email': forms.EmailInput(attrs={'class': 'form-control'}),
            'sex': forms.Select(choices=User.SexType.choices, attrs={'class': 'form-control'}),
            'type': forms.Select(choices=User.UserType.choices, attrs={'class': 'form-control'}),
        }

    def __init__(self, *args, **kwargs):
        user = kwargs.pop('user', None)  # Pass the user object to the form
        
        if user is None:
            raise ValueError("User must not be None")
        
        super(UserEditForm, self).__init__(*args, **kwargs)

        # Remember the stored type: ModelForm validation updates self.instance in place.
        self._original_type = self.instance.type

        # Edit Permissions: only superusers and application admins may change a
        # user's email or account type. Disabled fields are ignored on POST, so
        # this is enforced server-side, not just in the browser.
        if not (user.is_superuser or user.type == User.UserType.APP_ADMIN):
            for field in ('email', 'type'):
                if field in self.fields:
                    self.fields[field].disabled = True

    def save(self, commit=True):
        instance = super(UserEditForm, self).save(commit=False)
        type_changed = self._original_type != instance.type

        if type_changed:
            # Staff-type accounts get Django's is_staff flag; others lose it.
            instance.is_staff = instance.type in (User.UserType.APP_STAFF, User.UserType.APP_ADMIN)

        if commit:
            instance.save()
            if type_changed:
                # Each user type has a permission group of the same name (create_groups).
                instance.groups.clear()
                group = Group.objects.filter(name=instance.type).first()
                if group:
                    instance.groups.add(group)
        return instance


##
#   Company Forms
#
class CompanyForm(forms.ModelForm):
    name = forms.CharField(
        widget=forms.TextInput(attrs={
            'placeholder': 'Company Name',
            'class': 'form-control'
        })
    )
    processes = forms.MultipleChoiceField(
        choices=ProcessType.choices,
        widget=forms.CheckboxSelectMultiple(attrs={'class': 'form-check-input'}),
        required=False,
        label='Processes:'
    )
    
    processes.widget.template_name = 'widgets/checkbox_select.html'

    class Meta:
        model = Company
        fields = ['name', 'processes']
