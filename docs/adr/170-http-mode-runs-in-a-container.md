# 170. HTTP mode runs in a container

## Status

Accepted

## Context

The image and the HTTP transports were documented but did not work:

- The Dockerfile copied the packages to `/home/zbbx/.local` while the user's
  home is `/app`, so Python never looked there and the server could not
  import itself.
- `main()` passed `host` and `port` to `FastMCP.run()`, which has not taken
  them since mcp 1.30, so `--transport sse|streamable-http` failed at start.
  The test's fake `run` accepted any keyword, which hid it.
- The SDK's DNS-rebinding guard admits only localhost `Host` headers. A
  client on a container network (`http://<service>:8000/mcp`) got `421`.

## Decision

- The image sets `PYTHONUSERBASE` to where the packages are.
- Host and port go to `mcp.settings`; `run()` gets only the transport. The
  test fake has the real signature, and a test pins it to `FastMCP.run`.
- **The guard is always on.** It admits localhost plus the hosts in
  `ZABBIX_ALLOWED_HOSTS` (comma-separated `host:port` or `host:*`), such
  as a container's service name. Turning it off for a network bind would
  let a web page reach the server through a rebound DNS name.
- **`--host` defaults to `127.0.0.1`.** A plain `--transport
  streamable-http` serves only this machine; the image passes
  `--host 0.0.0.0` itself and keeps SSE as its default transport. The
  compose example publishes the port on `127.0.0.1` only and sets
  `ZABBIX_READ_ONLY=true`.
- The HTTP server has no login of its own. A network deployment runs with
  `ZABBIX_READ_ONLY=true`, on a private network, and behind
  authentication if anything outside that network can reach it.

## Consequences

- `docker run -e ZABBIX_ALLOWED_HOSTS=<service>:* …` serves `/mcp` with
  a read-only root filesystem, a `/tmp` tmpfs and no capabilities.
- Before this release a plain HTTP start bound every interface; it now
  binds localhost unless told otherwise.
