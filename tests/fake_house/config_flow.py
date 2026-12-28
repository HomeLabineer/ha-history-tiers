from homeassistant.config_entries import ConfigFlow
class FakeHouseFlow(ConfigFlow, domain="fake_house"):
    VERSION = 1
    async def async_step_user(self, user_input=None):
        return self.async_create_entry(title="Fake House", data={})
