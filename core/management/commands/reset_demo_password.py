"""Reset the demo users' passwords to PAYGUARD_DEMO_PASSWORD."""

from django.core.management.base import BaseCommand

from core.services import demo_data


class Command(BaseCommand):
    help = (
        "Reset the admin/officer/auditor demo accounts to the password configured "
        "in PAYGUARD_DEMO_PASSWORD (or print a generated one if it is not set)."
    )

    def handle(self, *args, **options):
        info = demo_data.reset_demo_passwords()
        self.stdout.write(self.style.SUCCESS("Demo passwords reset for:"))
        for user in info["users"]:
            self.stdout.write(f"  {user['role']:<8} {user['username']}")
        if info["password_was_generated"]:
            self.stdout.write(self.style.WARNING(
                f"PAYGUARD_DEMO_PASSWORD is not set. Generated password: {info['password']}"
            ))
            self.stdout.write("Set PAYGUARD_DEMO_PASSWORD in .env to keep a fixed password.")
        else:
            self.stdout.write("Password taken from PAYGUARD_DEMO_PASSWORD in .env.")
