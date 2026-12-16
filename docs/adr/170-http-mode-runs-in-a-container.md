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
- The guard stays on for a localhost bind and is off for any other bind,
  the SDK's own rule for a server built with that host (as in the sibling
  YouTrack server). A network bind belongs on a private network; the
  server has no authentication of its own.

## Consequences

- `docker run … --transport streamable-http` serves `/mcp` with a
  read-only root filesystem, a `/tmp` tmpfs and no capabilities.
- A deployment that exposes the port beyond a private network must put
  authentication in front of it, as before.
