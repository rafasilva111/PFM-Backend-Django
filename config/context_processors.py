from django.conf import settings


def my_setting(request):
    """Expose only the individual settings templates actually need (never the whole module)."""
    return {
        'WEBSOCKET_URL': settings.WEBSOCKET_URL,
    }


# Add the 'ENVIRONMENT' setting to the template context
def environment(request):
    return {'ENVIRONMENT': settings.ENVIRONMENT}
