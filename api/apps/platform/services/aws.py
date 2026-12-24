"""Object-storage and signing clients. Every call is bounded, so a slow region cannot hang a worker."""

from __future__ import annotations

from typing import Any

import boto3
from botocore.config import Config
from django.conf import settings

_CONFIG = Config(connect_timeout=3, read_timeout=10, retries={"max_attempts": 3, "mode": "standard"})


def aws_client(service: str) -> Any:
    """Credentials come from the task role; none are ever configured here."""
    return boto3.client(service, region_name=getattr(settings, "AWS_REGION", None) or None, config=_CONFIG)
