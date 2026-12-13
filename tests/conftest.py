from unittest.mock import patch
import pytest
pytest_plugins = "pytest_homeassistant_custom_component"

@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    with patch("homeassistant.components.frontend.async_setup", return_value=True), \
         patch("custom_components.surveillance_station.add_extra_js_url") as js:
        yield js
