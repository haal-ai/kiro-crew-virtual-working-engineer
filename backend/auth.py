"""App-owned recovery for the packaged Microsoft authentication facade."""
from __future__ import annotations


class BrokerAuth:
    """Keep the broker's registry current before retrying a rejected request.

    The pinned facade's invalidate() refreshes its provider without updating
    the broker registry. Use the broker's existing recovery method, which
    persists the renewed credential in memory and encrypted storage together.
    """

    def __init__(self, facade):
        self.facade = facade

    def _broker(self):
        from .background_auth import install_providers
        broker = self.facade._authenticator()
        install_providers(broker)
        return broker

    def get_token(self, *args, **kwargs):
        from .background_auth import MicrosoftProvider
        broker = self._broker()
        service = args[0] if args else kwargs.get("service")
        provider = getattr(broker, "_providers", {}).get(service)
        if isinstance(provider, MicrosoftProvider):
            domain = kwargs.get("domain") or (args[1] if len(args) > 1 else kwargs.get("key", "graph"))
            provider.begin_request(domain, kwargs.get("required_scopes", ()))
        return self.facade.get_token(*args, **kwargs)

    def invalidate(self, service: str) -> None:
        from .background_auth import MicrosoftProvider
        broker = self._broker()
        provider = getattr(broker, "_providers", {}).get(service)
        if isinstance(provider, MicrosoftProvider):
            provider.reject_current()
        broker.force_refresh(service)
