from django.apps import AppConfig


class LibraryConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'projects.library'
    label = 'library'

    def ready(self):
        from dlux.options import register_app_settings

        # The project's own tile in System Settings.
        register_app_settings(
            namespace='library.loans', title='Loan Rules', icon='bi-arrow-left-right',
            description='How long a book may stay out and when the reader hears from us.',
            fields=[
                {'name': 'days', 'type': 'integer', 'label': 'Loan period (days)', 'default': 21, 'min_value': 1, 'max_value': 90},
                {'name': 'renewals', 'type': 'integer', 'label': 'Renewals allowed', 'default': 2, 'min_value': 0, 'max_value': 10},
                {'name': 'reminders', 'type': 'boolean', 'label': 'Send reminders', 'default': True,
                 'help_text': 'Tell the reader two days before a book is due.'},
                {'name': 'late', 'type': 'choice', 'label': 'When a book is late', 'default': 'remind', 'control': 'selector', 'variant': 'toggle',
                 'choices': [('remind', 'Remind only'), ('block', 'Block new loans')],
                 'option_meta': {'remind': {'icon': 'bi-envelope'}, 'block': {'icon': 'bi-slash-circle'}}},
            ],
        )
