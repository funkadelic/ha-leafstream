"""Config flow for the Leafstream integration."""

from collections.abc import Mapping
from typing import Any

from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntry, ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_TOKEN
from homeassistant.core import callback

from . import const
from .const import (
    CONF_HOST_KEYED,
    CONF_LED_COUNT,
    CONF_LED_OFFSET,
    CONF_MAX_FPS,
    CONF_MODEL,
    CONF_TRANSITION,
    DEFAULT_TRANSITION,
    DOMAIN,
)
from .flow_common import (
    HOST_SCHEMA,
    RECONFIGURE_SCHEMA,
    TOKEN_SCHEMA,
    ProbeError,
    bare_host,
    core_token_for,
    port_free,
    probe,
    settings_form,
)
from .models import UnsupportedDevice
from .options_flow import LeafstreamOptionsFlow
from .settings import clamp_led_offset, clamp_max_fps
from .udp import ddp_listener


class LeafstreamConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add a Nanoleaf controller: host, token, then streaming settings."""

    VERSION = 1

    def __init__(self) -> None:
        """Start with nothing collected."""
        self._host = ""
        self._title = ""
        self._data: dict[str, Any] = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> LeafstreamOptionsFlow:
        """The Configure screen for an entry."""
        return LeafstreamOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for the host, then offer the core Nanoleaf token if it manages the same controller."""
        errors: dict[str, str] = {}
        if user_input is not None:
            host = bare_host(user_input[CONF_HOST])
            if host is not None:
                self._host = host
                if core_token_for(self.hass, host):
                    return await self.async_step_token_source()
                return await self.async_step_manual_token()
            errors["base"] = "invalid_host"
        return self._host_form(user_input, errors)

    async def async_step_token_source(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Offer the core token or a typed one."""
        return self.async_show_menu(step_id="token_source", menu_options=["core_token", "manual_token"])

    async def async_step_core_token(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Use a copy of the core integration's token for this host."""
        if self.source != SOURCE_REAUTH:
            return await self._check_token(core_token_for(self.hass, self._host) or "")
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        token = core_token_for(self.hass, entry.data[CONF_HOST]) or ""
        return await self._update_same_device(entry, entry.data[CONF_HOST], token, errors) or self._reauth_form(errors)

    async def async_step_manual_token(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for a token and check it against the controller."""
        if user_input is None or not (token := user_input[CONF_TOKEN].strip()):
            return self._token_form({} if user_input is None else {"base": "invalid_auth"})
        return await self._check_token(token)

    async def async_step_settings(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Collect max FPS (and the LED offset after the first entry), refusing setup while another program holds UDP 4048."""
        errors: dict[str, str] = {}
        if user_input is not None:
            if ddp_listener(self.hass).held or await port_free(const.DEFAULT_PORT):
                return self.async_create_entry(
                    title=self._title,
                    data=self._data,
                    options={
                        CONF_MAX_FPS: clamp_max_fps(user_input[CONF_MAX_FPS]),
                        CONF_TRANSITION: DEFAULT_TRANSITION,
                        CONF_LED_OFFSET: clamp_led_offset(user_input.get(CONF_LED_OFFSET, 0)),
                    },
                )
            errors["base"] = "port_in_use"
        schema, prefill = settings_form(self.hass)
        schema = self.add_suggested_values_to_schema(schema, user_input or prefill)
        return self.async_show_form(step_id="settings", data_schema=schema, errors=errors)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """The controller rejected the stored token; offer the core one only when it differs."""
        core = core_token_for(self.hass, entry_data[CONF_HOST])
        if core and core != entry_data[CONF_TOKEN]:
            return self.async_show_menu(step_id="token_source", menu_options=["core_token", "reauth_confirm"])
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for a new token; the core token is never put in the form."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            if not (token := user_input[CONF_TOKEN].strip()):
                errors["base"] = "invalid_auth"
            elif result := await self._update_same_device(entry, entry.data[CONF_HOST], token, errors):
                return result
        return self._reauth_form(errors)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Change the host or token in place; an empty token keeps the stored one."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            host = bare_host(user_input[CONF_HOST])
            if host is None:
                errors["base"] = "invalid_host"
            else:
                token = user_input.get(CONF_TOKEN, "").strip() or entry.data[CONF_TOKEN]
                if result := await self._update_same_device(entry, host, token, errors):
                    return result
        # The stored token is never sent back to the browser.
        schema = self.add_suggested_values_to_schema(RECONFIGURE_SCHEMA, {CONF_HOST: (user_input or entry.data)[CONF_HOST]})
        return self.async_show_form(step_id="reconfigure", data_schema=schema, errors=errors)

    async def _update_same_device(
        self, entry: ConfigEntry, host: str, token: str, errors: dict[str, str]
    ) -> ConfigFlowResult | None:
        """Probe, refuse another controller, then update host and token and reload; None means errors was filled."""
        try:
            info, led_count = await probe(self.hass, host, token)
        except UnsupportedDevice as err:
            return self.async_abort(reason=err.reason, description_placeholders={"model": err.model})
        except ProbeError as err:
            errors["base"] = err.key
            return None
        # The unique id never changes (entities key on it); a host-keyed one has no serial to compare.
        host_keyed = entry.data.get(CONF_HOST_KEYED, entry.unique_id == entry.data[CONF_HOST])
        if not host_keyed and not info.serial:
            return self.async_abort(reason="no_serial")
        await self.async_set_unique_id(info.serial or host)
        if not host_keyed:
            self._abort_if_unique_id_mismatch(reason="wrong_device")
        return self.async_update_reload_and_abort(
            entry,
            data_updates={
                CONF_HOST: host,
                CONF_TOKEN: token,
                CONF_HOST_KEYED: host_keyed,
                CONF_MODEL: info.model,
                CONF_LED_COUNT: led_count,
            },
        )

    async def _check_token(self, token: str) -> ConfigFlowResult:
        """Probe the controller with the token, then move on to the settings or back to the step that can fix it."""
        try:
            info, led_count = await probe(self.hass, self._host, token)
        except UnsupportedDevice as err:
            return self.async_abort(reason=err.reason, description_placeholders={"model": err.model})
        except ProbeError as err:
            if err.key == "invalid_auth":
                return self._token_form({"base": err.key})
            return self._host_form({CONF_HOST: self._host}, {"base": err.key})
        await self.async_set_unique_id(info.serial or self._host)
        self._abort_if_unique_id_configured()
        self._title = info.name or self._host
        self._data = {
            CONF_HOST: self._host,
            CONF_TOKEN: token,
            CONF_LED_COUNT: led_count,
            CONF_MODEL: info.model,
            CONF_HOST_KEYED: not info.serial,
        }
        return await self.async_step_settings()

    def _host_form(self, suggested: dict[str, Any] | None, errors: dict[str, str]) -> ConfigFlowResult:
        schema = self.add_suggested_values_to_schema(HOST_SCHEMA, suggested)
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors, last_step=False)

    def _reauth_form(self, errors: dict[str, str]) -> ConfigFlowResult:
        return self.async_show_form(step_id="reauth_confirm", data_schema=TOKEN_SCHEMA, errors=errors)

    def _token_form(self, errors: dict[str, str]) -> ConfigFlowResult:
        return self.async_show_form(step_id="manual_token", data_schema=TOKEN_SCHEMA, errors=errors, last_step=False)
