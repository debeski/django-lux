"""One form per settings step. A step is a class in a file of its own; ``STEPS`` lists them in the order
in which the first setup shows them (``dlux.system.constants.SETUP_STEPS``)."""

from functools import lru_cache

from django.utils.module_loading import import_string

from ...system.constants import SETUP_STEP_SLUGS
from .appearance import AppearanceStep
from .backups import BackupsStep
from .base import SettingsFormBase, SettingsStep, SettingsStepForm
from .bottom_bar import BottomBarStep
from .branding import BrandingStep
from .components import ComponentsStep
from .email import EmailStep
from .extras import ExtrasStep
from .homepage import HomepageStep
from .languages import LanguagesStep
from .logging import LoggingStep
from .login_page import LoginPageStep
from .navbar import NavbarStep
from .notifications import NotificationsStep
from .profile import ProfileStep
from .ribbon import RibbonStep
from .search import SearchStep
from .security import SecurityStep
from .sidebar import SidebarStep
from .tables import TablesStep
from .titlebar import TitlebarStep

STEPS = (
    BrandingStep,
    LanguagesStep,
    EmailStep,
    SecurityStep,
    AppearanceStep,
    TitlebarStep,
    SidebarStep,
    BottomBarStep,
    NavbarStep,
    RibbonStep,
    TablesStep,
    ComponentsStep,
    HomepageStep,
    LoginPageStep,
    ProfileStep,
    SearchStep,
    NotificationsStep,
    LoggingStep,
    BackupsStep,
    ExtrasStep,
)
STEP_CLASSES = {step.slug: step for step in STEPS}


@lru_cache(maxsize=None)
def settings_step_form(slug):
    """The form class of one step."""
    step = STEP_CLASSES[slug]
    return type(f'{step.__name__}Form', (step, SettingsStepForm), {'step_classes': (step,), '__module__': __name__})


def settings_window_form(step, form_class=None):
    """The form class for the window of step number ``step``; ``SystemSettingsForm`` for no step.

    ``form_class`` is the one a view would use: a project's own form keeps every window.
    """
    # By name: that form is built from the steps above.
    whole = import_string('dlux.forms.SystemSettingsForm')
    if form_class not in (None, whole):
        return form_class
    return settings_step_form(SETUP_STEP_SLUGS[step]) if step in range(len(SETUP_STEP_SLUGS)) else whole


def settings_form(step, *args, **kwargs):
    """The form that the window of step number ``step`` shows and saves."""
    return settings_window_form(step)(*args, **kwargs)


__all__ = [
    'STEPS',
    'STEP_CLASSES',
    'SettingsFormBase',
    'SettingsStep',
    'SettingsStepForm',
    'settings_form',
    'settings_step_form',
    'settings_window_form',
]
