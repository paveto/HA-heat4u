"""Integration constants."""

DOMAIN = "heat4u"
CONF_ACCOUNT_ID = "account_id"
CONF_REFRESH_TOKEN = "refresh_token"
CONF_HOLIDAY_HOURS = "holiday_hours"
CONF_HOLIDAY_DELTA = "holiday_delta_c"
CONF_HEATING_BOOST_TEMPERATURE = "heating_boost_temperature"
CONF_DHW_BOOST_TEMPERATURE = "dhw_boost_temperature"
CONF_HEATING_BOOST_MINUTES = "heating_boost_minutes"

BOOST_PRESET_TEMPERATURES = {
    "heatingBoost": CONF_HEATING_BOOST_TEMPERATURE,
    "dhwBoost": CONF_DHW_BOOST_TEMPERATURE,
}
