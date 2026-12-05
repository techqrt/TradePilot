import secrets
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from tradepilot_apps.companies.models import Company
from tradepilot_apps.companies.services.sample_data import ADMIN, MANAGER, SALES, SampleData

SAMPLE_DATABASE = "sample.sqlite3"


class Command(BaseCommand):
    help = (
        "Fill the separate sample database (sample.sqlite3) with made-up records for developing screens. Refuses to run "
        "unless DEBUG is on and that file is the database; use scripts/sample.sh. Delete the file to remove everything."
    )

    def handle(self, *args, **options) -> None:
        name = str(connection.settings_dict["NAME"])
        if not settings.DEBUG:
            raise CommandError("Sample data is only for development: DEBUG must be on")
        if connection.vendor != "sqlite" or Path(name).name != SAMPLE_DATABASE:
            raise CommandError(f"Sample data only goes into {SAMPLE_DATABASE}; run scripts/sample.sh")
        if get_user_model().objects.filter(email=ADMIN).exists():
            self.stdout.write(f"Sample data is already there; nothing changed. Delete {SAMPLE_DATABASE} to start again.")
            return
        if get_user_model().objects.exists() or Company.objects.exists():
            raise CommandError("This database already holds other records; sample data only goes into an empty one")
        passwords = {email: secrets.token_urlsafe(12) for email in (ADMIN, MANAGER, SALES)}
        made = SampleData.seed(passwords)
        self.stdout.write(f"Sample data made: {made['companies']} companies, {made['users']} users.")
        self.stdout.write("Sign in with (shown only now):")
        for email, password in passwords.items():
            self.stdout.write(f"  {email}  {password}")
