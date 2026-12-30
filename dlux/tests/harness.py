import os


def setup_test_environment():
    """Configure Django for package-local tests when run outside manage.py."""
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'dlux.tests.settings')

    import django
    from django.apps import apps

    if not apps.ready:
        django.setup()


def password_typed(client):
    """The person signed in to ``client`` typed the password just now, so settings that ask for it are saved."""
    import time

    from dlux.auth import typed_password

    session = client.session
    session[typed_password.SESSION_KEY] = {'user': int(session['_auth_user_id']), 'at': time.time()}
    session.save()


def options_page_source():
    """The Options template and the two parts of it that only administrators load, as one text."""
    from pathlib import Path

    folder = Path(__file__).resolve().parents[1] / 'templates' / 'dlux' / 'system'
    names = ('options.html', '_admin_panel.html', 'update_review_modal.html')
    return '\n'.join((folder / name).read_text(encoding='utf-8') for name in names)


def expect_logs(*loggers):
    """Decorate a test that triggers a failure on purpose.

    Each ``(logger, level)`` must record at least one message at that level or
    above, and the expected traceback stays out of the test output, where CI
    would show it as an error.
    """
    import contextlib
    import functools

    def decorate(test):
        @functools.wraps(test)
        def wrapper(self, *args, **kwargs):
            with contextlib.ExitStack() as stack:
                for name, level in loggers:
                    stack.enter_context(self.assertLogs(name, level))
                return test(self, *args, **kwargs)
        return wrapper
    return decorate
