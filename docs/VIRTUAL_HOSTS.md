# Virtual hosting

A single QCS listener can serve up to 64 configured authorities, including
the primary site. The QLH1 client selects the authority in its encrypted
HELLO. QCS checks the selected site's service, scope, context and limits before
serving requests. Each association is bound to that site. To visit another
site, connect again with its matching client profile. Unknown authorities
are rejected.

## Configure the listener

Generate a primary site with `qcs init`. Leave its `[server]` and optional
`[handlers]` sections in place. Create a separate directory for the second site
and add an entry to the server TOML. Paths are relative to that file.

```toml
[[virtual_hosts]]
authority = "docs.ql:443"
service = "qcs/docs/v1"
scope_id = "d7d04af658bb4efcb206ad54d6585cc1fb196baa7db5678789b77bd5cf1fa8345"
root = "docs-site"
index = ["index.html"]
max_body_bytes = 1048576
```

Set a deployment-specific scope identifier, for example using
`openssl rand -hex 32`. Repeat the table for each additional authority. Each
site has its own index list, QLH1 limits and optional
`[virtual_hosts.handlers]` table placed immediately after its site settings.
Sites without a handler table serve static content. Virtual hosts use the
listener's bind address, UDP port, identity, peer pin, session timeout and
cryptographic suite. Authority ports are part of the QLH1 profile. The
listener's UDP port is set separately in `[server].port`.

Document roots must be disjoint. Keep the listener TOML, identities and
handler files outside all served roots. Validate the configuration and start
the shared listener as usual.

```sh
qcs check --config server.toml
qcs serve --config server.toml
```

## Connect to a site

Copy the working primary client TOML. Set the copy's `[server]` authority,
service, scope and any custom QLH1 limits to match the virtual host. Keep the
client's identity, server pin and destination UDP port. Use the resulting
profile with the existing client.

```sh
qcs fetch --config docs-client.toml --host 127.0.0.1 --path /
```

## Deployment boundary

QCS still admits one pinned peer and handles one association at a time per
listener. That peer can request any configured site. All application
handlers on one listener run under the server's OS identity. Use separate
QCS processes and OS identities for mutually untrusted publishers or sites
that require different peer access.
