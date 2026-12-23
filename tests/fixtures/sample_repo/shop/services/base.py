import logging


class BaseService:
    """Common behaviour for services."""

    def __init__(self) -> None:
        self.log = logging.getLogger(type(self).__name__)

    def audit(self, event: str) -> None:
        self.log.info("audit: %s", event)
