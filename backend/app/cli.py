from __future__ import annotations

import click

from .extensions import db
from .seed import seed_all
from .services.auth import create_user
from .services.worker import run_worker_once


def register_cli(app):
    @app.cli.command("seed")
    def seed_command():
        """Seed reference regions, data sources and the initial curated station registry."""
        result = seed_all()
        click.echo(str(result))

    @app.cli.command("create-user")
    @click.option("--email", required=True)
    @click.option("--password", prompt=True, hide_input=True, confirmation_prompt=True)
    @click.option("--name", default="")
    @click.option("--role", type=click.Choice(["admin", "researcher", "user"]), default="user")
    def create_user_command(email, password, name, role):
        """Create an account without ever storing a hardcoded credential."""
        user = create_user(email, password, name, role)
        click.echo(f"created {user.email} role={user.role}")

    @app.cli.command("worker-once")
    def worker_once_command():
        """Claim and process one queued job using the configured ASR provider."""
        result = run_worker_once()
        click.echo(str(result) if result else "no queued job")

    @app.shell_context_processor
    def shell_context():
        from . import models

        return {"db": db, **{name: getattr(models, name) for name in dir(models) if name[:1].isupper()}}
