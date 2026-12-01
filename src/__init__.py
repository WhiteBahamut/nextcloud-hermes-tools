"""nextcloud-tools: a Hermes Agent directory plugin exposing the `nextcloud` toolset.

Repo root == plugin directory: ``cp -r /workspace ~/.hermes/plugins/nextcloud-tools``
installs it for one profile. Credentials come from that profile's ``.env``
as ``NC_SERVER_URL`` / ``NC_USER`` / ``NC_APP_PASSWORD`` (preferred; the
``TALK_*`` names work as fallback), read profile-scoped
via ``agent.secret_scope.get_secret_str`` — never ``os.getenv``.
"""

import logging

log = logging.getLogger(__name__)

TOOLSET = "nextcloud"


def register(ctx):
    from . import (
        client,
        compat,
        guardrails,
        stats,
        tools_cal,
        tools_contacts,
        tools_files,
        tools_misc,
        tools_notes,
        tools_search,
        tools_shares,
        tools_talk,
    )

    client.configure(ctx)
    redacted = client.register_host_redaction(ctx)
    if redacted:
        log.debug("registered %d host redaction pattern(s) for the NC_*/TALK_* credentials", redacted)
    log_level = client.set_log_level()
    disabled = {str(t) for t in (ctx.get_config("disabled_tools", []) or [])}
    ungated = {str(t) for t in (ctx.get_config("ungated_tools", []) or [])}
    if "nc_ocs" in ungated:
        log.warning(
            "ungated_tools contains 'nc_ocs': the generic OCS escape hatch is exempt "
            "from the approval gate for ALL methods; prefer per-method entries like 'nc_ocs:GET'"
        )
    registered = 0
    for module in (
        tools_files,
        tools_search,
        tools_shares,
        tools_talk,
        tools_cal,
        tools_contacts,
        tools_notes,
        tools_misc,
    ):
        for name, schema, handler in module.TOOLS:
            if name in disabled:
                continue
            registered += 1
            handler.__name__ = name  # the tool() wrapper logs under the tool name
            ctx.register_tool(
                name=name,
                toolset=TOOLSET,
                schema=schema,
                handler=handler,
                check_fn=client.configured,
                # the three NC_* names; the TALK_* fallbacks are declared in
                # plugin.yaml optional_env and resolved at runtime by client._secret
                requires_env=list(client.ENV_ALIASES.values()),
                description=schema["description"],
            )
    ctx.register_hook("pre_tool_call", guardrails.guard)
    ctx.register_hook("post_tool_call", stats.observe)  # usage-stats observer; never raises
    ctx.register_hook("on_session_start", compat.on_session_start)  # deferred /status.php probe; observer
    log.info("nextcloud-tools registered %d tools, %d disabled, log_level=%s", registered, len(disabled), logging.getLevelName(log_level))
    # Hermes version only — no network in register() (doctor blocks sockets there);
    # the Nextcloud /status.php probe runs once on the first on_session_start.
    compat.check_hermes_version()
