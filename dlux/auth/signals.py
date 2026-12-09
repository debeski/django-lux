"""Signals of the public sign-up paths, kept in a leaf module.

Re-exported by :mod:`dlux.signals`; import them from there.
"""

from django.dispatch import Signal

# Sent once when a public (self-registered) user becomes active, whatever the
# path: link verification, staff approval, emailed code, Google or Apple.
# Arguments: user, method ('link', 'email_code', 'google', 'apple', ...),
# registration (the PublicRegistration) and request (or None).
# Sent by dlux.auth.registration.activate_public_registration().
public_user_activated = Signal()
