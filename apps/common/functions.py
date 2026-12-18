import threading

from django.conf import settings

_firebase_lock = threading.Lock()


def get_bucket():
    """
    Return the Firebase Storage bucket, initializing the Firebase Admin SDK on
    first use. Importing the project (management commands, tests, CI) never needs
    the service-account file; only code that actually talks to Firebase does.
    """
    import firebase_admin
    from firebase_admin import credentials, storage

    with _firebase_lock:
        if not firebase_admin._apps:
            cred = credentials.Certificate(settings.FIREBASE_CREDENTIALS_PATH)
            firebase_admin.initialize_app(cred, {"storageBucket": settings.FIREBASE_STORAGE_BUCKET})
    return storage.bucket()


def send_image_to_firebase(image_content, image_destination):
    """Upload raw JPEG bytes to ``image_destination`` in the Firebase bucket."""
    blob = get_bucket().blob(image_destination)
    blob.upload_from_string(image_content, content_type='image/jpeg')


def lower_and_underscore(text):
    return text.lower().replace(' ', '_')


SIGNED_URL_LIFETIME_SECONDS = 7 * 24 * 3600  # v4 signed URLs allow at most 7 days
SIGNED_URL_CACHE_SECONDS = 6 * 24 * 3600  # reuse a URL while it has >= 1 day left


def signed_image_url(image_path):
    """
    Return a time-limited, per-object signed URL for an image in Firebase Storage.

    Replaces the old scheme that appended one global download token to every
    image URL. The URL is cached so clients see a stable URL (and can cache the
    image) for several days. Signing happens locally with the service-account key.
    Returns None if the image can't be signed (e.g. credentials missing).
    """
    import logging
    from datetime import timedelta
    from django.core.cache import cache

    if not image_path:
        return None

    cache_key = f"signed-image-url:{image_path}"
    url = cache.get(cache_key)
    if url:
        return url
    try:
        url = get_bucket().blob(image_path).generate_signed_url(
            version="v4", expiration=timedelta(seconds=SIGNED_URL_LIFETIME_SECONDS), method="GET"
        )
    except Exception:
        logging.getLogger(__name__).exception("Could not sign image URL for %s", image_path)
        return None
    cache.set(cache_key, url, SIGNED_URL_CACHE_SECONDS)
    return url
