"""Shared helpers for protocol-dependent entity support.

Devices speak one of two DPS protocols (see api/parser.update_state):
"scalar" (plain Tuya-style int/JSON, e.g. T2210/G50) or "novel" (Anker
length-prefixed protobuf, the default for everything else, including
"legacy"/"unknown" api types).

Entities declare which protocols they support via a ``supported_api_types``
attribute — a tuple of protocol names, or ``None`` (the default) for
universal entities. Platform setups pass their candidate entities through
:func:`filter_supported_entities` so unsupported entities are never added
to the registry (e.g. no scalar-only switches on X-series devices).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import callback
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import EufyCleanCoordinator

API_TYPE_NOVEL = "novel"
API_TYPE_SCALAR = "scalar"

_EntityT = TypeVar("_EntityT", bound=Entity)


def effective_api_type(api_type: str) -> str:
    """Map a cloud-reported api type onto the two supported DPS protocols.

    Anything that is not scalar (novel, legacy, unknown, ...) is parsed and
    commanded as novel, mirroring api/parser.update_state dispatch.
    """
    return API_TYPE_SCALAR if api_type == API_TYPE_SCALAR else API_TYPE_NOVEL


def filter_supported_entities(
    coordinator: EufyCleanCoordinator, entities: list[_EntityT]
) -> list[_EntityT]:
    """Return only the entities supported by the device's DPS protocol."""
    api_type = effective_api_type(coordinator.api_type)
    return [
        entity
        for entity in entities
        if (supported := getattr(entity, "supported_api_types", None)) is None
        or api_type in supported
    ]


def add_when_reported(
    coordinator: EufyCleanCoordinator,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
    candidates: list[tuple[Callable[[], bool], Callable[[], Entity]]],
) -> None:
    """Add each entity the first time the device reports the setting behind it.

    Models differ in which optional settings they have, and there is no list of
    them up front. Waiting for the report means a robot never shows a control it
    does not have. Each candidate is (is it reported?, build the entity).
    """
    waiting = list(candidates)

    @callback
    def _check() -> None:
        ready = [item for item in waiting if item[0]()]
        if not ready:
            return
        for item in ready:
            waiting.remove(item)
        async_add_entities([build() for _, build in ready])

    _check()
    config_entry.async_on_unload(coordinator.async_add_listener(_check))
