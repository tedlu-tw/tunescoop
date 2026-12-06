"""Interface every recognizer implements."""

from __future__ import annotations

from typing import Protocol

from tunescoop.recognition.models import Track


class RecognitionError(RuntimeError):
    """The recognition service could not be reached or gave an unusable answer.

    `code` is a short machine-readable reason. `rate_limited` is True when the
    service asked us to slow down.
    """

    def __init__(
        self, message: str, code: str = "recognition_failed", rate_limited: bool = False
    ) -> None:
        super().__init__(message)
        self.code = code
        self.rate_limited = rate_limited


class Recognizer(Protocol):
    async def recognize(self, wav: bytes) -> Track | None:
        """Return the identified track, or None if the audio matched nothing.

        Raises RecognitionError when the service fails.
        """
        ...

    async def close(self) -> None: ...
