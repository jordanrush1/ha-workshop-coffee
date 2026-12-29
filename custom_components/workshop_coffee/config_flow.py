"""Config flow, reauth, reconfigure, and options flow for Workshop Coffee."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.config_entries import ConfigFlowResult
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import (
    WorkshopCoffeeAuthError,
    WorkshopCoffeeClient,
    WorkshopCoffeeConnectionError,
    WorkshopCoffeeError,
    parse_portal_validation,
)
from .const import (
    AUTH_MODE_COOKIE,
    AUTH_MODE_SIGNATURE,
    CONF_API_BASE_URL,
    CONF_AUTH_MODE,
    CONF_CALENDAR_HORIZON_DAYS,
    CONF_COOKIE,
    CONF_COUNTRY_CODE,
    CONF_DELIVERY_WORKING_DAYS,
    CONF_ESPRESSO_DEGAS_DAYS,
    CONF_EXP,
    CONF_FILTER_DEGAS_DAYS,
    CONF_PORTAL_PATH,
    CONF_RAW_VALIDATION,
    CONF_ROAST_PROFILE,
    CONF_SCAN_INTERVAL,
    CONF_SHOP_DOMAIN,
    CONF_SHOPIFY_ID,
    CONF_SIGNATURE,
    CONF_STORE_URL,
    DEFAULT_API_BASE_URL,
    DEFAULT_CALENDAR_HORIZON_DAYS,
    DEFAULT_COUNTRY_CODE,
    DEFAULT_DELIVERY_WORKING_DAYS,
    DEFAULT_ESPRESSO_DEGAS_DAYS,
    DEFAULT_FILTER_DEGAS_DAYS,
    DEFAULT_PORTAL_PATH,
    DEFAULT_ROAST_PROFILE,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_SHOP_DOMAIN,
    DEFAULT_STORE_URL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
    ROAST_PROFILES,
)

_LOGGER = logging.getLogger(__name__)


async def _validate_credentials(
    *,
    auth_mode: str,
    cookie: str | None = None,
    shopify_id: str | None = None,
    signature: str | None = None,
    exp: int | str | None = None,
    store_url: str = DEFAULT_STORE_URL,
    shop_domain: str = DEFAULT_SHOP_DOMAIN,
    portal_path: str = DEFAULT_PORTAL_PATH,
    api_base_url: str = DEFAULT_API_BASE_URL,
    country_code: str = DEFAULT_COUNTRY_CODE,
) -> dict[str, Any]:
    """Validate credentials against Smartrr and return resolved identity info."""
    client = WorkshopCoffeeClient(
        auth_mode=auth_mode,
        cookie=cookie,
        shopify_id=shopify_id,
        signature=signature,
        exp=exp,
        store_url=store_url,
        shop_domain=shop_domain,
        portal_path=portal_path,
        api_base_url=api_base_url,
        country_code=country_code,
    )
    try:
        if auth_mode == AUTH_MODE_COOKIE:
            await client.async_refresh_signature(force=True)
        session = await client.async_get_session()
        cust_rel = session.get("customerRelationship") if isinstance(session, dict) else {}
        email = cust_rel.get("email") if isinstance(cust_rel, dict) else None
        return {
            "shopify_id": client._shopify_id,
            "signature": client._signature,
            "exp": client._exp,
            "shop_domain": client.shop_domain,
            "email": email,
        }
    finally:
        await client.async_close()


class WorkshopCoffeeConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Workshop Coffee."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Let the user choose between Cookie (auto-renew) or Direct Signature."""
        return self.async_show_menu(
            step_id="user",
            menu_options=[AUTH_MODE_COOKIE, AUTH_MODE_SIGNATURE],
        )

    async def async_step_cookie(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Configure using a Shopify storefront session Cookie (auto-renews)."""
        errors: dict[str, str] = {}
        if user_input is not None:
            cookie = str(user_input.get(CONF_COOKIE, "")).strip()
            store_url = str(user_input.get(CONF_STORE_URL, DEFAULT_STORE_URL)).strip().rstrip("/")
            shop_domain = str(user_input.get(CONF_SHOP_DOMAIN, DEFAULT_SHOP_DOMAIN)).strip()
            portal_path = str(user_input.get(CONF_PORTAL_PATH, DEFAULT_PORTAL_PATH)).strip()
            api_base_url = str(user_input.get(CONF_API_BASE_URL, DEFAULT_API_BASE_URL)).strip().rstrip("/")
            country_code = str(user_input.get(CONF_COUNTRY_CODE, DEFAULT_COUNTRY_CODE)).strip().upper()
            try:
                info = await _validate_credentials(
                    auth_mode=AUTH_MODE_COOKIE,
                    cookie=cookie,
                    store_url=store_url,
                    shop_domain=shop_domain,
                    portal_path=portal_path,
                    api_base_url=api_base_url,
                    country_code=country_code,
                )
            except WorkshopCoffeeAuthError:
                errors["base"] = "invalid_auth"
            except WorkshopCoffeeConnectionError:
                errors["base"] = "cannot_connect"
            except WorkshopCoffeeError:
                errors["base"] = "unknown"
            except Exception:
                _LOGGER.exception("Unexpected error validating Workshop Coffee cookie")
                errors["base"] = "unknown"
            else:
                unique_id = f"{info['shop_domain']}:{info['shopify_id']}"
                await self.async_set_unique_id(unique_id)
                self._abort_if_unique_id_configured()
                title = (
                    f"Workshop Coffee ({info['email']})"
                    if info.get("email")
                    else "Workshop Coffee"
                )
                return self.async_create_entry(
                    title=title,
                    data={
                        CONF_AUTH_MODE: AUTH_MODE_COOKIE,
                        CONF_COOKIE: cookie,
                        CONF_SHOPIFY_ID: info["shopify_id"],
                        CONF_SIGNATURE: info["signature"],
                        CONF_EXP: info["exp"],
                        CONF_STORE_URL: store_url,
                        CONF_SHOP_DOMAIN: info["shop_domain"],
                        CONF_PORTAL_PATH: portal_path,
                        CONF_API_BASE_URL: api_base_url,
                        CONF_COUNTRY_CODE: country_code,
                    },
                )

        schema = vol.Schema(
            {
                vol.Required(CONF_COOKIE): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.TEXT, multiline=True)
                ),
                vol.Optional(CONF_COUNTRY_CODE, default=DEFAULT_COUNTRY_CODE): str,
                vol.Optional(CONF_STORE_URL, default=DEFAULT_STORE_URL): str,
                vol.Optional(CONF_SHOP_DOMAIN, default=DEFAULT_SHOP_DOMAIN): str,
                vol.Optional(CONF_PORTAL_PATH, default=DEFAULT_PORTAL_PATH): str,
                vol.Optional(CONF_API_BASE_URL, default=DEFAULT_API_BASE_URL): str,
            }
        )
        return self.async_show_form(
            step_id="cookie",
            data_schema=schema,
            errors=errors,
        )

    async def async_step_signature(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Configure using pasted view-source HTML / validation snippet or manual fields."""
        errors: dict[str, str] = {}
        if user_input is not None:
            raw_val = str(user_input.get(CONF_RAW_VALIDATION, "")).strip()
            shopify_id = str(user_input.get(CONF_SHOPIFY_ID, "")).strip()
            signature = str(user_input.get(CONF_SIGNATURE, "")).strip()
            exp = str(user_input.get(CONF_EXP, "")).strip()
            store_url = str(user_input.get(CONF_STORE_URL, DEFAULT_STORE_URL)).strip().rstrip("/")
            shop_domain = str(user_input.get(CONF_SHOP_DOMAIN, DEFAULT_SHOP_DOMAIN)).strip()
            portal_path = str(user_input.get(CONF_PORTAL_PATH, DEFAULT_PORTAL_PATH)).strip()
            api_base_url = str(user_input.get(CONF_API_BASE_URL, DEFAULT_API_BASE_URL)).strip().rstrip("/")
            country_code = str(user_input.get(CONF_COUNTRY_CODE, DEFAULT_COUNTRY_CODE)).strip().upper()

            try:
                if raw_val:
                    parsed = parse_portal_validation(
                        raw_val,
                        default_shop_domain=shop_domain,
                    )
                    shopify_id = parsed["shopify_id"]
                    signature = parsed["signature"]
                    exp = str(parsed["exp"])
                    shop_domain = parsed["shop_domain"]
                elif not (shopify_id and signature and exp):
                    raise WorkshopCoffeeAuthError("Missing signature fields")

                info = await _validate_credentials(
                    auth_mode=AUTH_MODE_SIGNATURE,
                    shopify_id=shopify_id,
                    signature=signature,
                    exp=exp,
                    store_url=store_url,
                    shop_domain=shop_domain,
                    portal_path=portal_path,
                    api_base_url=api_base_url,
                    country_code=country_code,
                )
            except WorkshopCoffeeAuthError:
                errors["base"] = "invalid_auth"
            except WorkshopCoffeeConnectionError:
                errors["base"] = "cannot_connect"
            except WorkshopCoffeeError:
                errors["base"] = "unknown"
            except Exception:
                _LOGGER.exception("Unexpected error validating Workshop Coffee signature")
                errors["base"] = "unknown"
            else:
                unique_id = f"{info['shop_domain']}:{info['shopify_id']}"
                await self.async_set_unique_id(unique_id)
                self._abort_if_unique_id_configured()
                title = (
                    f"Workshop Coffee ({info['email']})"
                    if info.get("email")
                    else "Workshop Coffee"
                )
                return self.async_create_entry(
                    title=title,
                    data={
                        CONF_AUTH_MODE: AUTH_MODE_SIGNATURE,
                        CONF_SHOPIFY_ID: info["shopify_id"],
                        CONF_SIGNATURE: info["signature"],
                        CONF_EXP: info["exp"],
                        CONF_STORE_URL: store_url,
                        CONF_SHOP_DOMAIN: info["shop_domain"],
                        CONF_PORTAL_PATH: portal_path,
                        CONF_API_BASE_URL: api_base_url,
                        CONF_COUNTRY_CODE: country_code,
                    },
                )

        schema = vol.Schema(
            {
                vol.Optional(CONF_RAW_VALIDATION, default=""): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.TEXT, multiline=True)
                ),
                vol.Optional(CONF_SHOPIFY_ID, default=""): str,
                vol.Optional(CONF_SIGNATURE, default=""): str,
                vol.Optional(CONF_EXP, default=""): str,
                vol.Optional(CONF_COUNTRY_CODE, default=DEFAULT_COUNTRY_CODE): str,
                vol.Optional(CONF_STORE_URL, default=DEFAULT_STORE_URL): str,
                vol.Optional(CONF_SHOP_DOMAIN, default=DEFAULT_SHOP_DOMAIN): str,
                vol.Optional(CONF_PORTAL_PATH, default=DEFAULT_PORTAL_PATH): str,
                vol.Optional(CONF_API_BASE_URL, default=DEFAULT_API_BASE_URL): str,
            }
        )
        return self.async_show_form(
            step_id="signature",
            data_schema=schema,
            errors=errors,
            description_placeholders={
                "portal_url": f"view-source:{DEFAULT_STORE_URL}{DEFAULT_PORTAL_PATH}"
            },
        )

    async def async_step_reauth(
        self, entry_data: dict[str, Any]
    ) -> ConfigFlowResult:
        """Start re-authentication when session cookie or signature expires."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Prompt user for fresh cookie or portal validation snippet."""
        entry = self._get_reauth_entry()
        return await self._async_update_credentials_step(
            step_id="reauth_confirm",
            entry=entry,
            user_input=user_input,
            reason="reauth_successful",
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Allow updating credentials without removing the integration."""
        entry = self._get_reconfigure_entry()
        return await self._async_update_credentials_step(
            step_id="reconfigure",
            entry=entry,
            user_input=user_input,
            reason="reconfigure_successful",
        )

    async def _async_update_credentials_step(
        self,
        *,
        step_id: str,
        entry: config_entries.ConfigEntry,
        user_input: dict[str, Any] | None,
        reason: str,
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        current = dict(entry.data)

        if user_input is not None:
            new_cookie = str(user_input.get(CONF_COOKIE, "")).strip()
            raw_val = str(user_input.get(CONF_RAW_VALIDATION, "")).strip()
            store_url = str(current.get(CONF_STORE_URL, DEFAULT_STORE_URL))
            shop_domain = str(current.get(CONF_SHOP_DOMAIN, DEFAULT_SHOP_DOMAIN))
            portal_path = str(current.get(CONF_PORTAL_PATH, DEFAULT_PORTAL_PATH))
            api_base_url = str(current.get(CONF_API_BASE_URL, DEFAULT_API_BASE_URL))
            country_code = str(current.get(CONF_COUNTRY_CODE, DEFAULT_COUNTRY_CODE))

            try:
                if new_cookie:
                    auth_mode = AUTH_MODE_COOKIE
                    info = await _validate_credentials(
                        auth_mode=auth_mode,
                        cookie=new_cookie,
                        store_url=store_url,
                        shop_domain=shop_domain,
                        portal_path=portal_path,
                        api_base_url=api_base_url,
                        country_code=country_code,
                    )
                    updated_data = {
                        **current,
                        CONF_AUTH_MODE: AUTH_MODE_COOKIE,
                        CONF_COOKIE: new_cookie,
                        CONF_SHOPIFY_ID: info["shopify_id"],
                        CONF_SIGNATURE: info["signature"],
                        CONF_EXP: info["exp"],
                        CONF_SHOP_DOMAIN: info["shop_domain"],
                    }
                elif raw_val:
                    parsed = parse_portal_validation(
                        raw_val,
                        default_shop_domain=shop_domain,
                    )
                    info = await _validate_credentials(
                        auth_mode=AUTH_MODE_SIGNATURE,
                        shopify_id=parsed["shopify_id"],
                        signature=parsed["signature"],
                        exp=parsed["exp"],
                        store_url=store_url,
                        shop_domain=parsed["shop_domain"],
                        portal_path=portal_path,
                        api_base_url=api_base_url,
                        country_code=country_code,
                    )
                    updated_data = {
                        **current,
                        CONF_AUTH_MODE: AUTH_MODE_SIGNATURE,
                        CONF_COOKIE: "",
                        CONF_SHOPIFY_ID: info["shopify_id"],
                        CONF_SIGNATURE: info["signature"],
                        CONF_EXP: info["exp"],
                        CONF_SHOP_DOMAIN: info["shop_domain"],
                    }
                else:
                    raise WorkshopCoffeeAuthError("Provide either a cookie or portal snippet")
            except WorkshopCoffeeAuthError:
                errors["base"] = "invalid_auth"
            except WorkshopCoffeeConnectionError:
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error updating Workshop Coffee credentials")
                errors["base"] = "unknown"
            else:
                return self.async_update_reload_and_abort(
                    entry,
                    data_updates=updated_data,
                    reason=reason,
                )

        schema = vol.Schema(
            {
                vol.Optional(CONF_COOKIE, default=""): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.TEXT, multiline=True)
                ),
                vol.Optional(CONF_RAW_VALIDATION, default=""): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.TEXT, multiline=True)
                ),
            }
        )
        return self.async_show_form(
            step_id=step_id,
            data_schema=schema,
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        """Create the options flow handler."""
        return WorkshopCoffeeOptionsFlow()


class WorkshopCoffeeOptionsFlow(config_entries.OptionsFlow):
    """Handle options for Workshop Coffee."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage polling, degas windows, and calendar options."""
        if user_input is not None:
            return self.async_create_entry(
                title="",
                data={
                    CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL]),
                    CONF_ROAST_PROFILE: str(user_input[CONF_ROAST_PROFILE]),
                    CONF_ESPRESSO_DEGAS_DAYS: int(user_input[CONF_ESPRESSO_DEGAS_DAYS]),
                    CONF_FILTER_DEGAS_DAYS: int(user_input[CONF_FILTER_DEGAS_DAYS]),
                    CONF_DELIVERY_WORKING_DAYS: int(user_input[CONF_DELIVERY_WORKING_DAYS]),
                    CONF_CALENDAR_HORIZON_DAYS: int(user_input[CONF_CALENDAR_HORIZON_DAYS]),
                },
            )

        opts = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_SCAN_INTERVAL,
                    default=opts.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_SCAN_INTERVAL,
                        max=MAX_SCAN_INTERVAL,
                        step=60,
                        mode=NumberSelectorMode.BOX,
                        unit_of_measurement="s",
                    )
                ),
                vol.Optional(
                    CONF_ROAST_PROFILE,
                    default=opts.get(CONF_ROAST_PROFILE, DEFAULT_ROAST_PROFILE),
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=ROAST_PROFILES,
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Optional(
                    CONF_ESPRESSO_DEGAS_DAYS,
                    default=opts.get(CONF_ESPRESSO_DEGAS_DAYS, DEFAULT_ESPRESSO_DEGAS_DAYS),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=0, max=21, step=1, mode=NumberSelectorMode.BOX, unit_of_measurement="days"
                    )
                ),
                vol.Optional(
                    CONF_FILTER_DEGAS_DAYS,
                    default=opts.get(CONF_FILTER_DEGAS_DAYS, DEFAULT_FILTER_DEGAS_DAYS),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=0, max=21, step=1, mode=NumberSelectorMode.BOX, unit_of_measurement="days"
                    )
                ),
                vol.Optional(
                    CONF_DELIVERY_WORKING_DAYS,
                    default=opts.get(CONF_DELIVERY_WORKING_DAYS, DEFAULT_DELIVERY_WORKING_DAYS),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=1, max=10, step=1, mode=NumberSelectorMode.BOX, unit_of_measurement="days"
                    )
                ),
                vol.Optional(
                    CONF_CALENDAR_HORIZON_DAYS,
                    default=opts.get(CONF_CALENDAR_HORIZON_DAYS, DEFAULT_CALENDAR_HORIZON_DAYS),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=14, max=365, step=7, mode=NumberSelectorMode.BOX, unit_of_measurement="days"
                    )
                ),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
