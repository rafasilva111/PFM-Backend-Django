from django.contrib import admin
from .models import Image, Ingredient, IngredientAuditLog, Tag


# ---------------------------------------
# IMAGE INLINE (for Ingredient admin)
# ---------------------------------------
class ImageInline(admin.TabularInline):
    model = Image
    extra = 1
    fields = ("path",)
    readonly_fields = ()


# ---------------------------------------
# INGREDIENT ADMIN
# ---------------------------------------
@admin.register(Ingredient)
class IngredientAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "title",
        "brand",
        "company",
        "size",
        "bulk_price",
        "size_type",
        "verified",
    )
    readonly_fields = ("verified",)  # follows the audit logs
    list_filter = ("brand", "company", "size_type", "verified")
    search_fields = ("title", "brand", "company", "description")
    inlines = [ImageInline]

    filter_horizontal = ("tags",)   # ManyToMany

    fieldsets = (
        ("General", {
            "fields": (
                "title",
                "brand",
                "description",
                "company",
                "category",
                "source_link",
                "verified",
            )
        }),
        ("Size & Pricing", {
            "fields": (
                "old_size",
                "size",
                "portions",
                "portion_size",
                "portion_unit",
                "portion_price",
                "bulk_price",
                "bulk_unit",
                "size_type",
                "minimum_size_for_bulk",
            )
        }),
        ("Product Details", {
            "fields": (
                "about_the_product",
                "caracteristics",
                "other_information",
                "nutrition_information",
                "legal_info",
            )
        }),
        ("Tags", {
            "fields": ("tags",)
        })
    )


# ---------------------------------------
# IMAGE ADMIN
# ---------------------------------------
@admin.register(Image)
class ImageAdmin(admin.ModelAdmin):
    list_display = ("id", "path", "ingredient")
    search_fields = ("path",)
    list_filter = ("ingredient",)


# ---------------------------------------
# TAG ADMIN
# ---------------------------------------
@admin.register(Tag)
class TagAdmin(admin.ModelAdmin):
    list_display = ("id", "text", )
    search_fields = ("text",)


# ---------------------------------------
# AUDIT LOG ADMIN
# ---------------------------------------
@admin.register(IngredientAuditLog)
class IngredientAuditLogAdmin(admin.ModelAdmin):
    list_display = ("id", "ingredient", "type", "sub_type", "field", "task", "reviewed", "accepted")
    list_filter = ("type", "reviewed", "accepted")
    list_select_related = ("ingredient", "task")
    search_fields = ("ingredient__title", "field")
    actions = ("accept", "unaccept", "review", "unreview")

    def has_add_permission(self, request):
        return False  # written by the ETL

    def has_change_permission(self, request, obj=None):
        # Entries are read-only; the actions need the change permission.
        return obj is None and super().has_change_permission(request)

    @admin.action(description="Accept", permissions=["change"])
    def accept(self, request, queryset):
        self._apply(request, queryset, "accept")

    @admin.action(description="Unaccept", permissions=["change"])
    def unaccept(self, request, queryset):
        self._apply(request, queryset, "unaccept")

    @admin.action(description="Mark as reviewed", permissions=["change"])
    def review(self, request, queryset):
        self._apply(request, queryset, "review")

    @admin.action(description="Mark as not reviewed", permissions=["change"])
    def unreview(self, request, queryset):
        self._apply(request, queryset, "unreview")

    def _apply(self, request, queryset, action):
        for audit_log in queryset.select_related("ingredient"):
            getattr(audit_log, action)(changed_by=request.user)
