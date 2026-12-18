from homeassistant import loader


async def test_load(hass, enable_custom_integrations, clock, ics):
    integration = await loader.async_get_integration(hass, "mbo")
    assert (await integration.async_get_component()).__name__ == "custom_components.mbo"
    assert clock[0].strftime("%Y%m%d") in ics
