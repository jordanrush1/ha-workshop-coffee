"""Constants for the Workshop Coffee integration."""

from __future__ import annotations

DOMAIN = "workshop_coffee"
NAME = "Workshop Coffee"
VERSION = "1.1.0"

PLATFORMS = ["sensor", "binary_sensor", "calendar", "button"]

# Default endpoints (Workshop Coffee UK on Shopify + Smartrr)
DEFAULT_STORE_URL = "https://workshopcoffee.com"
DEFAULT_SHOP_DOMAIN = "workshop-coffee-co.myshopify.com"
DEFAULT_PORTAL_PATH = "/pages/manage-subscriptions"
DEFAULT_API_BASE_URL = "https://api.smartrr.com/customer"
DEFAULT_COUNTRY_CODE = "GB"

# Auth modes
AUTH_MODE_COOKIE = "cookie"
AUTH_MODE_SIGNATURE = "signature"

# Config entry data keys
CONF_AUTH_MODE = "auth_mode"
CONF_COOKIE = "cookie"
CONF_RAW_VALIDATION = "raw_validation"
CONF_SHOPIFY_ID = "shopify_id"
CONF_SIGNATURE = "signature"
CONF_EXP = "exp"
CONF_STORE_URL = "store_url"
CONF_SHOP_DOMAIN = "shop_domain"
CONF_PORTAL_PATH = "portal_path"
CONF_API_BASE_URL = "api_base_url"
CONF_COUNTRY_CODE = "country_code"

# Options keys
CONF_SCAN_INTERVAL = "scan_interval"
CONF_ROAST_PROFILE = "roast_profile"
CONF_ESPRESSO_DEGAS_DAYS = "espresso_degas_days"
CONF_FILTER_DEGAS_DAYS = "filter_degas_days"
CONF_DELIVERY_WORKING_DAYS = "delivery_working_days"
CONF_CALENDAR_HORIZON_DAYS = "calendar_horizon_days"

# Option defaults
DEFAULT_SCAN_INTERVAL = 1800  # 30 minutes
MIN_SCAN_INTERVAL = 300
MAX_SCAN_INTERVAL = 86400
DEFAULT_ROAST_PROFILE = "auto"
ROAST_PROFILES = ["auto", "espresso", "filter"]
DEFAULT_ESPRESSO_DEGAS_DAYS = 7
DEFAULT_FILTER_DEGAS_DAYS = 5
DEFAULT_PEAK_WINDOW_DAYS = 28
DEFAULT_DELIVERY_WORKING_DAYS = 2  # Royal Mail 48h
DEFAULT_CALENDAR_HORIZON_DAYS = 90
DEFAULT_RENEW_LEEWAY_SECONDS = 86400  # Renew 24h before 10-day signature expires
DEFAULT_REQUEST_TIMEOUT = 25
DEFAULT_STOREFRONT_API_VERSION = "2024-10"
DEFAULT_CATALOG_CACHE_SECONDS = 21600  # 6 hours

# Lovelace frontend asset serving
CARD_URL_BASE = "/workshop_coffee_static"
CARD_FILENAME = "workshop-coffee-card.js"

# Services
SERVICE_REFRESH_DATA = "refresh_data"
SERVICE_SKIP_DELIVERY = "skip_delivery"
SERVICE_UNSKIP_DELIVERY = "unskip_delivery"
SERVICE_PAUSE_SUBSCRIPTION = "pause_subscription"
SERVICE_RESUME_SUBSCRIPTION = "resume_subscription"
SERVICE_SEND_NOW = "send_now"
SERVICE_SET_NEXT_DATE = "set_next_date"
SERVICE_CHANGE_FREQUENCY = "change_frequency"
SERVICE_SWAP_ITEM = "swap_item"

# Smartrr headers
HEADER_SHOP_DOMAIN = "x-shopify-shop-domain"
HEADER_CUSTOMER_ID = "x-shopify-customer-id"
HEADER_SIGNATURE = "x-customer-portal-signature"
HEADER_EXPIRATION = "x-customer-portal-exp"

# Browser-like UA for storefront portal page fetch
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (compatible; ha-workshop-coffee/1.0; "
    "+https://github.com/jordanrush1/ha-workshop-coffee)"
)
