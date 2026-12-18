# === Imports ===
from django.conf import settings
from django.db import models, transaction

# === Custom Functions and Constants ===
from apps.common.models import BaseModel

class Tag(BaseModel):
    # General
    text = models.CharField(max_length=255, unique=True)
    
    def __str__(self):
        return self.text

class Ingredient(BaseModel):
    # General
    title = models.CharField(max_length=255, default="")
    brand = models.CharField(max_length=255, default="")
    description = models.TextField(default="", blank=True)
    company = models.CharField(max_length=255)
    category = models.JSONField(default=None, null=True, blank=True)
    source_link = models.CharField(max_length=500, default="", blank=True)

    # Size and Price
    old_size = models.CharField(max_length=255)
    size = models.CharField(max_length=255, null=True, blank=True)
    
    class SizeType(models.TextChoices):
        PACKAGE = "P","Package"
        BULK = "B","Bulk"
        
    size_type = models.CharField(max_length=255, choices=SizeType.choices, null=True, blank=True)

    portions = models.FloatField(null=True, blank=True)
    portion_size = models.FloatField(null=True, blank=True)
    portion_unit = models.CharField(max_length=50, null=True, blank=True)  # "gr", "ml", ...
    portion_price = models.FloatField(null=True, blank=True)

    bulk_price = models.CharField(max_length=255, null=True, blank=True)
    bulk_unit = models.CharField(max_length=255, null=True, blank=True)
    minimum_size_for_bulk = models.CharField(max_length=255, null=True, blank=True)  # "300 gr", ...

    # About the Product
    about_the_product = models.TextField(null=True, blank=True)

    # Characteristics
    caracteristics = models.TextField(null=True, blank=True)

    # Other Information
    other_information = models.TextField(null=True, blank=True)

    # Nutritional Information
    nutrition_information = models.TextField(null=True, blank=True)

    # Legal Info
    legal_info = models.TextField(null=True, blank=True)
    
    # Tags
    tags = models.ManyToManyField(
        Tag,
        related_name="ingredients",
        blank=True
    )

    # True while every audit log of this ingredient is accepted
    verified = models.BooleanField(default=False)

    def __str__(self):
        return self.title


class Image(BaseModel):
    # General
    path = models.CharField(max_length=500, unique=True)
    ingredient = models.ForeignKey(
        Ingredient,
        related_name="images",
        null=True,
        blank=True,
        on_delete=models.CASCADE
    )

    def __str__(self):
        return self.path


class IngredientAuditLogStatusHistory(models.Model):
    """Who accepted or reviewed an IngredientAuditLog (or undid it), and when."""
    audit_log = models.ForeignKey('IngredientAuditLog', on_delete=models.CASCADE, related_name='status_history')

    class Status(models.TextChoices):
        Accepted = 'ACCEPTED', 'Accepted'
        Unaccepted = 'UNACCEPTED', 'Unaccepted'
        Reviewed = 'REVIEWED', 'Reviewed'
        Unreviewed = 'UNREVIEWED', 'Unreviewed'

    status = models.CharField(max_length=20, choices=Status.choices)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='ingredient_status_changes')
    changed_at = models.DateTimeField(auto_now_add=True)


class IngredientAuditLog(BaseModel):
    """A change the ETL made to an Ingredient, for staff to accept (see RecipeAuditLog)."""
    ingredient = models.ForeignKey(Ingredient, on_delete=models.CASCADE, related_name='audit_logs')
    task = models.ForeignKey('etl_app.Task', on_delete=models.CASCADE, related_name='ingredient_audit_logs')

    description = models.CharField(max_length=255)
    field = models.CharField(max_length=100, null=True)
    old_value = models.TextField(null=True, blank=True)
    new_value = models.TextField(null=True, blank=True)

    reviewed = models.BooleanField(default=False)
    accepted = models.BooleanField(default=False)

    class Type(models.TextChoices):
        Create = 'Create', 'Create'
        Update = 'Update', 'Update'
        Delete = 'Delete', 'Delete'

    type = models.CharField(max_length=20, choices=Type.choices)

    class SubType(models.TextChoices):
        Create = 'Create', 'Create'
        Update = 'Update', 'Update'
        Delete = 'Delete', 'Delete'
        NONE = 'None', 'None'

    sub_type = models.CharField(max_length=20, choices=SubType.choices, default=SubType.NONE)

    def __str__(self):
        return self.description

    def _set_status(self, changed_by, **flags):
        """Change reviewed/accepted, record who did it, and refresh ingredient.verified."""
        Status = IngredientAuditLogStatusHistory.Status
        statuses = {
            'reviewed': (Status.Unreviewed, Status.Reviewed),
            'accepted': (Status.Unaccepted, Status.Accepted),
        }
        with transaction.atomic():
            for name, value in flags.items():
                if getattr(self, name) != value:
                    setattr(self, name, value)
                    self.status_history.create(status=statuses[name][value], changed_by=changed_by)
            self.save()
            self.ingredient.verified = not self.ingredient.audit_logs.filter(accepted=False).exists()
            self.ingredient.save(update_fields=['verified', 'updated_at'])

    def accept(self, changed_by):
        self._set_status(changed_by, reviewed=True, accepted=True)

    def unaccept(self, changed_by):
        self._set_status(changed_by, reviewed=False, accepted=False)

    def review(self, changed_by):
        self._set_status(changed_by, reviewed=True)

    def unreview(self, changed_by):
        self._set_status(changed_by, reviewed=False)
