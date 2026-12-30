import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from fnmatch import fnmatchcase
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from dlux import __version__
from dlux.cli import main
from dlux.scaffold import (
    ScaffoldError,
    _register_app,
    create_project,
    split_image_reference,
)


MANAGE_TEMPLATE = """#!/usr/bin/env python
import os
import sys

if __name__ == "__main__":
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
"""

SETTINGS_TEMPLATE = """INSTALLED_APPS = [
    "django.contrib.admin",
]
"""

URLS_TEMPLATE = """from django.urls import path

urlpatterns = [
]
"""


class ScaffoldTests(unittest.TestCase):
    def test_startproject_creates_expected_files(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            target = Path(tmp_dir) / "demo_project"

            exit_code = main(["startproject", "demo_project", str(target)])

            self.assertEqual(exit_code, 0)
            self.assertTrue((target / "manage.py").exists())
            self.assertFalse((target / "config" / "celery.py").exists(), "new projects get no Celery app")
            self.assertTrue((target / "config" / "settings.py").exists())
            self.assertTrue((target / "docs" / "README.md").exists())
            self.assertTrue((target / ".gitattributes").exists())
            self.assertTrue((target / ".gitignore").exists())
            self.assertTrue((target / ".secrets" / ".env").exists())
            self.assertTrue((target / ".dockerignore").exists())
            self.assertTrue((target / "Dockerfile").exists())
            self.assertTrue((target / "compose.yml").exists())
            self.assertTrue((target / "compose.dev.yml").exists())
            self.assertTrue((target / "entrypoint.sh").exists())
            self.assertTrue((target / "gunicorn.py").exists())
            self.assertTrue((target / "requirements.txt").exists())
            self.assertTrue((target / ".proxy" / "Caddyfile").exists())
            self.assertTrue((target / ".proxy" / "default.conf.template").exists())
            # The maintenance page ships in the Composer image (stack schema 3).
            self.assertFalse((target / ".proxy" / "maintenance.html").exists())
            # The runtime supervisor now ships inside the dlux package
            # (python -m dlux.updater.supervisor), not as a scaffold file.
            self.assertFalse((target / "tools" / "dlux_runtime_supervisor.py").exists())
            self.assertTrue((target / "start.sh").exists())
            self.assertTrue((target / "start.ps1").exists())

            manage_contents = (target / "manage.py").read_text(encoding="utf-8")
            config_init_contents = (target / "config" / "__init__.py").read_text(encoding="utf-8")
            settings_contents = (target / "config" / "settings.py").read_text(encoding="utf-8")
            urls_contents = (target / "config" / "urls.py").read_text(encoding="utf-8")
            gitattributes_contents = (target / ".gitattributes").read_text(encoding="utf-8")
            gitignore_contents = (target / ".gitignore").read_text(encoding="utf-8")
            env_contents = (target / ".secrets" / ".env").read_text(encoding="utf-8")
            dockerignore_contents = (target / ".dockerignore").read_text(encoding="utf-8")
            dockerfile_contents = (target / "Dockerfile").read_text(encoding="utf-8")
            compose_contents = (target / "compose.yml").read_text(encoding="utf-8")
            compose_dev_contents = (target / "compose.dev.yml").read_text(encoding="utf-8")
            nginx_contents = (target / ".proxy" / "default.conf.template").read_text(encoding="utf-8")
            caddy_contents = (target / ".proxy" / "Caddyfile").read_text(encoding="utf-8")
            requirements_contents = (target / "requirements.txt").read_text(encoding="utf-8")
            readme_contents = (target / "README.md").read_text(encoding="utf-8")
            entrypoint_mode = (target / "entrypoint.sh").stat().st_mode
            start_sh_contents = (target / "start.sh").read_text(encoding="utf-8")
            start_ps1_contents = (target / "start.ps1").read_text(encoding="utf-8")
            start_sh_mode = (target / "start.sh").stat().st_mode
            entrypoint_bytes = (target / "entrypoint.sh").read_bytes()
            start_sh_bytes = (target / "start.sh").read_bytes()

            self.assertIn('DJANGO_SETTINGS_MODULE", "config.settings"', manage_contents)
            self.assertIn(f"Generated with django-lux {__version__}.", manage_contents)
            self.assertIn("Project name: demo_project.", manage_contents)
            self.assertIn(f"Generated on: {date.today().isoformat()}.", manage_contents)
            self.assertNotIn("celery", config_init_contents)
            self.assertNotIn("CELERY_", settings_contents)
            settings_import = re.search(
                r"^from dlux\.utils import (.+)$", settings_contents, re.MULTILINE
            )
            self.assertIsNotNone(settings_import)
            imported = {name.strip() for name in settings_import.group(1).split(",")}
            self.assertLessEqual({"get_secret", "dlux_settings", "get_project_version"}, imported)
            self.assertIn('SECRET_KEY = get_secret("DJANGO_SECRET_KEY", "DJANGO_SECRET_KEY")', settings_contents)
            self.assertIn("dlux_settings(globals())", settings_contents)
            self.assertIn('"ENGINE": "django.db.backends.postgresql"', settings_contents)
            self.assertIn('"LOCATION": os.getenv("REDIS_URL_DB", "redis://redis:6379/1")', settings_contents)
            self.assertIn('"corsheaders"', settings_contents)
            self.assertIn('"csp"', settings_contents)
            self.assertIn('"health_check"', settings_contents)
            self.assertIn('"health_check.db"', settings_contents)
            self.assertIn('"corsheaders.middleware.CorsMiddleware"', settings_contents)
            self.assertIn('"csp.middleware.CSPMiddleware"', settings_contents)
            self.assertIn('CORS_ALLOW_ALL_ORIGINS = DEBUG', settings_contents)
            self.assertIn('CORS_ALLOWED_ORIGINS = TRUSTED_ORIGINS', settings_contents)
            self.assertIn('CONTENT_SECURITY_POLICY = {', settings_contents)
            self.assertIn('"default-src": [SELF]', settings_contents)
            self.assertIn('path("", include("dlux.urls"))', urls_contents)
            self.assertIn('path("health/", include("health_check.urls"))', urls_contents)
            self.assertEqual(gitattributes_contents.strip(), "* text=auto  eol=lf")
            self.assertIn(".secrets/", gitignore_contents)
            self.assertIn("DJANGO_SECRET_KEY=", env_contents)
            self.assertIn("POSTGRES_USER=", env_contents)
            self.assertIn("POSTGRES_PASSWORD=", env_contents)
            self.assertNotIn("PGADMIN", env_contents)
            self.assertIn("ADMIN_PASS=", env_contents)
            self.assertIn("BASE_URL=", env_contents)
            self.assertIn("ALLOWED_URLS=", env_contents)
            self.assertIn("ALLOWED_HOSTS=", env_contents)
            self.assertIn("DEFAULT_FROM_EMAIL=", env_contents)
            self.assertIn("SMTP_RELAY_HOST=", env_contents)
            self.assertIn("SMTP_RELAY_PORT=", env_contents)
            self.assertIn("SMTP_RELAY_USE_TLS=", env_contents)
            self.assertIn("SMTP_RELAY_USER=", env_contents)
            self.assertIn("SMTP_RELAY_PASSWORD=", env_contents)
            self.assertIn("NGINX_PORT=", env_contents)
            self.assertIn("NGINX_SERVER_NAME=", env_contents)
            self.assertIn("NGINX_MAX_SIZE=", env_contents)
            self.assertIn("CADDY_PORT=", env_contents)
            self.assertIn("CADDY_SITE_ADDRESS=", env_contents)
            self.assertIn("CADDY_MAX_SIZE=", env_contents)
            self.assertIn("@static_asset file", caddy_contents)
            self.assertIn(
                'header @static_asset Cache-Control "public, max-age=31536000, immutable"',
                caddy_contents,
            )
            env_keys = [
                line.partition("=")[0]
                for line in env_contents.splitlines()
                if line.strip() and not line.startswith("#")
            ]
            self.assertEqual(len(env_keys), len(set(env_keys)))
            expected_env_keys = {
                "DJANGO_SECRET_KEY",
                "DLUX_KEY",
                "WEB_IMAGE",
                "POSTGRES_USER",
                "POSTGRES_PASSWORD",
                "ADMIN_PASS",
                "BASE_URL",
                "ALLOWED_URLS",
                "ALLOWED_HOSTS",
                "TIME_ZONE",
                "NGINX_PORT",
                "NGINX_SERVER_NAME",
                "NGINX_MAX_SIZE",
                "CADDY_PORT",
                "CADDY_SITE_ADDRESS",
                "CADDY_MAX_SIZE",
                "CADDY_BIND",
                "CADDY_HTTPS",
                "CADDY_ACME_EMAIL",
                "DEFAULT_FROM_EMAIL",
                "SMTP_RELAY_HOST",
                "SMTP_RELAY_PORT",
                "SMTP_RELAY_USE_TLS",
                "SMTP_RELAY_USE_SSL",
                "SMTP_RELAY_USER",
                "SMTP_RELAY_PASSWORD",
                "SMTP_RELAY_TLS_VERIFY",
                "SMTP_RELAY_CA_FILE",
                "DLUX_GOOGLE_ID",
                "DLUX_GOOGLE_SECRET",
                "DLUX_APPLE_ID",
                "DLUX_APPLE_TEAM",
                "DLUX_APPLE_KEY_ID",
                "DLUX_APPLE_KEY_FILE",
            }
            self.assertEqual(set(env_keys), expected_env_keys)
            self.assertIn("autorun.ini", gitignore_contents)
            self.assertIn("compose.yml", dockerignore_contents)
            self.assertIn("compose.dev.yml", dockerignore_contents)
            self.assertIn("FROM python:3.14-slim", dockerfile_contents)
            # Everything that needs root comes before the app's own user, which is the last word.
            self.assertEqual(re.findall(r"(?m)^USER (.+)$", dockerfile_contents), ["10001:0"])
            self.assertNotRegex(dockerfile_contents.partition("USER 10001:0")[2], r"(?m)^(RUN|COPY|ADD) ")
            for service in ("web", "worker"):
                block = compose_dev_contents.partition(f"\n  {service}:\n")[2]
                self.assertIn('    user: "0:0"\n', re.split(r"\n  [a-z-]+:\n", block)[0])
            self.assertNotIn("user:", compose_contents)
            self.assertIn('LABEL org.demo_project.dlux_baked_version=', dockerfile_contents)
            self.assertIn('ARG DLUX_PROJECT_RELEASE_MANIFEST=""', dockerfile_contents)
            self.assertIn('LABEL org.dlux.project.release-manifest=', dockerfile_contents)
            # Trivy gate: Debian fixes newer than the base image, and no pip (its
            # vendored setuptools is flagged) left in the final image.
            self.assertIn("apt-get update && apt-get -y upgrade && apt-get install", dockerfile_contents)
            self.assertIn("python -m pip uninstall --yes pip", dockerfile_contents)
            self.assertNotIn("--upgrade pip", dockerfile_contents)
            self.assertNotRegex(
                dockerfile_contents.partition("python -m pip uninstall --yes pip")[2],
                r"(?m)^RUN .*\bpip\b",
            )
            self.assertIn("name: demo_project", compose_contents)
            # Caddy is the active proxy; nginx is a commented-out drop-in fallback.
            self.assertIn("image: caddy:latest", compose_contents)
            self.assertIn("./.proxy/Caddyfile:/etc/caddy/Caddyfile:ro", compose_contents)
            self.assertIn('CADDY_SITE_ADDRESS: "${CADDY_SITE_ADDRESS:-:80}"', compose_contents)
            self.assertIn('CADDY_MAX_SIZE: "${CADDY_MAX_SIZE:-10MB}"', compose_contents)
            self.assertIn('      - "${CADDY_BIND:+${CADDY_BIND}:}${CADDY_PORT:-${NGINX_PORT:-80}}:80"\n', compose_contents)
            # 443 is published only once HTTPS is switched on: another program may hold it.
            self.assertIn('      # - "${CADDY_BIND:+${CADDY_BIND}:}443:443"\n', compose_contents)
            self.assertIn("# nginx (fallback", compose_contents)
            self.assertIn("./.proxy/default.conf.template:/etc/nginx/templates/default.conf.template:ro", compose_contents)
            self.assertIn("image: ${WEB_IMAGE:-demo_project:latest}", compose_contents)
            self.assertIn('POSTGRES_DB: "${POSTGRES_DB:-demo_project_db}"', compose_contents)
            self.assertIn('POSTGRES_USER: ${POSTGRES_USER:-admin}', compose_contents)
            self.assertIn('DJANGO_SETTINGS_MODULE: "config.settings"', compose_contents)
            self.assertIn('command: ["python", "-m", "dlux.smtp_relay"]', compose_contents)
            # DjangoLux's tasks run in `worker` (dlux_worker under the runtime
            # supervisor); new projects get no Celery service, app or broker.
            self.assertIn("\n  worker:", compose_contents)
            self.assertNotIn("celery", compose_contents.lower())
            self.assertNotIn("  dlux-updater:", compose_contents)
            self.assertIn(
                'command: ["python", "-m", "dlux.updater.supervisor", "--", '
                '"python", "manage.py", "dlux_worker"]',
                compose_contents,
            )
            self.assertIn('test: ["CMD", "python", "manage.py", "dlux_worker", "--check"]', compose_contents)
            self.assertIn("stop_grace_period: 30s", compose_contents)
            # The web wrapper execs its server, so the supervisor's direct child
            # is the server itself and a restart waits for it to release :8000.
            self.assertIn("python -m dlux.updater.supervisor -- bash -c", compose_contents)
            self.assertIn("exec python manage.py runserver 0.0.0.0:8000", compose_contents)
            self.assertIn("exec gunicorn -c gunicorn.py config.wsgi:application", compose_contents)
            # Native Compose init containers, not a composer-read label.
            self.assertIn("    pre_start:", compose_contents)
            self.assertIn("${DLUX_MIGRATOR_FLAGS:-}", compose_contents)
            self.assertNotIn("org.dlux.post-start:", compose_contents)
            self.assertNotIn("org.dlux.pre-start:", compose_contents)
            self.assertIn('DLUX_INLINE_UPDATES_ENABLED: "True"', compose_contents)
            self.assertIn("dlux_runtime:/opt/dlux-runtime:rw", compose_contents)
            self.assertIn("dlux_runtime:/opt/dlux-runtime:ro", compose_contents)
            self.assertIn("  egress:", compose_contents)
            self.assertIn("composer-agent:", compose_contents)
            # No Docker proxy: its container inspect would hand composer-agent every
            # service's environment. composer-executor answers the agent's reads.
            self.assertNotIn("docker-socket-proxy", compose_contents)
            self.assertNotIn("DOCKER_HOST", compose_contents)
            self.assertNotIn("/var/run/docker.sock:/var/run/docker.sock:ro", compose_contents)
            self.assertIn("  docker_proxy:", compose_contents)
            self.assertIn("image: debeski/composer:latest", compose_contents)
            self.assertIn('COMPOSER_AGENT_STATE_DIR: "/var/lib/composer-agent"', compose_contents)
            self.assertIn('COMPOSER_EXCLUDE_SERVICES: "composer-agent,composer-executor,db,redis"', compose_contents)
            self.assertIn("  composer-executor:\n", compose_contents)
            executor_block = compose_contents.split("  composer-executor:\n", 1)[1].split("\n\n", 1)[0]
            self.assertIn("cap_drop:\n      - ALL", executor_block)
            self.assertIn("cap_add:\n      - DAC_OVERRIDE", executor_block)
            self.assertNotIn("- DAC_READ_SEARCH", compose_contents)
            self.assertEqual(executor_block.count("cap_add:"), 1)
            # Composer <=1.5.3 heals any executor body lacking this substring by
            # inserting a second cap_add key; the template's comment satisfies it.
            self.assertIn("DAC_READ_SEARCH", executor_block)
            self.assertIn('COMPOSER_AGENT_RESTART_SERVICES: "web,worker,smtp-relay,caddy,ocr"', compose_contents)
            # db-backup (superseded by DjangoLux system backups) and pgadmin are
            # no longer part of the default stack.
            self.assertNotIn("db-backup:", compose_contents)
            self.assertNotIn("pgadmin", compose_contents)
            self.assertNotIn("BACKUP_INTERVAL", compose_contents)
            self.assertIn('- "${PWD}:${PWD}:ro"', compose_contents)
            self.assertIn("composer_agent_state:/var/lib/composer-agent:rw", compose_contents)
            self.assertIn('COMPOSER_VERSION_LABEL: "org.demo_project.dlux_baked_version"', compose_contents)
            self.assertIn('COMPOSER_RELEASE_MANIFEST_LABEL: "org.dlux.project.release-manifest"', compose_contents)
            # Composer runs the migrator once, after health, with its flags. A
            # native Compose post_start hook would run a second unflagged copy in
            # parallel, so the declaration lives on a label instead.
            self.assertNotIn("post_start:", compose_contents)
            # It must run under the runtime supervisor so its collectstatic uses
            # the same runtime-active DjangoLux release gunicorn serves templates
            # from; run raw it collects from the baked image and, running last on
            # recreate, leaves version-mismatched static.
            # The steps are declared on worker, not web: a pre_start step
            # inherits its service's mounts, and dlux_reconcile writes the
            # runtime pointer, which is read-only on web.
            worker_block = compose_contents[compose_contents.index("\n  worker:"):]
            self.assertIn("pre_start:", worker_block)
            self.assertIn("dlux_reconcile", worker_block)
            self.assertIn('DLUX_BOOT_GATE: "off"', worker_block)
            web_block = compose_contents[
                compose_contents.index("\n  web:"):compose_contents.index("\n  worker:")]
            self.assertNotIn("pre_start:", web_block)
            self.assertNotIn("- command: python manage.py migrator\n", compose_contents)
            self.assertIn('image: !reset null', compose_dev_contents)
            self.assertIn("worker:", compose_dev_contents)
            self.assertIn('published: "90"', compose_dev_contents)
            self.assertIn('BASE_URL: "http://localhost:90"', compose_dev_contents)
            # Postgres takes only its own keys, so a new image tag or schema
            # stamp in the shared anchor does not recreate the database.
            db_block = compose_contents[compose_contents.index("\n  db:"):compose_contents.index("\n  redis:")]
            # Redis keeps RDB snapshots: a half-written append-only file after a
            # hard stop leaves Redis refusing to start.
            redis_block = compose_contents[compose_contents.index("\n  redis:"):compose_contents.index("\n  redis:") + 600]
            self.assertIn('"--appendonly", "no", "--save", "60", "1", "--stop-writes-on-bgsave-error", "no"', redis_block)
            self.assertNotIn('"--appendonly", "yes"', redis_block)
            self.assertNotIn("<<: *de", db_block)
            self.assertIn('POSTGRES_DB: "${POSTGRES_DB:-demo_project_db}"', db_block)
            # Development runs the bind-mounted checkout, not an installed
            # release, so inline updates are turned back off for both services
            # that inherit the shared env anchor from compose.yml.
            self.assertIn('DLUX_INLINE_UPDATES_ENABLED: "True"', compose_contents)
            self.assertEqual(
                compose_dev_contents.count('DLUX_INLINE_UPDATES_ENABLED: "False"'), 2,
                "compose.dev.yml must disable inline updates on web AND worker",
            )
            dev_web = compose_dev_contents[
                compose_dev_contents.index("\n  web:"):compose_dev_contents.index("\n  worker:")]
            self.assertIn('DLUX_INLINE_UPDATES_ENABLED: "False"', dev_web)
            self.assertIn("server_name ${NGINX_SERVER_NAME};", nginx_contents)
            self.assertIn("client_max_body_size ${NGINX_MAX_SIZE};", nginx_contents)
            self.assertIn("resolver 127.0.0.11", nginx_contents)
            self.assertIn("proxy_pass http://$web_upstream;", nginx_contents)
            self.assertIn("proxy_pass http://$web_upstream/health/;", nginx_contents)
            self.assertIn("location = /_update/status.json", nginx_contents)
            self.assertIn("location = /_edge-alive", nginx_contents)
            self.assertIn("dlux-maintenance.html", nginx_contents)
            self.assertIn("alias /opt/dlux-runtime/proxy/maintenance/index.html;", nginx_contents)
            self.assertIn("location ^~ /_dlux/maintenance/", nginx_contents)
            self.assertIn("/opt/dlux-runtime/state/maintenance", nginx_contents)
            # Front-proxy header handling: nginx passes an incoming
            # X-Forwarded-Proto through and appends to X-Forwarded-For.
            self.assertIn("map $http_x_forwarded_proto $forwarded_proto", nginx_contents)
            self.assertIn("proxy_set_header X-Forwarded-Proto $forwarded_proto;", nginx_contents)
            self.assertIn("proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;", nginx_contents)
            # Caddy mirror of the same routing.
            self.assertIn("reverse_proxy web:8000", caddy_contents)
            self.assertIn("handle /_update/status.json", caddy_contents)
            self.assertIn("/_edge-alive", caddy_contents)
            self.assertIn("handle_errors", caddy_contents)
            # Caddy equivalent of the front-proxy header handling.
            self.assertIn("trusted_proxies static {$DLUX_FRONT_PROXY:private_ranges}", caddy_contents)
            # The private-registry login reaches both Composer roles, empty by default.
            for role, end in (("composer-executor", "\n  composer-agent:"), ("composer-agent", "\n  # DjangoLux Composer agent end")):
                block = compose_contents[compose_contents.index(f"\n  {role}:"):compose_contents.index(end)]
                for key in ("COMPOSER_REGISTRY_USERNAME", "COMPOSER_REGISTRY_PASSWORD", "COMPOSER_REGISTRY_HOST"):
                    self.assertIn(f'      {key}: "${{{key}:-}}"', block)
            # composer-agent publishes the page on dlux_runtime; Caddy serves it
            # and its assets from there, never from a project bind mount.
            self.assertIn("root * /opt/dlux-runtime/proxy/maintenance", caddy_contents)
            self.assertIn("handle /_dlux/maintenance/*", caddy_contents)
            self.assertNotIn("/usr/share/caddy/maintenance", caddy_contents)
            self.assertNotIn("maintenance.html:", compose_contents)
            self.assertNotIn("celery", requirements_contents)
            self.assertIn(f"django-lux[ocr,pdf]=={__version__}", requirements_contents)
            self.assertIn("django-cors-headers", requirements_contents)
            self.assertIn("django-csp", requirements_contents)
            self.assertIn("django-health-check==3.20.0", requirements_contents)
            self.assertIn(".secrets/.env", readme_contents)
            self.assertIn("DJANGO_SECRET_KEY", readme_contents)
            for env_key in expected_env_keys:
                self.assertIn(f"- `{env_key}`", readme_contents)
            self.assertNotIn("- `COMPOSER_CONTROL_URL`", readme_contents)
            self.assertNotIn("- `COMPOSER_ENROLLMENT_TOKEN`", readme_contents)
            self.assertNotIn("env_file", readme_contents)
            self.assertTrue(entrypoint_mode & 0o111)
            self.assertIn("debeski/composer:latest", start_sh_contents)
            self.assertIn('--env-file "${secret_path}"', start_sh_contents)
            self.assertIn("COMPOSER_INHERITED_SECRET_KEYS", start_sh_contents)
            # Both wrappers resolve their own Composer image before any Composer
            # code runs, so the release channel has to be readable from the
            # script itself — and an explicit COMPOSER_SELF_IMAGE pin still wins.
            for name, contents in (
                ("start.sh", start_sh_contents), ("start.ps1", start_ps1_contents),
            ):
                with self.subTest(wrapper=name):
                    self.assertIn(".composer-channel", contents)
                    self.assertIn("debeski/composer:beta", contents)
                    self.assertIn("COMPOSER_SELF_IMAGE", contents)
            # Wrapper 5+: `update self` refreshes only the deployer and an unscoped
            # `update` refreshes it first; `self update` is a deprecated alias.
            for name, contents in (
                ("start.sh", start_sh_contents), ("start.ps1", start_ps1_contents),
            ):
                with self.subTest(wrapper=name):
                    self.assertIn("update_self", contents)
                    self.assertIn("update_all", contents)
                    self.assertIn("'self update' is deprecated", contents)
            self.assertIn('"--env-file", $secretPath', start_ps1_contents)
            self.assertIn("COMPOSER_INHERITED_SECRET_KEYS", start_ps1_contents)
            self.assertIn("$projectRoot = (Resolve-Path $projectRoot).Path", start_ps1_contents)
            self.assertIn('$containerRoot = "/host_mnt/$drive/$tail"', start_ps1_contents)
            self.assertIn('"-w", $containerRoot', start_ps1_contents)
            self.assertNotIn(b"\r\n", entrypoint_bytes)
            self.assertNotIn(b"\r\n", start_sh_bytes)
            self.assertTrue(start_sh_mode & 0o111)

    def test_scaffolded_wrappers_declare_the_mirrored_composer_wrapper_version(self):
        """The launcher wrappers are mirrors of composer's, and must say so.

        Composer owns `start.sh`/`start.ps1` — it is the only component that
        keeps running in a project after `create_project`, which writes them
        once and then refuses to overwrite. `composer check` compares a
        deployment's wrapper against the copy baked into the composer image, so
        a mirror that lags here is not fatal: a freshly scaffolded project is
        simply told to run `composer check --fix` on day one. Bump this
        constant whenever the templates are re-synced from the composer repo,
        so drift fails loudly instead of going unnoticed.
        """
        expected = 10
        marker = re.compile(r"^#\s*composer-wrapper:\s*(\d+)\s*$", re.MULTILINE)
        templates = Path(__file__).resolve().parents[1] / "scaffold" / "templates" / "project"
        for name in ("start.sh.tmpl", "start.ps1.tmpl"):
            with self.subTest(template=name):
                found = marker.search((templates / name).read_text(encoding="utf-8"))
                self.assertIsNotNone(found, f"{name} carries no composer-wrapper marker")
                self.assertEqual(
                    int(found.group(1)),
                    expected,
                    f"{name} is out of sync with the composer repo; re-copy it and "
                    "update the expected version here",
                )

    def test_manage_py_imports_the_active_release_not_the_baked_package(self):
        # R2-051: the baked `dlux` stayed in sys.modules, so `manage.py` under an
        # inline release ran (and collected the static files of) the baked one.
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            target = root / "demo_project"
            self.assertEqual(main(["startproject", "demo_project", str(target)]), 0)
            release = root / "runtime" / "releases" / "99.0.0"
            (release / "dlux").mkdir(parents=True)
            (release / "dlux" / "__init__.py").write_text('__version__ = "99.0.0"\n', encoding="utf-8")
            (release / "dlux" / "release-manifest.json").write_text('{"version": "99.0.0"}', encoding="utf-8")
            (root / "runtime" / "state").mkdir(parents=True)
            (root / "runtime" / "state" / "active.json").write_text(
                json.dumps({"version": "99.0.0", "source": "volume", "path": str(release), "generation": 1}),
                encoding="utf-8",
            )
            probe = (
                "import runpy, sys\n"
                f"manage = runpy.run_path({str(target / 'manage.py')!r}, run_name='manage')\n"
                "manage['_activate_runtime_release']()\n"
                "import os, dlux\n"
                "print(dlux.__version__, dlux.__file__, os.environ['PYTHONPATH'].split(os.pathsep)[0])\n"
            )
            env = dict(
                os.environ,
                DLUX_UPDATE_RUNTIME_ROOT=str(root / "runtime"),
                PYTHONPATH=str(Path(__file__).resolve().parents[2]),
            )
            env.pop("DLUX_BAKED_VERSION", None)
            output = subprocess.run(
                [sys.executable, "-c", probe], env=env, capture_output=True, text=True, check=True,
            ).stdout.split()
            self.assertEqual(output[0], "99.0.0")
            self.assertTrue(output[1].startswith(str(release.resolve())))
            self.assertEqual(output[2], str(release.resolve()))

    def test_startapp_creates_expected_files(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "manage.py").write_text(MANAGE_TEMPLATE, encoding="utf-8")
            project_package = root / "config"
            project_package.mkdir()
            (project_package / "__init__.py").write_text("", encoding="utf-8")
            (project_package / "settings.py").write_text(SETTINGS_TEMPLATE, encoding="utf-8")
            (project_package / "urls.py").write_text(URLS_TEMPLATE, encoding="utf-8")

            old_cwd = Path.cwd()
            os.chdir(root)
            try:
                exit_code = main(["startapp", "inventory"])
            finally:
                os.chdir(old_cwd)

            self.assertEqual(exit_code, 0)
            self.assertTrue((root / "inventory" / "models.py").exists())
            self.assertTrue((root / "inventory" / "translations.py").exists())
            self.assertTrue((root / "inventory" / "tests" / "test_inventory.py").exists())

            views_contents = (root / "inventory" / "views.py").read_text(encoding="utf-8")
            tables_contents = (root / "inventory" / "tables.py").read_text(encoding="utf-8")
            list_template_contents = (root / "inventory" / "templates" / "inventory" / "example_record_list.html").read_text(encoding="utf-8")
            readme_contents = (root / "inventory" / "README.md").read_text(encoding="utf-8")
            translations_contents = (root / "inventory" / "translations.py").read_text(encoding="utf-8")
            self.assertIn("LoginRequiredMixin", views_contents)
            self.assertIn("PermissionRequiredMixin", views_contents)
            self.assertIn('permission_required = "inventory.view_inventoryrecord"', views_contents)
            self.assertIn('permission_required = "inventory.add_inventoryrecord"', views_contents)
            self.assertIn('permission_required = "inventory.change_inventoryrecord"', views_contents)
            self.assertIn('permission_required = "inventory.delete_inventoryrecord"', views_contents)
            self.assertIn("_scope_filtered_queryset", views_contents)
            self.assertIn("log_user_action", views_contents)
            self.assertIn('reverse("modal_manager", args=[app_label, model_name, record.pk]) + "?action=view"', tables_contents)
            self.assertIn('"event": "dlux:dynamic_modal:open"', tables_contents)
            self.assertIn('order_by = ("-created_at",)', tables_contents)
            self.assertNotIn('order_by', views_contents)
            self.assertIn("{% url 'modal_manager' 'inventory' 'InventoryRecord' 'new' %}", list_template_contents)
            self.assertIn('data-dynamic-modal=', list_template_contents)
            self.assertIn("Dynamic Modal Example", readme_contents)
            self.assertIn("DLUX_STRINGS", translations_contents)

    def test_register_updates_settings_and_urls_idempotently(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "manage.py").write_text(MANAGE_TEMPLATE, encoding="utf-8")
            project_package = root / "config"
            project_package.mkdir()
            (project_package / "__init__.py").write_text("", encoding="utf-8")
            settings_path = project_package / "settings.py"
            urls_path = project_package / "urls.py"
            settings_path.write_text(SETTINGS_TEMPLATE, encoding="utf-8")
            urls_path.write_text(URLS_TEMPLATE, encoding="utf-8")

            _register_app(root, "inventory")
            _register_app(root, "inventory")

            settings_contents = settings_path.read_text(encoding="utf-8")
            urls_contents = urls_path.read_text(encoding="utf-8")

            self.assertEqual(settings_contents.count('"inventory",'), 1)
            self.assertIn("# DjangoLux generated apps start", settings_contents)
            self.assertEqual(urls_contents.count('namespace="inventory"'), 1)
            self.assertIn("from django.urls import include, path", urls_contents)


class TemplatePackagingTests(unittest.TestCase):
    """Every template must be declared as package data.

    Today `include-package-data = true` and `MANIFEST.in`'s
    `recursive-include dlux *` are what actually put the templates in the wheel,
    so the package-data declaration is belt-and-braces. This guard keeps that
    second belt honest: if `include-package-data` is turned off or MANIFEST.in
    is narrowed, package-data becomes the mechanism, and an uncovered template
    then breaks `startproject` only for someone who installed the wheel — never
    in the source tree, and never in this suite.
    """

    def _globs(self):
        import tomllib

        root = Path(__file__).resolve().parents[2]
        data = tomllib.loads((root / 'pyproject.toml').read_text(encoding='utf-8'))
        return root, data['tool']['setuptools']['package-data']

    def test_every_template_on_disk_is_covered_by_a_package_data_glob(self):
        root, package_data = self._globs()
        uncovered = []
        for path in sorted((root / 'dlux' / 'scaffold' / 'templates').rglob('*.tmpl')):
            relative = path.relative_to(root / 'dlux' / 'scaffold')
            if not any(fnmatchcase(relative.as_posix(), pattern)
                       for pattern in package_data.get('dlux.scaffold', [])):
                uncovered.append(str(relative))

        self.assertEqual(uncovered, [], 'Template(s) not declared as package data: '
                                        + ', '.join(uncovered))

    def test_the_templates_directory_is_inside_the_scaffold_package(self):
        """TEMPLATES_ROOT is derived from the module file, so a move must update it."""
        from dlux.scaffold import TEMPLATES_ROOT

        self.assertTrue(TEMPLATES_ROOT.is_dir())
        self.assertEqual(TEMPLATES_ROOT.name, 'templates')
        self.assertEqual(TEMPLATES_ROOT.parent.name, 'scaffold')
        self.assertTrue(any(TEMPLATES_ROOT.rglob('*.tmpl')))

    def test_the_declared_package_owns_the_templates(self):
        """package-data is keyed by package; a template outside it is never shipped."""
        _root, package_data = self._globs()

        self.assertIn('dlux.scaffold', package_data)
        for pattern in package_data['dlux.scaffold']:
            self.assertTrue(pattern.startswith('templates/'), pattern)


class InitContainerTests(unittest.TestCase):
    """The boot chain now rests on Compose primitives, so assert them as Compose
    resolves them — not as substrings. `docker compose config` is the authority
    on whether `pre_start` is even accepted, and it is skipped when the binary is
    absent or too old rather than silently passing."""

    MINIMUM_COMPOSE = (5, 3, 0)

    @classmethod
    def setUpClass(cls):
        import shutil
        import subprocess

        cls.compose_version = None
        if not shutil.which("docker"):
            return
        probe = subprocess.run(["docker", "compose", "version", "--short"],
                               capture_output=True, text=True)
        if probe.returncode != 0:
            return
        raw = probe.stdout.strip().lstrip("v").split("-")[0]
        try:
            cls.compose_version = tuple(int(p) for p in raw.split(".")[:3])
        except ValueError:
            cls.compose_version = None

    def setUp(self):
        if self.compose_version is None:
            self.skipTest("docker compose is not available to validate the generated file")
        if self.compose_version < self.MINIMUM_COMPOSE:
            self.skipTest(
                f"docker compose {'.'.join(map(str, self.compose_version))} predates "
                f"pre_start ({'.'.join(map(str, self.MINIMUM_COMPOSE))})"
            )

    def _resolved(self, env=None):
        import json
        import os
        import subprocess
        import tempfile

        target = Path(tempfile.mkdtemp()) / "demo"
        create_project("demo", str(target), image="demo:latest",
                       repo="acme/demo", interactive=False)
        environment = dict(os.environ)
        environment.update(env or {})
        result = subprocess.run(
            ["docker", "compose", "config", "--format", "json"],
            cwd=str(target), capture_output=True, text=True, env=environment,
        )
        self.assertEqual(result.returncode, 0,
                         f"generated compose.yml is not valid:\n{result.stderr}")
        return json.loads(result.stdout)

    def test_the_generated_file_is_valid_to_compose_itself(self):
        services = self._resolved()["services"]
        self.assertIn("worker", services)
        self.assertNotIn("celery", services)

    def test_the_init_containers_are_declared_on_the_worker(self):
        services = self._resolved()["services"]

        self.assertIn("pre_start", services["worker"])
        self.assertNotIn("pre_start", services["web"])

    def test_they_run_reconcile_then_migrate_in_that_order(self):
        """Reconcile resets a stale pinned release; migrating first would run
        against exactly the release it exists to step away from."""
        steps = self._resolved()["services"]["worker"]["pre_start"]
        rendered = [" ".join(step["command"]) for step in steps]

        self.assertEqual(len(rendered), 2)
        self.assertIn("dlux_reconcile", rendered[0])
        self.assertIn("migrator", rendered[1])

    def test_every_step_bypasses_the_boot_gate(self):
        """A step inherits the entrypoint, whose gate waits on these migrations."""
        for step in self._resolved()["services"]["worker"]["pre_start"]:
            with self.subTest(command=step["command"][-1][:40]):
                self.assertEqual(step.get("environment", {}).get("DLUX_BOOT_GATE"), "off")

    def test_migrator_flags_reach_the_step(self):
        steps = self._resolved({"DLUX_MIGRATOR_FLAGS": "-mm -a inventory"})[
            "services"]["worker"]["pre_start"]

        self.assertIn("-mm -a inventory", " ".join(steps[1]["command"]))

    def test_absent_flags_leave_a_bare_migrator(self):
        steps = self._resolved({"DLUX_MIGRATOR_FLAGS": ""})["services"]["worker"]["pre_start"]
        rendered = " ".join(steps[1]["command"])

        self.assertIn("manage.py migrator", rendered)
        for flag in ("-mm", "-nm", "-a"):
            self.assertNotIn(flag, rendered)

    def test_the_steps_inherit_the_project_image(self):
        """They must run the project's code, not some other image."""
        resolved = self._resolved()
        expected = resolved["services"]["worker"]["image"]

        for step in resolved["services"]["worker"]["pre_start"]:
            self.assertEqual(step.get("image"), expected)


class ComposeResidentCommandTests(unittest.TestCase):
    """Composer's CLI is nested: `agent run ...` and `executor run ...`. The flat
    `agent --flag` form exits with the usage text, so the service restart-loops and
    the stack has no update path (`composer check` fails `resident-commands`)."""

    ROLES = {"composer-agent": "agent", "composer-executor": "executor"}

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        target = create_project(
            "demo_project", Path(self._tmp.name) / "demo_project", image="acme/demo"
        )
        self.compose = (target / "compose.yml").read_text(encoding="utf-8")

    def _command(self, service):
        body = self.compose.partition("\nservices:\n")[2].partition("\nvolumes:\n")[0]
        block = re.search(
            rf"^  {re.escape(service)}:\s*$(.*?)(?=^  [A-Za-z][\w-]*:\s*$|\Z)",
            body, re.MULTILINE | re.DOTALL,
        )
        self.assertIsNotNone(block, f"{service} is not in the generated compose.yml")
        listing = re.search(r"^    command:\s*$((?:\n      - .*)+)", block.group(1), re.MULTILINE)
        self.assertIsNotNone(listing, f"{service} has no list-form command")
        return [item.strip().strip('"') for item in re.findall(r"^      - (.*)$", listing.group(1), re.MULTILINE)]

    def test_resident_services_start_with_their_role_then_run(self):
        for service, role in self.ROLES.items():
            with self.subTest(service=service):
                self.assertEqual(self._command(service)[:2], [role, "run"])

    def test_the_flags_follow_the_run_subcommand(self):
        for service in self.ROLES:
            with self.subTest(service=service):
                rest = self._command(service)[2:]
                self.assertTrue(rest and rest[0].startswith("--"), rest)


class ComposeNetworkTopologyTests(unittest.TestCase):
    """The generated Compose file segregates traffic into four networks. Substring
    assertions cannot catch a service attached to the wrong one, so parse the
    service -> networks map and assert it against the stack contract — the same
    spec Composer's drift-diff checks a deployed compose.yml against."""

    def setUp(self):
        from dlux.contracts import stack as stack_contract

        self.contract = stack_contract.load_contract()
        self.stack_contract = stack_contract
        # Project-only services (celery on a stack migrated from schema 4) are in
        # the contract so Composer recognises them; the scaffold never makes them.
        self.PROJECT_ONLY = {n for n, spec in self.contract["services"].items() if spec.get("project_only")}
        self.EGRESS_SERVICES = set(self.contract["invariants"]["egress_services"])
        self.INTERNAL_ONLY_SERVICES = set(self.contract["invariants"]["internal_only_services"]) - self.PROJECT_ONLY
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        target = create_project(
            "demo_project", Path(self._tmp.name) / "demo_project", image="acme/demo"
        )
        self.compose = (target / "compose.yml").read_text(encoding="utf-8")
        self.attachments = self._parse_service_networks(self.compose)

    def test_scaffold_matches_the_stack_contract(self):
        """One assertion covering the whole service -> network map, so the
        scaffold and Composer's drift-diff are checked against the same source."""
        self.assertEqual(self.stack_contract.diff_attachments(self.contract, self.attachments), [])

    @staticmethod
    def _parse_service_networks(compose):
        """{service: {networks}} for the active (uncommented) services."""
        body = compose.partition("\nservices:\n")[2].partition("\nvolumes:\n")[0]
        attachments = {}
        service = None
        in_networks = False
        for line in body.splitlines():
            header = re.match(r"^  ([A-Za-z][\w-]*):\s*$", line)
            if header:
                service = header.group(1)
                attachments[service] = set()
                in_networks = False
            elif re.match(r"^    \S", line):
                in_networks = line.strip() == "networks:"
            elif in_networks and service:
                item = re.match(r"^      - (\S+)\s*$", line)
                if item:
                    attachments[service].add(item.group(1))
        return attachments

    @staticmethod
    def _parse_restart_labels(compose):
        """{service: 'safe'|'protected'} from each service's org.dlux.restart label."""
        body = compose.partition("\nservices:\n")[2].partition("\nvolumes:\n")[0]
        service = None
        labels = {}
        for line in body.splitlines():
            header = re.match(r"^  ([A-Za-z][\w-]*):\s*$", line)
            if header:
                service = header.group(1)
                continue
            match = re.match(r'^\s+org\.dlux\.restart:\s*"(safe|protected)"\s*$', line)
            if match and service:
                labels[service] = match.group(1)
        return labels

    def test_restart_labels_match_the_contract(self):
        expected = {name: spec["restart"] for name, spec in self.contract["services"].items()
                    if name not in self.PROJECT_ONLY}
        self.assertEqual(self._parse_restart_labels(self.compose), expected)

    def test_safe_restart_label_matches_the_composer_restart_env(self):
        """The label is the new source of truth; it must agree with the existing
        COMPOSER_AGENT_RESTART_SERVICES env so the two never drift while Composer
        migrates from the hardcoded list to reading labels."""
        env_line = re.search(r'COMPOSER_AGENT_RESTART_SERVICES:\s*"([^"]*)"', self.compose)
        self.assertIsNotNone(env_line)
        env_restart = {s for s in env_line.group(1).split(",") if s}
        safe = {name for name, cls in self._parse_restart_labels(self.compose).items() if cls == "safe"}
        self.assertEqual(safe, env_restart)

    def test_declared_networks_are_exactly_the_four_standard_ones(self):
        declared = set(
            re.findall(
                r"^  ([a-z_]+):$", self.compose.partition("\nnetworks:\n")[2], re.MULTILINE
            )
        )
        self.assertEqual(declared, set(self.contract["networks"]))
        for name, spec in self.contract["networks"].items():
            if spec.get("internal"):
                self.assertIn(f"  {name}:\n    internal: true", self.compose)

    def test_every_service_is_attached_to_a_declared_network(self):
        declared = set(self.contract["networks"])
        for service, networks in self.attachments.items():
            self.assertTrue(networks, f"{service} joins no network")
            self.assertLessEqual(networks, declared, service)

    def test_only_the_proxy_is_on_frontend_and_publishes_ports(self):
        on_frontend = {s for s, n in self.attachments.items() if "frontend" in n}
        self.assertEqual(on_frontend, set(self.contract["invariants"]["ingress_services"]))
        body = self.compose.partition("\nservices:\n")[2].partition("\nvolumes:\n")[0]
        service = None
        publishing = set()
        for line in body.splitlines():
            header = re.match(r"^  ([A-Za-z][\w-]*):\s*$", line)
            if header:
                service = header.group(1)
            elif line.strip() == "ports:" and service:
                publishing.add(service)
        expected_publishers = {
            name for name, spec in self.contract["services"].items() if spec.get("publishes_ports")
        }
        self.assertEqual(publishing, expected_publishers)

    def test_frontend_and_egress_stay_disjoint(self):
        """The two bridges only buy isolation while no service bridges them."""
        self.assertTrue(self.contract["invariants"]["frontend_egress_disjoint"])
        for service, networks in self.attachments.items():
            self.assertFalse({"frontend", "egress"} <= networks, service)

    def test_egress_is_limited_to_services_that_need_the_internet(self):
        on_egress = {s for s, n in self.attachments.items() if "egress" in n}
        self.assertEqual(on_egress, self.EGRESS_SERVICES)

    def test_application_services_have_no_internet_route(self):
        for service in self.INTERNAL_ONLY_SERVICES:
            self.assertEqual(self.attachments[service], {"internal"}, service)

    def test_docker_proxy_path_is_isolated(self):
        self.assertNotIn("docker-socket-proxy", self.attachments)
        self.assertEqual(self.attachments["composer-agent"], {"egress", "docker_proxy"})
        # The executor holds the real socket but is kept off egress (isolated).
        self.assertEqual(self.attachments["composer-executor"], {"docker_proxy"})
        socket = self.contract["invariants"]["docker_socket"]
        # Parse each service's raw /var/run/docker.sock mount and its access mode.
        # A raw socket mount on the network-facing agent would hand it host root;
        # only the executor (rw) may mount it.
        body = self.compose.partition("\nservices:\n")[2].partition("\nvolumes:\n")[0]
        service = None
        mounts = {}
        for line in body.splitlines():
            header = re.match(r"^  ([A-Za-z][\w-]*):\s*$", line)
            if header:
                service = header.group(1)
                continue
            match = re.match(r"^\s+- /var/run/docker\.sock:/var/run/docker\.sock:(rw|ro)\s*$", line)
            if match and service:
                mounts[service] = match.group(1)
        self.assertEqual(set(mounts), set(socket["allowed_services"]))
        self.assertEqual(mounts, socket["access"])
        self.assertNotIn("composer-agent", mounts)  # no raw socket on the agent

    def test_the_agent_does_not_see_the_secrets_folder(self):
        agent = self.compose.partition("\n  composer-agent:\n")[2].partition("# DjangoLux Composer agent end")[0]
        executor = self.compose.partition("\n  composer-executor:\n")[2].partition("\n  composer-agent:\n")[0]
        self.assertIn('- type: tmpfs\n        target: "${PWD}/.secrets"\n', agent)
        self.assertLess(agent.index('"${PWD}:${PWD}:ro"'), agent.index('"${PWD}/.secrets"'))
        # composer-executor deploys, and reads the file.
        self.assertNotIn("tmpfs", executor)

    def test_runtime_volume_read_write_split_matches_the_contract(self):
        """dlux_runtime is read/write only for the updater and agent; every other
        mount is read-only, so a compromised web/proxy cannot rewrite the active
        release pointer or staged wheels."""
        rule = self.contract["invariants"]["runtime_volume"]
        volume = rule["volume"]
        body = self.compose.partition("\nservices:\n")[2].partition("\nvolumes:\n")[0]
        service = None
        rw, ro = set(), set()
        for line in body.splitlines():
            header = re.match(r"^  ([A-Za-z][\w-]*):\s*$", line)
            if header:
                service = header.group(1)
                continue
            mount = re.match(rf"^\s+- {volume}:/opt/dlux-runtime:(rw|ro)\s*$", line)
            if mount and service:
                (rw if mount.group(1) == "rw" else ro).add(service)
        self.assertEqual(rw, set(rule["read_write_services"]) - self.PROJECT_ONLY)
        self.assertEqual(ro, set(rule["read_only_services"]))

    def test_contract_env_keys_and_volumes_match_the_scaffold(self):
        env = (Path(self._tmp.name) / "demo_project" / ".secrets" / ".env").read_text(encoding="utf-8")
        env_keys = {line.partition("=")[0] for line in env.splitlines() if "=" in line and not line.startswith("#")}
        self.assertEqual(set(self.contract["env_keys"]), env_keys)
        declared_volumes = set(re.findall(
            r"^  ([a-z_]+):$", self.compose.partition("\nvolumes:\n")[2].partition("\nnetworks:\n")[0], re.MULTILINE
        ))
        self.assertEqual(set(self.contract["volumes"]), declared_volumes)


    def test_every_stack_file_is_stamped_with_the_contract_schema(self):
        from dlux.contracts import stack as stack_contract

        root = Path(self._tmp.name) / "demo_project"
        stamped = [
            "compose.yml", "compose.dev.yml", "Dockerfile", "entrypoint.sh", "gunicorn.py",
            ".secrets/.env", ".proxy/Caddyfile", ".proxy/default.conf.template",
        ]
        for relative in stamped:
            text = (root / relative).read_text(encoding="utf-8")
            self.assertEqual(stack_contract.read_stamp(text), self.contract["schema_version"], relative)
        self.assertIn(
            f'{stack_contract.STACK_SCHEMA_ENV}: "{self.contract["schema_version"]}"',
            self.compose.partition("\nservices:\n")[0],
        )


class DockerfileMountPointTests(unittest.TestCase):
    """A named volume Docker creates on the first start copies its mount point's
    mode from the image. Left to Docker, `static` starts root 0755 and the
    runtime volume has no mount point in the image at all, so a non-root image
    (USER 10001:0) cannot write to either and the entrypoint gate exits 78. The
    mount points are read from the generated compose.yml, so a new mount on an
    app container cannot be left out of the Dockerfile."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = create_project(
            "demo_project", Path(self._tmp.name) / "demo_project", image="acme/demo"
        )
        self.compose = (root / "compose.yml").read_text(encoding="utf-8")
        self.dockerfile = (root / "Dockerfile").read_text(encoding="utf-8")

    @staticmethod
    def _app_mounts(compose):
        """({services running the project image}, {container paths they mount})."""
        body = compose.partition("\nservices:\n")[2].partition("\nvolumes:\n")[0]
        images, mounts = {}, {}
        service, in_volumes = None, False
        for line in body.splitlines():
            header = re.match(r"^  ([A-Za-z][\w-]*):\s*$", line)
            if header:
                service = header.group(1)
                mounts[service] = set()
                in_volumes = False
                continue
            key = re.match(r"^    ([A-Za-z_]+):\s*(.*?)\s*$", line)
            if key and service:
                in_volumes = key.group(1) == "volumes"
                if key.group(1) == "image":
                    images[service] = key.group(2)
                continue
            item = re.match(r"^      - (\S+)\s*$", line)
            if item and in_volumes:
                mounts[service].add(item.group(1).strip('"').split(":")[1].rstrip("/"))
        services = {name for name, image in images.items() if image == images["web"]}
        return services, set().union(*(mounts[name] for name in services))

    @staticmethod
    def _instructions(dockerfile):
        joined = re.sub(r"\\\n", " ", dockerfile)
        return [
            " ".join(line.split()) for line in joined.splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]

    def _preparation(self):
        runs = [
            line for line in self._instructions(self.dockerfile)
            if line.startswith("RUN ") and "mkdir" in line.split()
        ]
        self.assertEqual(len(runs), 1, runs)
        commands = {}
        for command in runs[0][len("RUN "):].split("&&"):
            name, *arguments = command.split()
            commands[name] = arguments
        return runs[0], commands

    def test_the_parser_reads_the_app_containers_mounts(self):
        services, mounts = self._app_mounts(self.compose)

        self.assertLessEqual({"web", "worker", "smtp-relay", "ocr"}, services)
        self.assertNotIn("composer-agent", services)
        self.assertLessEqual({"/app/staticfiles", "/opt/dlux-runtime"}, mounts)

    def test_every_app_mount_point_is_created(self):
        _, mounts = self._app_mounts(self.compose)
        _, commands = self._preparation()

        self.assertEqual(commands["mkdir"][:1], ["-p"])
        self.assertEqual(set(commands["mkdir"][1:]), mounts)

    def test_every_app_mount_point_is_group_root_and_group_writable(self):
        _, mounts = self._app_mounts(self.compose)
        _, commands = self._preparation()

        self.assertEqual(commands.get("chgrp", [])[:1], ["0"])
        self.assertEqual(set(commands["chgrp"][1:]), mounts)
        self.assertIn(commands.get("chmod", [""])[0], ("g+rwX", "g=u"))
        self.assertEqual(set(commands["chmod"][1:]), mounts)

    def test_the_preparation_runs_before_any_user_switch(self):
        instructions = self._instructions(self.dockerfile)
        position = instructions.index(self._preparation()[0])

        for index, line in enumerate(instructions):
            if line.split()[0] == "USER":
                self.assertLess(position, index, line)

    def test_the_file_permissions_docs_show_the_scaffold_preparation(self):
        docs = Path(__file__).resolve().parents[2] / "docs" / "deployment-configuration.md"
        if not docs.exists():
            self.skipTest("source documentation is not installed")
        section = docs.read_text(encoding="utf-8").partition("\n## File permissions\n")[2]
        section = section.partition("\n## ")[0]
        shown = [
            line
            for block in re.findall(r"```dockerfile\n(.*?)```", section, re.DOTALL)
            for line in self._instructions(block)
        ]

        self.assertIn(self._preparation()[0], shown)
        self.assertIn("USER 10001:0", shown)
        self.assertLess(shown.index(self._preparation()[0]), shown.index("USER 10001:0"))


class StackContractTests(unittest.TestCase):
    """The contract is the shared spec; its diff helper is what Composer mirrors,
    so its behaviour is pinned here."""

    def setUp(self):
        from dlux.contracts import stack as stack_contract

        self.stack_contract = stack_contract
        self.contract = stack_contract.load_contract()

    def _expected_attachments(self):
        return {name: set(spec["networks"]) for name, spec in self.contract["services"].items()}

    def test_load_stamps_the_running_version(self):
        from dlux import __version__

        self.assertEqual(self.contract["dlux_version"], __version__)
        # 2: service command_module / retired_command_modules, so Composer can
        # check and fix retired entrypoints. 3: the maintenance page moved into
        # the Composer image (no .proxy/maintenance.html bind mount). 4: stored
        # files are private; the proxy asks /sys/files/media-access/ first.
        # 5: DjangoLux's tasks run in a `worker` service (dlux_worker), which
        # takes over the init containers and runtime writes; celery is optional
        # and project-only. 6: the proxy sends the files the app has approved.
        self.assertEqual(self.contract["schema_version"], 6)

    def test_read_stamp_spellings(self):
        read = self.stack_contract.read_stamp
        self.assertEqual(read('x:\n  DLUX_STACK_SCHEMA: "3"\n'), 3)
        self.assertEqual(read('LABEL org.dlux.stack-schema="4"'), 4)
        self.assertEqual(read("#!/bin/sh\n# dlux stack schema 5\n"), 5)
        self.assertEqual(read("<!-- dlux stack schema 6 -->"), 6)
        self.assertIsNone(read("# composer-wrapper: 3\n"))
        self.assertIsNone(read(""))
        self.assertEqual(self.stack_contract.stack_schema(), self.contract["schema_version"])

    def test_contract_is_internally_consistent(self):
        declared = set(self.contract["networks"])
        for name, spec in self.contract["services"].items():
            self.assertLessEqual(set(spec["networks"]), declared, name)
        inv = self.contract["invariants"]
        # The role lists must agree with the per-service network map.
        egress = {n for n, s in self.contract["services"].items() if "egress" in s["networks"]}
        internal_only = {n for n, s in self.contract["services"].items() if s["networks"] == ["internal"]}
        self.assertEqual(set(inv["egress_services"]), egress)
        self.assertEqual(set(inv["internal_only_services"]), internal_only)
        # Every service declares a restart class, and the restart invariant lists
        # agree with the per-service classes.
        for name, spec in self.contract["services"].items():
            self.assertIn(spec.get("restart"), {"safe", "protected"}, name)
        safe = {n for n, s in self.contract["services"].items() if s["restart"] == "safe"}
        protected = {n for n, s in self.contract["services"].items() if s["restart"] == "protected"}
        self.assertEqual(set(inv["restart"]["safe"]), safe)
        self.assertEqual(set(inv["restart"]["protected"]), protected)
        self.assertEqual(inv["restart"]["label"], "org.dlux.restart")

    def test_diff_is_empty_when_the_map_matches(self):
        self.assertEqual(
            self.stack_contract.diff_attachments(self.contract, self._expected_attachments()), []
        )

    def test_diff_flags_a_misattached_service(self):
        bad = self._expected_attachments()
        bad["web"] = {"egress", "internal"}
        drift = self.stack_contract.diff_attachments(self.contract, bad)
        self.assertTrue(any("web" in line for line in drift))

    def test_diff_flags_a_missing_service(self):
        bad = self._expected_attachments()
        del bad["composer-agent"]
        drift = self.stack_contract.diff_attachments(self.contract, bad)
        self.assertTrue(any("composer-agent" in line and "missing" in line for line in drift))

    def test_diff_flags_an_undeclared_network(self):
        bad = self._expected_attachments()
        bad["web"] = {"internal", "rogue_net"}
        drift = self.stack_contract.diff_attachments(self.contract, bad)
        self.assertTrue(any("rogue_net" in line for line in drift))

    def test_diff_flags_a_sidecar_bridging_frontend_and_egress(self):
        """Even a project's own extra service must not collapse ingress/egress
        isolation by joining both public bridges."""
        bad = self._expected_attachments()
        bad["my-sidecar"] = {"frontend", "egress"}
        drift = self.stack_contract.diff_attachments(self.contract, bad)
        self.assertTrue(any("my-sidecar" in line and "disjoint" in line for line in drift))

    def test_diff_ignores_extra_services(self):
        """A project may run its own sidecars; only contract services are checked."""
        extended = self._expected_attachments()
        extended["my-worker"] = {"internal"}
        self.assertEqual(self.stack_contract.diff_attachments(self.contract, extended), [])

    def test_removed_services_are_listed(self):
        removed = self.contract["removed_services"]
        self.assertIn("db-backup", removed)
        self.assertIn("pgadmin", removed)
        self.assertIn("docker-socket-proxy", removed)
        # A removed service must not also be a live service.
        self.assertFalse(set(removed) & set(self.contract["services"]))

    def test_only_composer_executor_reaches_the_docker_socket(self):
        socket = self.contract["invariants"]["docker_socket"]
        self.assertEqual(socket["allowed_services"], ["composer-executor"])
        self.assertEqual(socket["access"], {"composer-executor": "rw"})
        self.assertNotIn("tolerated", socket)
        self.assertNotIn("docker-socket-proxy", self.contract["invariants"]["restart"]["protected"])

    def test_removed_services_present_flags_leftovers(self):
        advisories = self.stack_contract.removed_services_present(
            self.contract, ["web", "db", "pgadmin", "db-backup", "my-worker"]
        )
        self.assertEqual(len(advisories), 2)
        self.assertTrue(any("pgadmin" in a for a in advisories))
        self.assertTrue(any("db-backup" in a for a in advisories))
        # A project's own sidecar is not a removed service, so it isn't flagged.
        self.assertFalse(any("my-worker" in a for a in advisories))

    def test_removed_services_present_is_empty_for_a_current_stack(self):
        self.assertEqual(
            self.stack_contract.removed_services_present(self.contract, list(self.contract["services"])),
            [],
        )


class ProjectReleaseScaffoldTests(unittest.TestCase):
    """A generated project must be releasable without hand-rolling the pipeline,
    and must not default to an image reference that exists in no registry
    without saying so."""

    def _project(self, tmp_dir, **kwargs):
        return create_project("demo_project", Path(tmp_dir) / "demo_project", **kwargs)

    def test_release_pipeline_is_generated(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            target = self._project(tmp_dir, image="acme/demo", repo="acme/demo-app")
            self.assertTrue((target / "release-manifest.json").exists())
            self.assertTrue((target / ".github" / "workflows" / "release.yml").exists())
            self.assertTrue((target / "tools" / "validate_project_release_manifest.py").exists())

            workflow = (target / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
            self.assertIn("IMAGE: acme/demo", workflow)
            self.assertIn("python3 tools/validate_project_release_manifest.py", workflow)
            self.assertIn("DLUX_BAKED_VERSION=", workflow)
            self.assertIn("DLUX_PROJECT_RELEASE_MANIFEST=", workflow)
            # GitHub expression syntax must survive scaffold rendering.
            self.assertIn("${{ secrets.DOCKERHUB_TOKEN }}", workflow)

    def test_image_option_drives_every_reference(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            target = self._project(tmp_dir, image="acme/demo:stable", repo="acme/demo-app")

            env = (target / ".secrets" / ".env").read_text(encoding="utf-8")
            self.assertIn("WEB_IMAGE=acme/demo:stable", env)

            compose = (target / "compose.yml").read_text(encoding="utf-8")
            self.assertNotIn("demo_project:latest", compose)
            # +1 vs pre-executor: composer-executor also carries a WEB_IMAGE default.
            # The dlux-updater service was retired into worker; the ocr service
            # (1.15) runs on the project image like smtp-relay, so it counts too.
            self.assertEqual(compose.count("acme/demo:stable"), 8)
            workflow = (target / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
            self.assertIn("${{ env.IMAGE }}:stable", workflow)

    def test_repo_option_sets_the_release_url(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            target = self._project(
                tmp_dir, image="acme/demo", repo="https://github.com/acme/demo-app.git"
            )
            manifest = json.loads((target / "release-manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(
                manifest["release_url"],
                "https://github.com/acme/demo-app/releases/tag/v0.1.0",
            )
            self.assertEqual(manifest["schema_version"], 1)
            self.assertEqual(manifest["version"], "0.1.0")

    def test_omitted_repo_leaves_an_obvious_placeholder(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            target = self._project(tmp_dir, image="acme/demo")
            manifest = json.loads((target / "release-manifest.json").read_text(encoding="utf-8"))
            self.assertIn("OWNER/REPO", manifest["release_url"])
            self.assertNotIn("github.com//", manifest["release_url"])

    def test_settings_reports_the_version_from_the_manifest(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            target = self._project(tmp_dir, image="acme/demo")
            settings = (target / "config" / "settings.py").read_text(encoding="utf-8")
            self.assertIn("get_project_version", settings)
            self.assertIn("DLUX_APP_VERSION = get_project_version(BASE_DIR)", settings)

    def test_generated_validator_accepts_its_own_manifest(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            target = self._project(tmp_dir, image="acme/demo", repo="acme/demo-app")
            output = target / "gh-output.txt"
            completed = subprocess.run(
                [sys.executable, "tools/validate_project_release_manifest.py"],
                cwd=target,
                capture_output=True,
                text=True,
                env={
                    **os.environ,
                    "GITHUB_REF_NAME": "v0.1.0",
                    "GITHUB_REPOSITORY": "acme/demo-app",
                    "GITHUB_OUTPUT": str(output),
                },
            )
            self.assertEqual(completed.returncode, 0, completed.stderr or completed.stdout)
            emitted = output.read_text(encoding="utf-8")
            self.assertIn("label=base64:", emitted)
            self.assertIn(f"dlux_version={__version__}", emitted)

    def test_generated_validator_rejects_a_mismatched_tag(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            target = self._project(tmp_dir, image="acme/demo", repo="acme/demo-app")
            completed = subprocess.run(
                [sys.executable, "tools/validate_project_release_manifest.py"],
                cwd=target,
                capture_output=True,
                text=True,
                env={
                    **os.environ,
                    "GITHUB_REF_NAME": "v9.9.9",
                    "GITHUB_REPOSITORY": "acme/demo-app",
                },
            )
            self.assertEqual(completed.returncode, 1)
            self.assertIn("version mismatch", completed.stdout)

    def test_image_reference_parsing(self):
        self.assertEqual(split_image_reference("app"), ("app", "latest"))
        self.assertEqual(split_image_reference("acme/app:stable"), ("acme/app", "stable"))
        # A colon before the final slash is a registry port, not a tag.
        self.assertEqual(
            split_image_reference("registry:5000/acme/app"),
            ("registry:5000/acme/app", "latest"),
        )
        self.assertEqual(
            split_image_reference("registry:5000/acme/app:v2"),
            ("registry:5000/acme/app", "v2"),
        )
        with self.assertRaises(ScaffoldError):
            split_image_reference("")

    def test_repo_slug_validation(self):
        with self.assertRaises(ScaffoldError):
            create_project("demo_project", "/tmp/never-created", repo="not-a-slug")


class FetchMetadataPolicyTests(unittest.TestCase):
    """Both generated proxies refuse what another site's page asks a browser to
    load in the background (Fetch Metadata resource isolation) before it reaches
    the app, and keep static files, public media and the update/maintenance
    routes open to other sites. Composer's fetch-metadata check finds the policy
    by the `cross_site_request` name, so the name is part of the contract."""

    REFUSE_NGINX = "if ($cross_site_request) { return 403; }"
    EXPRESSION = (
        '{header.Sec-Fetch-Site} == "cross-site" && !(method("GET", "HEAD") '
        '&& {header.Sec-Fetch-Mode} == "navigate" '
        '&& !({header.Sec-Fetch-Dest} in ["object", "embed"]))'
    )
    NAVIGATE = {"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}
    NO_CORS_IMAGE = {"Sec-Fetch-Mode": "no-cors", "Sec-Fetch-Dest": "image"}
    CORS = {"Sec-Fetch-Mode": "cors", "Sec-Fetch-Dest": "empty"}
    # (label, method, headers, refused)
    CASES = (
        ("no Sec-Fetch headers", "GET", {}, False),
        ("typed-in navigation", "GET", {"Sec-Fetch-Site": "none", **NAVIGATE}, False),
        ("same-origin fetch", "GET", {"Sec-Fetch-Site": "same-origin", **CORS}, False),
        ("same-origin form post", "POST", {"Sec-Fetch-Site": "same-origin", **NAVIGATE}, False),
        ("same-site image", "GET", {"Sec-Fetch-Site": "same-site", **NO_CORS_IMAGE}, False),
        ("link from another site", "GET", {"Sec-Fetch-Site": "cross-site", **NAVIGATE}, False),
        ("cross-site HEAD navigation", "HEAD", {"Sec-Fetch-Site": "cross-site", **NAVIGATE}, False),
        ("cross-site iframe", "GET",
         {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "iframe"}, False),
        ("cross-site image", "GET", {"Sec-Fetch-Site": "cross-site", **NO_CORS_IMAGE}, True),
        ("cross-site fetch", "GET", {"Sec-Fetch-Site": "cross-site", **CORS}, True),
        ("cross-site form post", "POST", {"Sec-Fetch-Site": "cross-site", **NAVIGATE}, True),
        ("cross-site <object>", "GET",
         {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "object"}, True),
        ("cross-site <embed>", "GET",
         {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "embed"}, True),
        ("cross-site without mode or destination", "GET", {"Sec-Fetch-Site": "cross-site"}, True),
    )

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        target = Path(cls._tmp.name) / "demo"
        create_project("demo", str(target), image="demo:latest", repo="acme/demo", interactive=False)
        cls.proxy = target / ".proxy"
        cls.caddyfile = (cls.proxy / "Caddyfile").read_text(encoding="utf-8")
        cls.nginx = (cls.proxy / "default.conf.template").read_text(encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_caddy_matcher_is_the_web_dev_policy(self):
        match = re.search(r"\t\t@cross_site_request expression <<CEL\n(.*?)\n\t\t\tCEL\n", self.caddyfile, re.S)
        self.assertIsNotNone(match, "the Caddyfile has no @cross_site_request expression matcher")
        self.assertEqual(" ".join(match.group(1).split()), self.EXPRESSION)
        self.assertIn("\n\t\trespond @cross_site_request 403\n", self.caddyfile)

    def test_caddy_policy_sits_after_the_open_routes_and_before_the_app(self):
        policy = self.caddyfile.index("respond @cross_site_request 403")
        for route in ("respond /media/dlux_backups/* 404", "handle /_update/status.json", "handle /_update/log.txt",
                      "handle /_dlux/maintenance/*", "handle /_edge-alive", "handle_path /static/*",
                      "handle @public_media"):
            with self.subTest(open_route=route):
                self.assertLess(self.caddyfile.index(route), policy)
        for route in ("handle /media/* {", "forward_auth web:8000", "handle /health*", "error @maintenance 503",
                      "reverse_proxy web:8000"):
            with self.subTest(app_route=route):
                self.assertGreater(self.caddyfile.index(route), policy)

    def _nginx_rules(self):
        self.assertIn(
            'map "$http_sec_fetch_site:$request_method:$http_sec_fetch_mode:$http_sec_fetch_dest" '
            "$cross_site_request {",
            self.nginx,
        )
        block = self.nginx.split("$cross_site_request {", 1)[1].split("\n}\n", 1)[0]
        self.assertRegex(block, r"\n\s+default\s+0;")
        return re.findall(r'^\s+"~([^"]+)"\s+([01]);$', block, re.M)

    def _nginx_refuses(self, method, headers):
        key = ":".join((headers.get("Sec-Fetch-Site", ""), method,
                        headers.get("Sec-Fetch-Mode", ""), headers.get("Sec-Fetch-Dest", "")))
        for pattern, value in self._nginx_rules():
            if re.search(pattern, key):
                return value == "1"
        return False

    def test_nginx_map_refuses_the_same_requests_as_caddy(self):
        self.assertEqual(len(self._nginx_rules()), 3)
        for label, method, headers, refused in self.CASES:
            with self.subTest(label):
                self.assertEqual(self._nginx_refuses(method, headers), refused)

    def _nginx_location(self, opening):
        start = self.nginx.index(opening)
        return self.nginx[start:self.nginx.index("\n    }\n", start)]

    def test_nginx_refuses_in_the_app_locations_only(self):
        for opening in ("location /media/ {", "location / {", "location /health {"):
            with self.subTest(app_location=opening):
                self.assertIn(self.REFUSE_NGINX, self._nginx_location(opening))
        for opening in ("location /static/ {", "location = /_update/status.json {", "location = /_update/log.txt {",
                        "location ^~ /_dlux/maintenance/ {", "location = /_edge-alive {"):
            with self.subTest(open_location=opening):
                self.assertNotIn("cross_site_request", self._nginx_location(opening))
        public = re.findall(r"location \^~ /media/(?!dlux_backups/)\S+ \{\n.*?\n    \}", self.nginx, re.S)
        self.assertTrue(public)
        for line in public:
            self.assertNotIn("cross_site_request", line)

    def _require_image(self, image):
        if not shutil.which("docker"):
            self.skipTest("docker is not available")
        probe = subprocess.run(["docker", "image", "inspect", image], capture_output=True, text=True)
        if probe.returncode != 0:
            self.skipTest(f"{image} is not available locally (no daemon, or the image was never pulled)")

    def test_caddy_accepts_the_generated_file(self):
        self._require_image("caddy:latest")
        result = subprocess.run(
            ["docker", "run", "--rm", "--pull", "never",
             "-v", f"{self.proxy / 'Caddyfile'}:/etc/caddy/Caddyfile:ro", "caddy:latest",
             "caddy", "validate", "--adapter", "caddyfile", "--config", "/etc/caddy/Caddyfile"],
            capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])

    def test_nginx_accepts_the_generated_template(self):
        self._require_image("nginx:latest")
        result = subprocess.run(
            ["docker", "run", "--rm", "--pull", "never",
             "-e", "NGINX_SERVER_NAME=localhost", "-e", "NGINX_MAX_SIZE=10M", "-e", "NGINX_ENVSUBST_FILTER=NGINX_",
             "-v", f"{self.proxy / 'default.conf.template'}:/etc/nginx/templates/default.conf.template:ro",
             "nginx:latest", "sh", "-c", "/docker-entrypoint.d/20-envsubst-on-templates.sh >/dev/null && nginx -t"],
            capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])

    def test_caddy_refuses_exactly_the_cross_site_background_requests(self):
        """The generated Caddyfile in a real Caddy. `web` points at a closed
        port, so an admitted request ends in the maintenance fallback, never 403."""
        import time
        import urllib.error
        import urllib.request

        self._require_image("caddy:latest")
        name = f"dlux-fetch-metadata-test-{os.getpid()}"
        started = subprocess.run(
            ["docker", "run", "-d", "--rm", "--pull", "never", "--name", name, "--add-host", "web:127.0.0.1",
             "-p", "127.0.0.1::80", "-v", f"{self.proxy / 'Caddyfile'}:/etc/caddy/Caddyfile:ro", "caddy:latest"],
            capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(started.returncode, 0, started.stderr)
        self.addCleanup(subprocess.run, ["docker", "rm", "-f", name], capture_output=True)
        port = subprocess.run(["docker", "port", name, "80/tcp"], capture_output=True, text=True,
                              timeout=30).stdout.split()[0].rsplit(":", 1)[1]

        def status(method, headers, path="/"):
            request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method, headers=headers)
            try:
                with urllib.request.urlopen(request, timeout=10) as response:
                    return response.status
            except urllib.error.HTTPError as exc:
                return exc.code

        deadline = time.monotonic() + 20
        while True:
            try:
                if status("GET", {}, "/_edge-alive") == 200:
                    break
            except OSError:
                pass
            self.assertLess(time.monotonic(), deadline, "Caddy did not start")
            time.sleep(0.2)

        for label, method, headers, refused in self.CASES:
            with self.subTest(label):
                if refused:
                    self.assertEqual(status(method, headers), 403)
                else:
                    self.assertNotEqual(status(method, headers), 403)
        image = {"Sec-Fetch-Site": "cross-site", **self.NO_CORS_IMAGE}
        self.assertEqual(status("GET", image, "/media/private/doc.pdf"), 403)
        self.assertNotEqual(status("GET", image, "/media/public/logo.png"), 403)
        self.assertNotEqual(status("GET", image, "/static/app.css"), 403)


class CaddyHttpsTests(unittest.TestCase):
    """HTTPS ended by the stack's own Caddy: off by default, switched by CADDY_HTTPS."""

    @classmethod
    def setUpClass(cls):
        cls.holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.holder.cleanup)
        target = Path(cls.holder.name) / "demo"
        cls.root = Path(create_project("demo", str(target), image="demo:latest", repo="acme/demo", interactive=False) or target)
        cls.proxy = (cls.root / ".proxy").resolve()

    _require_image = FetchMetadataPolicyTests._require_image

    def _adapted(self, **environment):
        self._require_image("caddy:latest")
        variables = [part for name, value in environment.items() for part in ("-e", f"{name}={value}")]
        result = subprocess.run(
            ["docker", "run", "--rm", "--pull", "never", "--network", "none", *variables,
             "-v", f"{self.proxy / 'Caddyfile'}:/etc/caddy/Caddyfile:ro", "-v", f"{self.proxy / 'sites'}:/etc/caddy/sites:ro",
             "caddy:latest", "caddy", "adapt", "--validate", "--adapter", "caddyfile", "--config", "/etc/caddy/Caddyfile"],
            capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stderr[-1500:])
        apps = json.loads(result.stdout)["apps"]
        server = next(iter(apps["http"]["servers"].values()))
        issuers = [issuer["module"] for policy in (apps.get("tls") or {}).get("automation", {}).get("policies", [])
                   for issuer in policy.get("issuers", [])]
        return server["listen"], server.get("automatic_https"), server["trusted_proxies"].get("ranges", []), issuers

    def test_off_is_plain_http_behind_a_front_proxy(self):
        for environment in ({}, {"CADDY_HTTPS": "off"}):
            listen, automatic, trusted, issuers = self._adapted(**environment)
            self.assertEqual((listen, automatic, issuers), ([":80"], {"disable": True}, []))
            self.assertIn("10.0.0.0/8", trusted)

    def test_on_trusts_nobody_unless_told(self):
        name = {"CADDY_SITE_ADDRESS": "app.example.com"}
        self.assertEqual(self._adapted(CADDY_HTTPS="on", **name), ([":443"], None, [], ["acme"]))
        self.assertEqual(self._adapted(CADDY_HTTPS="internal", **name), ([":443"], None, [], ["internal"]))
        # What the compose file passes for an unset DLUX_FRONT_PROXY does not count here.
        self.assertEqual(self._adapted(CADDY_HTTPS="on", DLUX_FRONT_PROXY="private_ranges", **name)[2], [])
        self.assertEqual(self._adapted(CADDY_HTTPS="on", DLUX_FRONT_PROXY_HTTPS="192.0.2.0/24", **name)[2], ["192.0.2.0/24"])

    def test_the_compose_file_passes_the_switch(self):
        caddy = (self.root / "compose.yml").read_text(encoding="utf-8").partition("\n  caddy:\n")[2].partition("\n  web:\n")[0]
        for line in ('CADDY_HTTPS: "${CADDY_HTTPS:-off}"', 'CADDY_ACME_EMAIL: "${CADDY_ACME_EMAIL:-}"',
                     'DLUX_FRONT_PROXY_HTTPS: "${DLUX_FRONT_PROXY:-}"', "- ./.proxy/sites:/etc/caddy/sites:ro"):
            self.assertIn(line, caddy)

    def test_a_visitor_over_https_cannot_choose_their_address(self):
        """Caddy with its own certificates in front of an echo of what the app would get."""
        import http.client
        import socket
        import ssl
        import time

        self._require_image("caddy:latest")
        suffix = os.getpid()
        network, app, edge = (f"dlux-https-test-{part}-{suffix}" for part in ("net", "web", "caddy"))
        echo = Path(self.holder.name).resolve() / "echo"
        echo.write_text(':8000 {\n\trespond "for={header.X-Forwarded-For} proto={header.X-Forwarded-Proto}"\n}\n', encoding="utf-8")
        (self.proxy / "sites" / "www.caddy").write_text(
            "www.app.test {\n\tredir https://app.test{uri} permanent\n}\n", encoding="utf-8")
        self.addCleanup((self.proxy / "sites" / "www.caddy").unlink)
        run = lambda *arguments: subprocess.run(["docker", *arguments], capture_output=True, text=True, timeout=120)
        self.assertEqual(run("network", "create", network).returncode, 0)
        self.addCleanup(run, "network", "rm", network)
        self.addCleanup(run, "rm", "-f", app, edge)
        started = run("run", "-d", "--pull", "never", "--name", app, "--network", network, "--network-alias", "web",
                      "-v", f"{echo}:/etc/caddy/Caddyfile:ro", "caddy:latest")
        self.assertEqual(started.returncode, 0, started.stderr)
        started = run("run", "-d", "--pull", "never", "--name", edge, "--network", network, "-p", "127.0.0.1::80", "-p",
                      "127.0.0.1::443", "-e", "CADDY_HTTPS=internal", "-e", "CADDY_SITE_ADDRESS=app.test",
                      "-e", "DLUX_FRONT_PROXY=private_ranges", "-v", f"{self.proxy / 'Caddyfile'}:/etc/caddy/Caddyfile:ro",
                      "-v", f"{self.proxy / 'sites'}:/etc/caddy/sites:ro", "caddy:latest")
        self.assertEqual(started.returncode, 0, started.stderr)
        port = {number: run("port", edge, f"{number}/tcp").stdout.split()[0].rsplit(":", 1)[1] for number in (80, 443)}

        context = ssl.create_default_context()
        context.check_hostname, context.verify_mode = False, ssl.CERT_NONE

        def ask(host, number, **headers):
            """Through a TLS connection that names ``host``, as a browser's does."""
            connection = http.client.HTTPConnection("127.0.0.1", int(port[number]), timeout=10)
            if number == 443:
                raw = socket.create_connection(("127.0.0.1", int(port[number])), timeout=10)
                connection.sock = context.wrap_socket(raw, server_hostname=host)
            connection.request("GET", "/x", headers={"Host": host, **headers})
            response = connection.getresponse()
            try:
                return response.status, response.getheader("Location"), response.read().decode()
            finally:
                response.close()
                connection.close()

        deadline = time.monotonic() + 30
        while True:
            try:
                if ask("app.test", 443)[0] == 200:
                    break
            except (OSError, ssl.SSLError):
                pass
            self.assertLess(time.monotonic(), deadline, "Caddy did not start: " + run("logs", edge).stderr[-800:])
            time.sleep(0.2)
        status, _location, body = ask("app.test", 443, **{"X-Forwarded-For": "203.0.113.9", "X-Forwarded-Proto": "http"})
        self.assertEqual(status, 200)
        self.assertNotIn("203.0.113.9", body)
        self.assertTrue(body.endswith("proto=https"), body)
        self.assertEqual(ask("app.test", 80)[:2], (308, "https://app.test/x"))
        self.assertEqual(ask("www.app.test", 443)[:2], (301, "https://app.test/x"))


