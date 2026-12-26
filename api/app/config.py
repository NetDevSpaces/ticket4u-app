"""Configuration, read only from environment variables (12-factor).

EN: DB_PASSWORD_FILE wins over DB_PASSWORD, so a mounted secret file can replace the variable.
FR: DB_PASSWORD_FILE l'emporte sur DB_PASSWORD : un fichier secret monté peut remplacer la variable.
"""
from __future__ import annotations

import os
from dataclasses import dataclass


def _password() -> str:
    path = os.getenv("DB_PASSWORD_FILE", "")
    if path:
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    return os.getenv("DB_PASSWORD", "")


@dataclass(frozen=True)
class Settings:
    db_host: str
    db_port: int
    db_name: str
    db_user: str
    db_password: str
    cache_host: str
    cache_port: int
    log_level: str
    app_version: str
    chaos_enabled: bool

    @property
    def dsn(self) -> str:
        return (
            f"host={self.db_host} port={self.db_port} dbname={self.db_name} "
            f"user={self.db_user} password={self.db_password} connect_timeout=3"
        )


def load() -> Settings:
    return Settings(
        db_host=os.getenv("DB_HOST", "localhost"),
        db_port=int(os.getenv("DB_PORT", "5432")),
        db_name=os.getenv("DB_NAME", "ticket4u"),
        db_user=os.getenv("DB_USER", "ticket4u"),
        db_password=_password(),
        cache_host=os.getenv("CACHE_HOST", "localhost"),
        cache_port=int(os.getenv("CACHE_PORT", "6379")),
        log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
        app_version=os.getenv("APP_VERSION", "dev"),
        chaos_enabled=os.getenv("CHAOS_ENABLED", "false").lower() == "true",
    )
