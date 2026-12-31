# ADR 0003: inference configuration and secret management

Status: accepted by Kenneth Pouncey, 2026-12-27, after independent architectural and source-code review. Implemented in Milestone 03, checkpoint 03.1A.

## Context

Nexus will connect to several inference providers, some local and some in the cloud. It needs to describe those connections, keep their credentials out of logs and responses, and keep working unchanged for people who configure none.

- Configuration already uses Pydantic Settings: frozen models read from explicit arguments, `NEXUS_*` variables and TOML.
- No inference adapter exists yet, so a configuration must not suggest that inference works.
- The API has no authentication, and Nexus runs as one process for one operator.
- Dependencies are kept to a minimum.

The [specification](../specifications/milestone-03-inference.md) has the exact schema and rules. This record explains the choices.

## Decisions

### 1. Flat, named profiles

A profile holds provider, adapter, endpoint, model and credential reference together. Provider and adapter are separate fields, because several providers share a protocol and one provider may have several profiles.

*Alternative:* separate provider and profile tables avoid repeating a URL when two profiles share a provider, but need cross-references, and no profile can be read on its own.

### 2. Settings hold references to secrets, never secrets

`api_key_env` names a variable. `resolve_api_key` returns its value as a `SecretStr`. Settings can therefore be logged or serialized without containing a key, unless one was entered in the wrong field.

`NEXUS_*` is reserved for settings, and `api_key_env` cannot refer to it. A variable is either a setting, which may be shown, or a credential, which may not.

*Alternatives:*

- **`SecretStr` fields in the settings** are masked when printed, but everything that receives the settings also receives every key.
- **`load_dotenv()`** is shorter, but copies all keys into the process environment, which child processes inherit.
- **A system keychain or secret manager** protects keys at rest, but adds a dependency and differs between a Mac and a Raspberry Pi.

### 3. One source order

Explicit arguments, process environment, `.env`, TOML, defaults. Endpoints are overridden through their `NEXUS_*` setting. Conventional names such as `OPENAI_BASE_URL` are not read, so an unrelated shell variable cannot redirect a key.

`.env` is read literally. Pydantic's dotenv source always expands `${NAME}`, which would alter a key containing that text. Nexus therefore reads the file with `python-dotenv` and gives Pydantic's source only the `NEXUS_*` entries. The whole file is parsed each time; the limit is on which credential is resolved and passed on, not on what is read from disk.

### 4. Validation, activation and resolution are separate

Validation runs at every startup and needs no key. Activation belongs to `NexusRuntime`, which every entry point constructs, and currently always refuses. Resolution happens during activation, for the active profile only. An unused cloud profile therefore never requires a key.

*Alternative:* a check in the command line would be simpler, but `create_app` would bypass it.

### 5. HTTPS is decided by the endpoint

Plain HTTP is accepted only when the host has a local form, and with a credential only on loopback. The provider's name plays no part: it is a label chosen by the operator, and an OpenAI-compatible service may well run at home.

*Alternatives:* a list of cloud providers would need maintenance and could be wrong. A "local or cloud" field would be one more claim that nobody checks. Resolving names would make validation depend on the network, and the answer could change afterwards.

### 6. Configuration errors contain only known text

`load_settings` reports known field names, positions, error types and fixed messages. It raises after leaving the `except` block, so that the original error, which holds the rejected values, is not attached. Names that Nexus does not define are shown as `<name>`, because a key may have been entered as a name.

*Alternative:* Pydantic's `hide_input_in_errors` alone is not enough. Structured errors, some messages and chained errors still contain the value. It stays on as a second layer.

### 7. Pydantic's settings debugging is refused

With `PYDANTIC_SETTINGS_DEBUG` on and its logger at `DEBUG`, Pydantic logs the raw content of every source before validation, so decision 6 comes too late. Tests reproduce this. Nexus refuses to load settings while the variable has any value. The check is in `load_settings` and in the public hook that Pydantic calls before it combines or logs the sources, so constructing `Settings` directly is covered too.

*Alternatives:*

- **A warning in the documentation** does not prevent the leak.
- **Disabling or filtering Pydantic's logger** changes logging for the whole process.
- **Overriding Pydantic's logging method** relies on a private name, and would fail silently if it were renamed.
- **Refusing only the values that enable it** would copy Pydantic's private list, which may grow. The cost is that `0` is refused as well.

## Consequences and limitations

- Existing configuration keeps working. Configuration errors are less specific: a mistyped name appears as `<name>`.
- **Redaction is not universal.** A secret entered in a valid field that is meant to be shown, such as a device name, will be shown. So will one in a path within `base_url`, if settings are logged.
- **Constructing `Settings` directly** raises Pydantic's own error for invalid values. Its text hides them, but its `errors()` method does not. The application uses `load_settings`.
- **`.env` is plain text.** Its protection is file permissions and Git's ignore rules. `SecretStr` prevents accidental display; it does not encrypt.
- **A hostname does not establish trust.** `.local` and private addresses may be on a hostile network, and DNS may point a name anywhere.
- **The endpoint is not the whole route.** A redirect can send a request to another origin, and a proxy can carry even loopback traffic off the machine. Validation cannot see either. Each adapter must define its redirect and proxy behavior, never log request headers, and test this.
- Settings are fixed at startup. Changing a key or endpoint needs a restart. **Addition, 2026-12-28:** six settings of voice are an exception. They form one immutable snapshot that an explicit reload replaces, and each voice turn keeps the one with which it began. They concern no key and no endpoint; see the [settings page](../specifications/settings-page.md#5-mechanism). **Addition, 2026-12-31:** MCP servers get a file, a source for keys and an activation of their own, approved and not implemented: [ADR 0015](0015-mcp-server-configuration-and-credential-boundaries.md). For models, nothing changes.

## Reconsider when

- Settings become editable in the browser. (Since 2026-12-28, this is so for voice and speech settings, on the computer that runs Nexus only and as a [limited exception](../specifications/settings-page.md#12-decisions).) That needs authentication, persistence and rules for who may change where a key is sent. For MCP servers, [ADR 0015](0015-mcp-server-configuration-and-credential-boundaries.md) has such rules, without a login.
- Nexus serves several users or tenants, or runs where plain-text files are unacceptable. Consider a keychain or secret manager.
- Keys must be rotated without a restart, or expire, as with OAuth.
- Profiles that share a provider become common enough that repetition causes mistakes.
- A LAN service needs both a credential and plain HTTP. Prefer adding TLS to widening the exception.
- Pydantic Settings can turn off interpolation or stops logging raw values. The matching workaround can then be removed.

## Related documents

- [Milestone 03 specification](../specifications/milestone-03-inference.md): the authoritative schema, precedence and rules.
- [ADR 0002](0002-harness-execution-architecture.md): the harness, which does not depend on this configuration.
