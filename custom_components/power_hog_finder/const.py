"""Constants for Power Hog Finder."""

from __future__ import annotations

DOMAIN = "power_hog_finder"

# Household entry
CONF_PRICE = "price"  # fixed price in ct/kWh
CONF_PRICE_ENTITY = "price_entity"  # optional price sensor (dynamic tariffs)
CONF_WINDOW_DAYS = "window_days"

DEFAULT_PRICE = 30.0  # ct/kWh
DEFAULT_WINDOW_DAYS = 7
WINDOW_CHOICES = [7, 30]

# Device subentry
SUBENTRY_DEVICE = "device"
CONF_NAME = "name"
CONF_ENERGY_ENTITY = "energy_entity"
CONF_POWER_ENTITY = "power_entity"

# Projection factors
DAYS_PER_MONTH = 365.25 / 12  # 30.44
DAYS_PER_YEAR = 365

UPDATE_INTERVAL_MINUTES = 60

CARD_URL_PATH = "/power_hog_finder_card"
CARD_FILENAME = "power-hog-finder-card.js"
