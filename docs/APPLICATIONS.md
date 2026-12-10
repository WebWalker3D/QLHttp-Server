# Running applications with Quantum Content Server

QCS serves static resources and executes explicitly configured PHP, CGI and Node.js applications over authenticated QLHttp sessions. Use `qcs fetch` as the reference client. A conventional browser cannot connect until it has a compatible QLHttp implementation.

The portable runtime bundle contains the runtimes listed in its manifest. Source installation alone does not install PHP or Node. Use `qcs verify-bundle` to check a portable package and `qcs self-test` to exercise its transport and included runtimes.

## Configuration paths and routing

Every path in a TOML configuration is relative to that configuration file unless it is absolute. Private identities, peer pins, runtime executables, PHP ini files and Node application modules must remain outside the document root. PHP scripts and explicitly enabled CGI programs live inside that root. Node modules live outside it because `.js` and `.mjs` may also be public browser assets.

Edit the existing `[handlers]` section when one is present; TOML does not allow duplicate sections.

Routing follows these rules:

1. An enabled PHP runtime executes a requested `.php` file, including PHP files inside a CGI route.
2. An enabled CGI prefix executes the selected program in that route.
3. Directory indexes use the configured `server.index` order. A selected PHP index executes when PHP is enabled. Directory requests without a final slash redirect to the slash form while preserving the query.
4. A configured Node route handles the exact prefix and its descendants. `/api` handles `/api` and `/api/items`, but not `/apiary`. `/` sends all remaining requests to Node, including paths that might otherwise be static resources.
5. A PHP front controller, when configured, handles missing paths outside an applicable Node route. Existing static resources still use QCS static serving. Missing explicit `.php` paths return `404`.
6. Remaining requests use static serving. Disabled PHP and other protected source/config files return `404`, including when selected as directory indexes.

Static responses support GET/HEAD, validators, preconditions and one byte range. Request and response bodies have known lengths and the configured body cap; this release does not expose an unbounded application streaming API.

## PHP without PHP-FPM

The portable bundle's `qcs init --directory my-site` creates separate server/client identities and a server configuration pointing at bundled PHP when available. The generated root includes a static landing page. Add PHP files to that root, or point `server.root` at your application.

For an existing configuration, set the PHP runtime and ini explicitly:

```toml
[server]
# Keep the identity, peer, authority, service and scope settings from your config.
index = ["index.html", "index.htm", "index.php"]

[handlers]
php_cgi = "/opt/qcs/runtimes/php/bin/php-cgi"
php_ini = "/opt/qcs/runtimes/php/php.ini"
timeout_seconds = 5
```

The examples above are settings to incorporate into a complete configuration. Run `qcs check --config server.toml` after editing.

QCS starts a PHP-CGI worker for each verified request. It passes the body and CGI variables that PHP uses for `$_GET`, `$_POST`, `$_FILES`, cookies, authorization and request headers. The adapter preserves the original request URI and query, repeated response cookies, response status and redirects. HEAD responses omit the body and retain representation length when the runtime supplies it.

PHP ini scanning from the ambient host environment is disabled. A configured ini is passed with `-c`; without one, QCS passes `-n`. Select an ini that loads the extensions your application needs. The bundled runtime wrapper sets its own bundled library and extension paths.

The included [hello.php](../examples/site/hello.php) accepts a query or URL-encoded form:

```sh
qcs fetch --config client.toml --host 127.0.0.1 --path '/hello.php?name=Blaine'
qcs fetch --config client.toml --host 127.0.0.1 --path /hello.php \
  --header 'content-type: application/x-www-form-urlencoded' --data 'name=Blaine'
```

These commands assume `hello.php` has been copied into the configured root. Headers and status are written to stderr; the verified response body goes to stdout. `--output result.json` writes the body to a new file and refuses to overwrite an existing file.

### PHP front controllers

Applications that route friendly URLs through `index.php` can use:

```toml
[handlers]
php_cgi = "/opt/qcs/runtimes/php/bin/php-cgi"
php_ini = "/opt/qcs/runtimes/php/php.ini"
php_front_controller = "/index.php"
```

For `/articles/example?preview=1`, QCS executes `/index.php`, sets `SCRIPT_NAME` to `/index.php`, and retains `/articles/example?preview=1` as `REQUEST_URI`. Static files that exist remain directly served. The front-controller file must exist in the configured document root.

Sessions can persist between worker processes when the configured session directory is writable by the QCS OS user. Uploads require a writable temporary/upload destination. Put private application state outside the public document root and explicitly configure the application to use it.

