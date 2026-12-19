import argparse
import sys

from . import __version__
from .scaffold import ScaffoldError, create_app, create_project


def show_deployment_key(project_root, stream=None):
    """Show the new DLUX_KEY once, at a terminal only: a log or a pipe must not keep it."""
    out = stream or sys.stdout
    if not out.isatty():
        return
    for line in (project_root / ".secrets" / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith("DLUX_KEY="):
            print(
                "\nDLUX_KEY, shown once:\n\n"
                f"    {line.partition('=')[2]}\n\n"
                "Save it somewhere safe. It opens this project's stored secrets and its server-key "
                "backups;\nwithout it a backup cannot be restored on another server.",
                file=out,
            )


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="dlux",
        description="DjangoLux project and app scaffolding",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=__version__,
        help="Print the installed DjangoLux version and exit.",
    )
    subparsers = parser.add_subparsers(dest="command")

    startproject_parser = subparsers.add_parser(
        "startproject",
        help="Create a new DjangoLux-ready Django project",
    )
    startproject_parser.add_argument("project_name")
    startproject_parser.add_argument("destination", nargs="?")
    startproject_parser.add_argument(
        "--image",
        help=(
            "Docker image the deployment pulls and the release workflow pushes, "
            "as name[:tag] (e.g. acme/billing:latest). Defaults to the project name, "
            "which exists in no registry — set this so update discovery works"
        ),
    )
    startproject_parser.add_argument(
        "--repo",
        help="GitHub repository as owner/name, used for the release URL",
    )
    startproject_parser.add_argument(
        "--no-input",
        action="store_true",
        help="Never prompt; use --image/--repo values or their defaults",
    )

    startapp_parser = subparsers.add_parser(
        "startapp",
        help="Create a new DjangoLux-native app in the current project",
    )
    startapp_parser.add_argument("app_name")
    startapp_parser.add_argument(
        "--register",
        action="store_true",
        help="Also register the new app in the current project settings and urls",
    )

    args = parser.parse_args(argv)

    if not args.command:
        parser.print_help()
        return 1

    try:
        if args.command == "startproject":
            project_root = create_project(
                project_name=args.project_name,
                destination=args.destination,
                image=args.image,
                repo=args.repo,
                interactive=False if args.no_input else None,
            )
            print(f"Created project scaffold at {project_root}")
            show_deployment_key(project_root)
        elif args.command == "startapp":
            app_root = create_app(
                app_name=args.app_name,
                register=args.register,
            )
            print(f"Created app scaffold at {app_root}")
        return 0
    except ScaffoldError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
