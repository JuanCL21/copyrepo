"""Async external API providers for GitHub, deps.dev, and ecosyste.ms."""

from copyrepo.providers.depsdev import DepsDevProvider
from copyrepo.providers.ecosystems import EcosystemsProvider
from copyrepo.providers.github import GitHubProvider

__all__ = ["GitHubProvider", "DepsDevProvider", "EcosystemsProvider"]
