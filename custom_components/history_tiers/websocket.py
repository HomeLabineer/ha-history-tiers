"""What the page talks to. Admins only."""

from __future__ import annotations

from typing import Any

from homeassistant.components import websocket_api as ws
from homeassistant.core import HomeAssistant, callback

from .const import DOMAIN
from .policy import PolicyError

try:
    import probatio as vol
except ImportError:
    import voluptuous as vol


def _command(name: str, fields: dict[Any, Any], func):
    @ws.require_admin
    @ws.websocket_command({vol.Required("type"): f"{DOMAIN}/{name}", **fields})
    @ws.async_response
    async def handler(hass: HomeAssistant, connection: ws.ActiveConnection, msg: dict[str, Any]) -> None:
        if (manager := hass.data.get(DOMAIN)) is None:
            connection.send_error(msg["id"], "not_loaded", "History Tiers isn't set up")
            return
        try:
            connection.send_result(msg["id"], await func(manager, msg))
        except PolicyError as err:
            connection.send_error(msg["id"], "invalid", str(err))

    return handler


async def _overview(manager, msg):
    # A count under way (the first one after a start can take minutes, or hang with the database) isn't waited for: the page opens with
    # what there is, and says the counts are coming
    if (msg.get("refresh") or not manager.usage) and not manager.counting:
        await manager.async_refresh()
    await manager.async_load_names()
    return manager.overview()


async def _save(manager, msg):
    # The page has to send the question that was answered; the manager checks it after an old page and the limit
    await manager.async_set_policy(msg["policy"], msg["rev"], msg.get("preview"), page=True)
    return manager.overview()


async def _resolve(manager, msg):
    return manager.resolve_all(msg["policy"])


async def _preview(manager, msg):
    return await manager.async_preview(msg["policy"])


async def _progress(manager, _msg):
    return {"progress": manager.progress}


async def _run(manager, msg):
    if msg["rev"] != manager.rev:  # a page from before someone else saved shows other keep times than these
        raise PolicyError("The settings were changed somewhere else in the meantime. Look at them, then press Trim now again.")
    return await manager.async_run(msg["rev"])


async def _check_space(manager, _msg):
    await manager.async_check_space()
    return manager.overview()


async def _held_cost(manager, msg):
    return await manager.async_held_question(msg["ids"])


async def _test_alert(manager, msg):
    await manager.async_test_alert(msg["to"])
    return {"sent": True}


async def _held(manager, msg):
    await manager.async_accept_held(msg["shown"], msg.get("answer"), page=True)
    return manager.overview()


@callback
def async_setup(hass: HomeAssistant) -> None:
    policy = {vol.Required("policy"): dict}
    for name, fields, func in (
        ("overview", {vol.Optional("refresh"): bool}, _overview), ("save", {**policy, vol.Required("rev"): int, vol.Optional("preview"): str}, _save), ("resolve", policy, _resolve),
        ("preview", policy, _preview), ("progress", {}, _progress), ("run", {vol.Required("rev"): int}, _run), ("held_cost", {vol.Required("ids"): [str]}, _held_cost),
        ("accept_held", {vol.Required("shown"): [dict], vol.Optional("answer"): str}, _held), ("check_space", {}, _check_space),
        ("test_alert", {vol.Required("to"): str}, _test_alert),
    ):
        ws.async_register_command(hass, _command(name, fields, func))
