from dataclasses import dataclass


@dataclass
class Article:
    title: str
    link: str
    source: str
    published: float  # Unix timestamp
    description: str = ""
    preferred: bool = False


@dataclass(frozen=True)
class Destination:
    """Where to deliver a digest: kind (slack or email) and the name of the secret holding
    the webhook URL or email address(es)."""

    kind: str
    secret: str
