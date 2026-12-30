"""Watcher components: which part of the application covers which domain.

A component is a slice of the PITIRRE domain model with its own package, API and
page (docs/adr/ADR-0008-watcher-components.md). This registry is the one place
that names them. ``planned`` components have no package, endpoint or page, and
nothing user-facing may offer them.
"""

from __future__ import annotations

from dataclasses import dataclass

from .domain_registry import DomainPath, validate_domain_path

COMPONENT_STATUSES: tuple[str, ...] = ("active", "planned")


@dataclass(frozen=True)
class WatcherComponent:
    component_id: str
    label: str
    domain_path: DomainPath
    status: str
    package: str | None = None
    route: str | None = None

    def __post_init__(self) -> None:
        if self.status not in COMPONENT_STATUSES:
            raise ValueError(f"unsupported component status: {self.status!r}")
        if (self.status == "active") != bool(self.package and self.route):
            raise ValueError("an active component needs a package and a route; a planned one has neither")


COMPONENTS: tuple[WatcherComponent, ...] = (
    WatcherComponent(
        component_id="ocean",
        label="OceanWatcher",
        domain_path=validate_domain_path("WATER", subdomain="MARITIME"),
        status="active",
        package="skywatcher.ocean",
        route="/ocean",
    ),
    WatcherComponent(
        component_id="land",
        label="LandWatcher",
        domain_path=validate_domain_path("LAND"),
        status="planned",
    ),
    WatcherComponent(
        component_id="space",
        label="SpaceWatcher",
        domain_path=validate_domain_path("SPACE"),
        status="planned",
    ),
)


def get_component(component_id: str) -> WatcherComponent:
    for component in COMPONENTS:
        if component.component_id == component_id:
            return component
    raise KeyError(component_id)
