"""Every tier is a launcher (`civex.plugins.launchers`), and every plugin is
run by the same `runtime`. These cover what is particular to each: a
container is started per request."""

from __future__ import annotations


from civex.workflows.workflow_context import PluginTier
from civex.plugins.launchers import DockerLauncher


def test_a_container_is_started_for_each_request_not_kept() -> None:
    launcher = DockerLauncher("img")
    assert launcher.reusable is False
    assert launcher.tier is PluginTier.CONTAINER
    assert launcher.key == ("docker", "img", None, None)
