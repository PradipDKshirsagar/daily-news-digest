from dataclasses import dataclass


@dataclass
class Article:
    title: str
    link: str
    source: str
    published: float  # Unix timestamp
    description: str = ""
    preferred: bool = False
