import os

from django.core.exceptions import ValidationError

from tradepilot.config import configurations

# ASSUMPTION: the brief lists input kinds (business card image, PDF, email and chat threads, CSV/XLSX import)
# but no file types. Extend this list deliberately when a new kind is agreed.
ALLOWED_EXTENSIONS = (".pdf", ".png", ".jpg", ".jpeg", ".csv", ".xlsx", ".txt")


def validate_upload(file) -> None:
    """Allow-listed extension and a size cap from config (UPLOAD_MAX_MB). Content-type sniffing is not done
    yet: it needs a library, which has to be agreed first."""
    extension = os.path.splitext(file.name or "")[1].lower()
    if extension not in ALLOWED_EXTENSIONS:
        raise ValidationError(f"File type '{extension or 'none'}' is not allowed. Allowed: {', '.join(ALLOWED_EXTENSIONS)}")
    if file.size > configurations.upload_max_mb * 1024 * 1024:
        raise ValidationError(f"The file is larger than {configurations.upload_max_mb} MB")