Bundled PHP does not supply an application's database, credentials, plugins or external services. MySQL client extensions permit PHP to connect to a MySQL-compatible service; they do not embed a database server. WordPress installation, administration and plugin compatibility require separate end-to-end qualification.

## Server-side Node.js modules

Configure the Node executable and an application module outside the public root:

```toml
[handlers]
node = "/opt/qcs/runtimes/node/bin/node"
node_app = "apps/hello.mjs"
node_route = "/api"
timeout_seconds = 5
```

Copy the [hello module](../examples/apps/hello.mjs) to that application path. The process runs from the document root, so use module-relative paths when importing private application resources.

A module exports a default handler or a named `handler`. CommonJS modules may export the function directly or expose `exports.handler`. The handler can be asynchronous:

```js
export default async function handle(request) {
  return {
    status: 200,
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ path: request.path, received: request.body.length }),
  };
}
```

The request object contains:

| Property | Value |
|---|---|
| `method` | Validated uppercase method |
| `url` | Original origin-form target, including the encoded path and query |
| `path` | Decoded path |
| `query` | Raw query string without `?`; parse with `URLSearchParams` |
| `headers` | Object with lowercase field names |
| `body` | Verified request body as a Node `Buffer` |

Return either a WHATWG `Response` or an object with `status`, `headers` and `body`. The status defaults to `200`. The body is a string or `Uint8Array`/`Buffer`, or may be omitted. Object headers may be an object or an ordered array of `[name, value]` pairs. Use pairs to emit repeated `set-cookie` fields in the intended order. Header values must fit QLH1's printable ASCII field profile; unsupported headers and invalid response framing become a bounded `502` response.

A WHATWG response body is consumed into bounded storage before QCS sends its declared length and digest. Its stream must emit `Uint8Array` chunks. This permits handlers to construct a response with Web APIs, but does not provide live streaming to the remote client.

```sh
qcs fetch --config client.toml --host 127.0.0.1 --path '/api?name=Blaine'
qcs fetch --config client.toml --host 127.0.0.1 --path /api --data 'request body'
```

Each request gets a fresh Node process. Module globals and in-memory sessions disappear after the response. Persistent state belongs in a separately configured store. A handler must return its response; it must not call `listen()` or write the response to stdout. Standard `console` output is separated from response bytes and discarded with worker diagnostics in this release. Application error details are not returned to the client.

This interface runs actual Node.js with Node APIs. Existing Express, Next.js or other applications that expect a persistent HTTP listener need an adapter or application changes. QCS does not claim drop-in compatibility with those servers.

## CGI and compiled programs

Enable a dedicated route explicitly:

```toml
[handlers]
cgi_dir = "/cgi-bin"
timeout_seconds = 5
```

Place an executable CGI program beneath `site/cgi-bin/`. Compiled Rust/C/C++ programs can use CGI directly. A script requires the interpreter named by its shebang; enabling CGI does not install arbitrary interpreters.

Read the request body from stdin. Write response headers, a blank line and the body to stdout:

```text
Status: 201 Created
Content-Type: text/plain
Set-Cookie: session=example; Path=/

Created
```

QCS derives the actual content length and rejects a conflicting supplied length. A `Location` field without `Status` becomes `302`. Chunked transfer encoding is not accepted from a CGI worker. Missing programs return `404`, non-executable programs return `403`, invalid/failed application output returns `502`, and worker deadlines return `504`.

QCS passes script files through retained descriptors so an ordinary pathname replacement between validation and execution does not switch the selected script. Workers inherit no server identity keys or arbitrary environment variables. Safe request headers become CGI `HTTP_*` variables; `Proxy` does not become `HTTP_PROXY`.

## Execution and trust boundaries

Application code is trusted code running under the QCS OS user. Workers have bounded input/output, wall-clock deadlines, CPU/core/file-descriptor limits and process-group cleanup. PHP/CGI additionally have an address-space limit. Node has a JavaScript heap limit; V8's virtual-address reservations mean the adapter does not impose the same address-space cap. Use OS/container controls when a total memory limit or filesystem/network confinement is required.

These controls do not sandbox arbitrary uploaded code. A worker that deliberately creates a new session can escape ordinary process-group cleanup. Applications must not run with access to server private keys or unrelated sensitive directories.

The server dispatches handlers synchronously within one authenticated association. A running handler can delay that association's transport polling; per-request processes are not a concurrent application worker pool. Cancellation cannot undo a handler's side effects. State-changing operations should have application-level idempotency and durable transaction handling.

The wire profile, public browser admission and Feather integration have their own qualification requirements. See [architecture](ARCHITECTURE.md), [security](SECURITY.md) and [roadmap](ROADMAP.md).
