# Routing and Verify session summary

- **Manual Route.** Shortened the toolbar label to Route. Flight lines use legal access points on connected metal. Hand routing can finish on another pad or wire on the same net.
- **Maze to Destination.** The preview solves two legs through the cursor. A click places the first leg, and reaching the locked destination ends the route automatically.
- **Unroute Branch and Move Routed.** Activate Unroute Branch, then click the branch. Ownership survives save and reopen and protects shared trunks. Move Routed can reconnect owned branches after a move.
- **Layout sidebar.** The header shows schematic freshness. Verify filters All, Connectivity, and DRC with click-to-zoom. It also shows deck progress and failure reasons, keeps available markers visible on failure, and clears the notice after a successful retry.

The routing, SDL, Live DRC, and sidebar suites passed 169 tests. The standalone Live DRC GUI check also passed.

Hands-on Move Routed validation and maze interaction refinements remain deferred. Whole-net unroute and ECO rip-up remain follow-ups. See the [roadmap](ROADMAP.md) for the remaining work.
