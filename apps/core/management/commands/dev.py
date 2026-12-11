"""python manage.py dev — one command for local development: migrate, demo data, clean-up, then the server."""
import os

from django.core.management import call_command
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Apply migrations, seed demo data, purge expired data and run the HTTP + WebSocket server on 127.0.0.1:8010.'

    def add_arguments(self, parser):
        parser.add_argument('addrport', nargs='?', default='127.0.0.1:8010')

    def handle(self, *args, **options):
        reloaded = os.environ.get('RUN_MAIN') == 'true'  # the auto-reloader's server process
        if not reloaded:
            call_command('migrate', interactive=False, verbosity=1)
            call_command('seed_demo')
            call_command('purge_expired')
        from apps.learning import speech

        if reloaded and speech.enabled():
            # Only the serving process loads the model (the reloader's watcher process does not need it).
            speech.preload_in_background()
        elif not reloaded:
            if speech.enabled():
                self.stdout.write('Speech model loads in the background (first run downloads ~145 MB).')
            else:
                self.stdout.write(self.style.WARNING('Server speech recognition is off (pip install faster-whisper); the browser recogniser is used.'))
            self.stdout.write(self.style.SUCCESS(f"Backend: http://{options['addrport']}/  ·  API: /api/v1/  ·  Admin: /admin/"))
        call_command('runserver', options['addrport'])
