# Legacy MCP discovery negotiation

The existing VM pins MCP Python SDK 1.29.0. It serves the legacy initialize-based
protocol and does not implement the self-contained 2026-07-28 protocol. Hosted
ChatGPT probes `server/discover` while refreshing an app. The v1 SDK logs request
validation errors for that method without promptly providing the negotiation
error, so app refresh times out even when legacy tool listing and calls work.

The signed connector includes `legacy_stdio.py`. It answers only a valid
JSON-RPC `server/discover` request with `-32601 Method not found`, retaining the
request ID. It does not advertise modern protocol support. Every other frame
passes to the same signed application as unchanged bytes, with serialized
stdout writes and a one-MiB frame bound. Parent shutdown terminates its MCP
child, not separately dispatched shell job units. No HTTP listener, credential,
authority, trading handler or approval bypass is introduced.

The upstream tunnel investigation documents legacy error negotiation and the
hosted sequence `server/discover`, two `initialize` calls,
`notifications/initialized`, `tools/list`, and real `tools/call`:
https://github.com/openai/tunnel-client/issues/41

The installed acceptance job runs that sequence with the actual pinned SDK and
the connector's real tool registration. Subprocess tests also verify unchanged
Unicode/multiline argument bytes, oversized-input rejection and shutdown. This
does not prove hosted acceptance; after signing and activation, refresh tools in
the existing app settings and verify its actual chat calls and durable receipts.

The runtime dependency remains pinned. No shared Python environment or trading
service is updated by this compatibility change.
