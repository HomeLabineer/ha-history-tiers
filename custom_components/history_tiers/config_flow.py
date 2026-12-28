"""Adding the integration is one click; everything else is on the History tiers page."""

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from .const import DOMAIN


class HistoryTiersFlow(ConfigFlow, domain=DOMAIN):
    """One step, nothing to fill in."""

    VERSION = 1

    async def async_step_user(self, user_input=None) -> ConfigFlowResult:
        if user_input is None:
            return self.async_show_form(step_id="user")
        return self.async_create_entry(title="History Tiers", data={})
