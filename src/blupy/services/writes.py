"""Write-safety helpers shared by transfers and payment-link creation.

Rules enforced here:

* a write needs a preview issued by the same client, passed back unchanged;
* a preview is single use and expires after ``BluConfig.preview_ttl``;
* failures are classified conservatively: only errors that prove the
  request was not executed count as ``FAILED``; anything that might have
  been executed is ``UNKNOWN``.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Generic, Protocol, TypeVar

from ..exceptions import (
    AmbiguousRequestError,
    ClientRequestError,
    GatewayError,
    PreviewExpiredError,
    PreviewMismatchError,
    RequestNotSentError,
    ServerSideError,
    TransportError,
    UnauthorizedError,
)
from ..models.transfer import Outcome


class _Preview(Protocol):
    @property
    def preview_id(self) -> str: ...

    @property
    def expires_at(self) -> float: ...


P = TypeVar("P", bound=_Preview)


class PreviewRegistry(Generic[P]):
    """Remembers issued previews until they are confirmed or expire."""

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._issued: dict[str, P] = {}
        self._clock = clock
        self._lock = threading.Lock()

    def issue(self, preview: P) -> P:
        """Record ``preview`` as issued and return it."""
        with self._lock:
            self._prune()
            self._issued[preview.preview_id] = preview
        return preview

    def consume(self, preview: P) -> P:
        """Remove and return the issued preview equal to ``preview``.

        Raises:
            PreviewMismatchError: unknown, altered or already used preview.
            PreviewExpiredError: the preview's lifetime has passed.
        """
        with self._lock:
            issued = self._issued.pop(preview.preview_id, None)
        if issued is None:
            raise PreviewMismatchError(
                "this preview was not issued by this client or was already used; prepare again"
            )
        if issued != preview:
            raise PreviewMismatchError("the preview was modified after it was issued")
        if self._clock() > issued.expires_at:
            raise PreviewExpiredError("the preview expired; prepare the operation again")
        return issued

    def _prune(self) -> None:
        now = self._clock()
        for key in [k for k, v in self._issued.items() if v.expires_at < now]:
            del self._issued[key]


def classify_failure(exc: BaseException) -> tuple[Outcome, str, int | None]:
    """Map an exception raised while sending a write to an outcome.

    ``RequestNotSentError``, ``UnauthorizedError`` and other 4xx answers mean
    the gateway did not execute the request: ``FAILED``. Ambiguous transport
    failures and 5xx answers may hide an executed request: ``UNKNOWN``.
    """
    if isinstance(exc, RequestNotSentError):
        return Outcome.FAILED, f"not sent: {exc}", None
    if isinstance(exc, UnauthorizedError):
        return Outcome.FAILED, "rejected by the gateway (401) before execution", exc.status
    if isinstance(exc, ClientRequestError):
        return Outcome.FAILED, exc.message or str(exc), exc.status
    if isinstance(exc, ServerSideError):
        return Outcome.UNKNOWN, exc.message or str(exc), exc.status
    if isinstance(exc, GatewayError):
        return Outcome.UNKNOWN, exc.message or str(exc), exc.status
    if isinstance(exc, AmbiguousRequestError):
        return Outcome.UNKNOWN, f"no complete reply: {exc}", None
    if isinstance(exc, TransportError):
        return Outcome.UNKNOWN, str(exc), None
    raise TypeError(f"not a send failure: {exc!r}")


SEND_FAILURES = (GatewayError, TransportError)
