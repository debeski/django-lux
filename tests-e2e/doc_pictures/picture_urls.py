"""Addresses of the invented project named by ``DOC_PROJECT``, and stand-ins for what is outside the site."""
import socketserver
import threading
from types import SimpleNamespace

from django.conf import settings
from django.core.servers.basehttp import WSGIServer
from django.urls import include, path, re_path
from django.views.static import serve

from dlux import weather, weather_relay
from dlux.auth import social
from dlux.views import options

# Google, Apple and the weather are asked through Composer's relay, which these sites do
# not have. The pictures show the pages of a server that has it, with an invented reading.
social.relay_offers = lambda name: True
weather_relay.weather_offered = lambda: True
weather.current_weather = lambda config, location, language: {
    'location': location['name'], 'temperature': 17, 'feels_like': 16, 'unit': '°C', 'icon': 'cloud-sun',
    'description': 'غيوم متفرقة' if language == 'ar' else 'Scattered clouds', 'observed_at': 1794996600, 'stale': False,
}

# The development server lets ten connections wait and drops the rest; the pages here load side by side.
WSGIServer.request_queue_size = 256


class MailRelay(socketserver.BaseRequestHandler):
    """The first line of DjangoLux's mail relay, which tells the settings page that it runs. It takes no mail."""

    def handle(self):
        self.request.sendall(b'220 smtp-relay DjangoLux SMTP relay cert-check\r\n')


relay = socketserver.ThreadingTCPServer(('127.0.0.1', 0), MailRelay)
relay.daemon_threads = True
threading.Thread(target=relay.serve_forever, daemon=True).start()
settings.DLUX_SMTP_RELAY_PORT = relay.server_address[1]

# The numbers of a small server, not of the computer that takes the pictures.
options.psutil = SimpleNamespace(
    virtual_memory=lambda: SimpleNamespace(total=8 * 1024 ** 3, used=3.1 * 1024 ** 3, percent=39),
    disk_usage=lambda path: SimpleNamespace(total=160 * 1024 ** 3, used=47.3 * 1024 ** 3, percent=30),
)
options.platform = SimpleNamespace(system=lambda: 'Linux', release=lambda: '6.12')

urlpatterns = [
    path('', include(f'projects.{settings.PROJECT}.pages')),
    path('', include('dlux.urls')),
    re_path(r'^media/(?P<path>.*)$', serve, {'document_root': settings.MEDIA_ROOT}),
]
