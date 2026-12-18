"""
Image handling shared by every scraper and loader: download a source image to the
ETL images folder, and push a downloaded image to the company's storage bucket.
"""

import os
import threading
import traceback

from apps.etl_app.etl.common.http import http_get

BROWSER_HEADERS = {"User-Agent": "Mozilla/5.0"}


def download_image(logger, task, url, dest_path, headers=None):
    """
    Downloads ``url`` to ``dest_path``. Returns True on success; on failure records a
    task warning and returns False (a missing image never aborts a scrape).
    """
    try:
        response = http_get(url, headers=headers or BROWSER_HEADERS)
        if response.status_code != 200:
            task.increment_warnings(
                logger=logger,
                message=f"[Thread {threading.current_thread().name}] Failed to download image from {url}: "
                        f"server responded with status code {response.status_code}",
            )
            return False
        os.makedirs(os.path.dirname(dest_path) or ".", exist_ok=True)
        with open(dest_path, "wb") as f:
            f.write(response.content)
        if os.name != "nt":
            os.chmod(dest_path, 0o644)
        return True
    except Exception:
        task.increment_warnings(
            logger=logger,
            message=f"[Thread {threading.current_thread().name}] Error downloading image from {url}",
            stack_trace=traceback.format_exc(),
        )
        return False


def storage_path(company_name, kind, local_path):
    """Bucket path for a downloaded image: ``<company bucket><company>/<kind>/<file name>``."""
    from apps.common.constants import FIREBASE_STORAGE_COMPANY_BUCKET
    from apps.common.functions import lower_and_underscore

    return f"{FIREBASE_STORAGE_COMPANY_BUCKET}{lower_and_underscore(company_name)}/{kind}/{os.path.basename(local_path)}"


def upload_image(logger, task, local_path, destination):
    """
    Uploads a downloaded image to the storage bucket. Returns True on success; a
    missing file or upload error is recorded as a task error and returns False.
    """
    from apps.common.functions import send_image_to_firebase

    try:
        with open(local_path, "rb") as f:
            send_image_to_firebase(f.read(), destination)
        return True
    except FileNotFoundError:
        task.increment_errors(logger, f"Image file not found: {local_path}", stack_trace=traceback.format_exc())
    except Exception:
        task.increment_errors(logger, f"Failed to upload image {local_path}", stack_trace=traceback.format_exc())
    return False