class CliVersionTests(unittest.TestCase):
    def test_version_flag_prints_version_and_exits_zero(self):
        import contextlib
        import io

        buffer = io.StringIO()
        with self.assertRaises(SystemExit) as ctx, contextlib.redirect_stdout(buffer):
            main(["--version"])
        self.assertEqual(ctx.exception.code, 0)
        self.assertIn(__version__, buffer.getvalue())


if __name__ == "__main__":
    unittest.main()


class GeneratedProjectTestsPassTests(unittest.TestCase):
    """A new project's own tests/test_scaffold.py must pass on the project it ships in."""

    def test_the_generated_scaffold_tests_pass(self):
        import importlib.util

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(create_project("demo", str(Path(tmp) / "demo"), image="demo:latest",
                                       repo="acme/demo", interactive=False) or Path(tmp) / "demo")
            spec = importlib.util.spec_from_file_location("generated_scaffold_tests", root / "tests" / "test_scaffold.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            suite = unittest.defaultTestLoader.loadTestsFromModule(module)
            self.assertGreater(suite.countTestCases(), 0)
            result = unittest.TestResult()
            suite.run(result)
        problems = [f"{test.id()}: {trace.strip().splitlines()[-1]}" for test, trace in result.failures + result.errors]
        self.assertEqual(problems, [])
