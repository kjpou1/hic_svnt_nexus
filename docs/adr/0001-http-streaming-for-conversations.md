# ADR 0001: HTTP streaming for text conversations

Status: accepted by Kenneth Pouncey, 2026-12-26. Implemented in Milestone 02, step 2.

## Context

The browser must send a message, follow the run and cancel it. Traffic after the message flows only from server to client. Nexus runs as one Uvicorn worker, listens on loopback by default and has no authentication. The harness reports a run as an async generator of events, independent of transport.

## Decision

A message is an HTTP `POST` with a JSON body. The response is a stream of newline-delimited JSON (`application/x-ndjson`), one run event per line. Closing the request cancels the run.

The route opens the run in a FastAPI dependency that uses `yield`, so the conversation is claimed before response headers are sent and released when the request ends.

## Alternatives

- **WebSocket.** Needed once the server must start a message or audio must flow both ways. For text it would require our own message format for requests, errors and cancellation, code to multiplex runs over one connection, and an origin check, because browsers allow any website to open a WebSocket to localhost.
- **Server-Sent Events.** The browser's `EventSource` cannot send a `POST`, so its main benefit, automatic reconnection, would be unavailable.
- **Polling.** Requires runs that outlive requests, with their own storage and cleanup.

## Evidence

Checked on 2026-12-26 with temporary scripts, using FastAPI 0.168.5, Starlette 1.11.2 and Uvicorn 0.58.0:

- When the client disconnected while a skill was silent, the run was cancelled at once.
- With the dependency described above, a second message in a busy conversation received a 409.
- The conversation was free again after a disconnect, and after a route that failed before streaming.
- A body sent without a JSON content type was rejected with a 422.

## Consequences

- Refusals are ordinary status codes. Once streaming has started the status is always 200, so later failures are reported as a `run_failed` event.
- A stream that ends without a terminal event means that the outcome is unknown to the client. There is no resumption.
- Cancellation on disconnect depends on the server stack. Starlette stops watching for disconnects if the server announces ASGI spec version 2.4 or later; Uvicorn 0.58.0 announces 2.3. `tests/integration/test_conversations_api.py` covers this over a real socket.
- httpx's in-process `ASGITransport` buffers the response, so it cannot test streaming.
- The origin protection of JSON requests covers messages only. Creating a conversation has no body and can be triggered by other websites; see the security concerns in the [specification](../specifications/milestone-02-agent-harness.md#security-concerns).
- Proxies may hide a disconnect, so that a stopped run continues until it ends or times out. This was observed with VS Code's port forwarding. An explicit cancel request would avoid it.
- Proxies may buffer the stream. Check this before using Cloudflare Tunnel.
- WebSocket can be added for voice or notifications without changing the harness.
