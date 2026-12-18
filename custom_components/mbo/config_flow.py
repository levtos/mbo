"""Account and per-calendar options."""

import hashlib

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, OptionsFlow
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import DOMAIN
from .dav import Client, Failure


def multi(choices):
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=[
                selector.SelectOptionDict(value=key, label=name)
                for key, name in choices.items()
            ],
            multiple=True,
        )
    )


def client(hass, data):
    return Client(async_get_clientsession(hass), data["username"], data["password"])


class Flow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    def async_get_options_flow(config_entry):
        return Options()

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input:
            name = user_input["username"].strip().lower()
            user_input["username"] = name
            await self.async_set_unique_id(hashlib.sha256(name.encode()).hexdigest())
            self._abort_if_unique_id_configured()
            if "@" not in name or ":" in name:
                errors["base"] = "invalid_auth"
            else:
                try:
                    self.found = await client(self.hass, user_input).discover()
                except Failure as exc:
                    errors["base"] = (
                        "invalid_auth"
                        if exc.code == "auth_required"
                        else "cannot_connect"
                    )
                else:
                    if self.found:
                        self.login = user_input
                        return await self.async_step_select()
                    errors["base"] = "no_calendars"
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {vol.Required("username"): str, vol.Required("password"): str}
            ),
            errors=errors,
        )

    async def async_step_select(self, user_input=None):
        if user_input and user_input["calendars"]:
            return self.async_create_entry(
                title="MBO",
                data=self.login,
                options={
                    "calendars": {k: self.found[k] for k in user_input["calendars"]}
                },
            )
        return self.async_show_form(
            step_id="select",
            data_schema=vol.Schema(
                {
                    vol.Required("calendars"): multi(
                        {k: v["name"] for k, v in self.found.items()}
                    )
                }
            ),
        )

    async def async_step_reauth(self, entry_data):
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        errors = {}
        if user_input:
            entry = self._get_reauth_entry()
            try:
                await client(self.hass, {**entry.data, **user_input}).discover()
            except Failure as exc:
                errors["base"] = (
                    "invalid_auth" if exc.code == "auth_required" else "cannot_connect"
                )
            else:
                return self.async_update_reload_and_abort(
                    entry, data_updates={**user_input, "auth_blocked": False}
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required("password"): str}),
            errors=errors,
        )


class Options(OptionsFlow):
    found: dict[str, dict]

    async def async_step_init(self, user_input=None):
        old = self.config_entry.options["calendars"]
        if user_input is not None:
            self.selected = {
                k: {
                    **old.get(k, {}),
                    **self.found.get(k, {}),
                    "missing": k not in self.found,
                }
                for k in user_input["calendars"]
            }
            self.todo = list(self.selected)
            return await self.async_step_settings()
        try:
            self.found = await client(self.hass, self.config_entry.data).discover()
        except Failure as exc:
            if exc.code == "auth_required":
                if hasattr(self.config_entry, "runtime_data"):
                    self.config_entry.runtime_data.reauth()
                else:
                    self.config_entry.async_start_reauth(self.hass)
            return self.async_abort(reason="cannot_connect")
        names = {
            k: v["name"]
            + (" (−)" if k not in self.found else " (+)" if k not in old else "")
            for k, v in {**old, **self.found}.items()
        }
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {vol.Required("calendars", default=list(old)): multi(names)}
            ),
        )

    async def async_step_settings(self, user_input=None):
        if user_input is not None:
            self.selected[self.todo.pop(0)].update(user_input)
        if not self.todo:
            return self.async_create_entry(title="", data={"calendars": self.selected})
        cal = self.selected[self.todo[0]]
        fields = {
            vol.Required(k, default=cal.get(k, v)): vol.All(
                vol.Coerce(int), vol.Range(min=low, max=high)
            )
            for k, v, low, high in (
                ("past", 1, 0, 120),
                ("future", 25, 1, 120),
                ("interval", 15, 1, 10080),
                ("age", 24, 1, 8760),
            )
        }
        return self.async_show_form(
            step_id="settings",
            description_placeholders={"calendar": cal["name"]},
            data_schema=vol.Schema(fields),
        )
