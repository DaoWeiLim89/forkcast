import os
from pathlib import Path
import subprocess
import sys

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


def unit_quote(value):
    value = str(value)
    if '\n' in value or '\r' in value:
        raise CommandError('Unit paths cannot contain newlines.')
    return '"' + value.replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%') + '"'


class Command(BaseCommand):
    help = 'Install a user timer that refreshes current and future menus; use --enable to activate it.'

    def add_arguments(self, parser):
        parser.add_argument('--enable', action='store_true', help='Reload systemd and enable/start the timer.')
        parser.add_argument('--hours', type=int, nargs='+', default=[6, 12, 18], help='Campus-local refresh hours (default 6 12 18).')
        parser.add_argument('--minute', type=int, default=30)
        parser.add_argument('--days-ahead', type=int, default=56)
        parser.add_argument('--environment-file', type=Path, default=settings.ENV_FILE,
                            help='Same persistent .env used by the web app; secrets are not copied into unit files.')
        parser.add_argument('--unit-directory', type=Path, default=Path.home() / '.config' / 'systemd' / 'user')

    def handle(self, *args, **options):
        if (not all(0 <= hour <= 23 for hour in options['hours']) or not 0 <= options['minute'] <= 59
                or not 0 <= options['days_ahead'] <= 90):
            raise CommandError('Use hours 0–23, minute 0–59, and days-ahead 0–90.')
        environment = options['environment_file'].expanduser().resolve()
        if not environment.is_file():
            raise CommandError('A persistent .env is required. Pass --environment-file pointing to the same settings file used by the web service.')
        directory = options['unit_directory'].expanduser().resolve()
        manage = settings.BASE_DIR / 'manage.py'
        hours = ','.join(f'{hour:02}' for hour in sorted(set(options['hours'])))
        database_environment = ''
        if settings.DATABASES['default']['ENGINE'] == 'django.db.backends.sqlite3':
            # Pin the job to this app invocation's database, including shell overrides.
            database_environment = 'Environment=' + unit_quote('SQLITE_PATH=' + str(settings.DATABASES['default']['NAME'])) + '\n'
        service = f'''[Unit]
Description=Refresh Forkcast current and future menus

[Service]
Type=oneshot
WorkingDirectory={unit_quote(settings.BASE_DIR)}
Environment={unit_quote('FORKCAST_ENV_FILE=' + str(environment))}
Environment={unit_quote('DJANGO_SETTINGS_MODULE=' + os.environ.get('DJANGO_SETTINGS_MODULE', 'main.settings'))}
Environment=PYTHONUNBUFFERED=1
{database_environment}ExecStart={unit_quote(sys.executable)} {unit_quote(manage)} refresh_menus --days-ahead {options['days_ahead']}
TimeoutStartSec=15min
UMask=0077
NoNewPrivileges=true
'''
        timer = f'''[Unit]
Description=Refresh Forkcast menus on a campus-local schedule

[Timer]
OnCalendar=*-*-* {hours}:{options['minute']:02}:00 America/Indiana/Indianapolis
Persistent=true
AccuracySec=1min
Unit=forkcast-menu-refresh.service

[Install]
WantedBy=timers.target
'''
        directory.mkdir(parents=True, exist_ok=True)
        for name, contents in [('forkcast-menu-refresh.service', service), ('forkcast-menu-refresh.timer', timer)]:
            target = directory / name
            if target.exists() and target.read_text() != contents:
                target.with_suffix(target.suffix + '.bak').write_text(target.read_text())
            target.write_text(contents)
            target.chmod(0o600)
            self.stdout.write(f'Wrote {target}')
        if options['enable']:
            try:
                subprocess.run(['systemctl', '--user', 'daemon-reload'], check=True)
                subprocess.run(['systemctl', '--user', 'enable', '--now', 'forkcast-menu-refresh.timer'], check=True)
            except (OSError, subprocess.CalledProcessError) as error:
                raise CommandError(f'Unit files were written, but activation failed: {error}') from error
        self.stdout.write(f'Schedule: {hours}:{options["minute"]:02} America/Indiana/Indianapolis; lookahead {options["days_ahead"]} days.')
        self.stdout.write('For the first pull: systemctl --user start forkcast-menu-refresh.service')
        self.stdout.write('Verify the deploying account has Linger=yes for operation after logout.')
