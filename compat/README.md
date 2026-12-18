# OpenAI request headers in Codexy

The built-in `openai` provider accepts request headers directly. Put the following
in `CODEX_HOME/codexy.toml` (normally `~/.codex/codexy.toml`). A separate
`openai-compat` provider is no longer needed for a request-version override.

```toml
[model_providers.openai.http_headers]
version = "0.177.4"
```

`model_provider` stays `openai`, or may be omitted to use the default. The value
above controls the outbound HTTP `version` header. Future changes use the same
configuration entry; rebuilding a different compatibility provider is unnecessary.
Codexy's CLI and VS Code launcher apply these overrides only to their backend.
The shared `config.toml` stays readable by older official Codex clients, which
reject built-in OpenAI overrides in that shared file.

Header values may also come from environment variables:

```toml
[model_providers.openai.env_http_headers]
version = "CODEXY_OPENAI_REQUEST_VERSION"
```

The provider identity, default inference endpoint, official account authentication,
organization/project headers, and catalog-host validation remain built in. When no
version override is supplied, the runtime reports its normal request version.

This requires the Codexy backend containing built-in OpenAI header support. A stock
backend that ignores OpenAI provider headers cannot gain this feature from the
configuration alone. Start a fresh backend after changing the configuration.

The migration installer first backs up local settings. It removes the former
compatibility alias only when no saved thread, rollout metadata, or configured
profile depends on it. Current sessions are not stopped by installation.

Validation receipts:

- `openai-headers-validation.json`: actual outbound headers captured from isolated
  backend requests against a local mock Responses service.
- `openai-install-receipt.json`: local activation and configuration migration.
