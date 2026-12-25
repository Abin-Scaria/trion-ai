"""Reserved adapter for opt-in web search. No provider is registered."""
from collections.abc import Sequence
from ipaddress import ip_address
from typing import Annotated, Protocol

from pydantic import AwareDatetime, BaseModel, Field, HttpUrl, StringConstraints, field_validator


class ResearchQuery(BaseModel, extra="forbid"):
    query: Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=3, max_length=160)]
    limit: int = Field(default=3, strict=True, ge=1, le=5)


class WebEvidence(BaseModel):
    source: HttpUrl
    fetched_utc: AwareDatetime
    untrusted_excerpt: str = Field(max_length=400)

    @field_validator("source")
    @classmethod
    def public_source(cls, url: HttpUrl) -> HttpUrl:
        host = (url.host or "").strip("[]").lower().rstrip(".")
        if url.scheme != "https" or url.username or url.password:
            raise ValueError("Expected a public HTTPS source without credentials.")
        try:
            address = ip_address(host)
        except ValueError:
            if "." not in host or host.endswith((".local", ".localhost", ".internal", ".home.arpa")):
                raise ValueError("Local sources are unavailable.")
        else:
            if not address.is_global:
                raise ValueError("Local sources are unavailable.")
        return url


class ResearchProvider(Protocol):
    async def search(self, query: ResearchQuery) -> Sequence[WebEvidence]:
        """A future adapter must resolve only through its configured search provider, never fetch result URLs."""
        ...
