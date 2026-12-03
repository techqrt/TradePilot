from django.core.management.base import BaseCommand, CommandError

from tradepilot_apps.accounts.models import User
from tradepilot_apps.common.exceptions import AppError
from tradepilot_apps.evidence.services import erasure


class Command(BaseCommand):
    help = (
        "Erase a named person from every company. Without --confirm it only shows what would be removed. It cannot be undone, and it "
        "does not reach backups, log files, uploaded files or a provider's own records."
    )

    def add_arguments(self, parser) -> None:
        parser.add_argument("--name", required=True, help="Full name, at least two words")
        parser.add_argument("--email", default="")
        parser.add_argument("--phone", default="")
        parser.add_argument("--confirm", action="store_true", help="Really erase")
        parser.add_argument("--by", default="", help="Email of the ADMIN doing it (needed with --confirm)")

    def handle(self, *args, name: str, email: str, phone: str, confirm: bool, by: str, **options) -> None:
        try:
            target = erasure.build_target(name, email, phone)
            found = erasure.preview(target)
            self.stdout.write(f"Claims: {found['claims']} (in {found['companies']} companies). Contacts: {found['contacts']}. "
                              f"Other rows with a mention: {found['otherRows'] or 'none'}. Email addresses linked: {len(target.emails)}.")
            if not confirm:
                self.stdout.write("Nothing was changed. Add --confirm --by <admin email> to erase. Back up first if you must be able to check it.")
                return
            person = User.objects.filter(email__iexact=by.strip()).first()
            record = erasure.erase(target, person)
        except AppError as error:
            raise CommandError(error.message) from error
        self.stdout.write(f"Erased (record {record.pk}): {record.claims_removed} claims removed, {record.rows_scrubbed} other rows scrubbed. "
                          "Old backups still contain the person.")
