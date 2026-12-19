# Optional VariFlight relay

GitHub Pages cannot read the upstream session ID: `Mcp-Session-Id` is mandatory and the provider does not list it in `Access-Control-Expose-Headers`.

1. After selecting and authorizing a cloud account, deploy `variflight.mjs` as a Cloudflare Worker in that account, with the platform's request and trace logging disabled. Apply a rate limit to the route. No API key is required at deploy time.
2. Set `VARIFLIGHT_RELAY` in `docs/web-board.js` to the Worker's HTTPS URL ending in `/variflight`. Deploy Pages and test from `https://uotonloong.github.io/FlightBoard/`. The worker intentionally accepts only this site's origin (not a substitute for authentication; each caller supplies their own upstream key).
3. The visitor's key is passed in the Authorization header, transiently handled by this Worker, and forwarded only to the fixed official VariFlight MCP endpoint. Do not put keys in files or enable credential/header logging. Revise the dialog disclosure to tell visitors that their key passes through this project owner's relay.
4. The Worker accepts only one of five airport codes and calls only the provider's fixed airport-board and airport-weather tools. It does not act as a generic proxy. No credentials or flight data are stored by application code.
