# Twiggy Genie — Architecture

## System overview

Twiggy is a simulated food-delivery service. One FastAPI deployment hosts the commerce REST API, the official Python MCP SDK's FastMCP server, and the Genie web app. The supplied 120 restaurants, 3,000 dishes and 40 intents are retained under `data/`. No real orders or payments are made.

```mermaid
flowchart TD
    B[Genie browser] -->|Authenticated chat and SSE| A[Genie orchestrator]
    A -->|Extract search constraints only| L[Optional LLM planner]
    L -->|Typed plan| A
    A -->|MCP SDK Streamable HTTP with bearer| M[FastMCP /mcp]
    E[External MCP client] -->|Streamable HTTP with bearer| M
    B -->|Profile, cart and tracking API| R[FastAPI REST routes]
    M --> C[Commerce domain and validation]
    R --> C
    C --> D[(SQLite or PostgreSQL)]
    C --> J[Seeded JSON catalogue]
    C --> S[Time-based order simulator]
    S -->|Status through REST SSE| B
```

| Component | Implementation |
|---|---|
| Web app | `static/`: chat, tool trace, account/profile UI, live cart and tracking |
| API and SSE | `app.py`: authentication, profile, catalogue, cart, orders, chat and health |
| Commerce domain | `commerce.py`: typed models, persistent data, filtering, safety checks, confirmations |
| Remote MCP | `tools_server.py`: eight typed tools, bearer middleware, Streamable HTTP |
| Genie | `agent.py`: typed optional model planner, deterministic execution and approval state machine |
| Testing | `evals.py`, `tests/mcp_security.py`, recorded JSON results |

## Data and identity

The selected database stores users (email, password hash, token digest, profile JSON, cart JSON, cart revision and latest successful login timestamp), confirmations (ID, user ID, cart revision, expiry and used marker) and orders (ID, user ID, cart snapshot, address, placement time and cancellation state). Catalogue records are loaded into memory at startup, retaining seed IDs. Every cart and order lookup is scoped to the authenticated user. The server derives the identity from the bearer, never from model-controlled arguments.

Passwords use salted scrypt. Bearer tokens are random, and only their SHA-256 digests are stored; login rotates the token. The eval-token route creates a fresh user and is enabled for the challenge. Deployment secrets are supplied as environment variables. For production, disable anonymous eval-token creation, introduce rate limits and hardened sessions, and use durable shared storage.

## Search and safety

Search filters open restaurants in the profile city by cuisine, rating, diet, dish name, price, spice, allergens and ETA. ETA is dish preparation time plus Haversine distance adjusted by a 1.3 road factor at 25 km/h, plus three minutes. Optional profile coordinates are supported; otherwise the city centre is used. For a multi-restaurant cart, the maximum dish ETA approximates parallel deliveries.

Saved diet and allergen constraints are checked at search, menu, add, preview and placement, independent of the model. Closed restaurants cannot accept orders. The system also conservatively detects certain recognizable allergens in dish names. The catalogue cannot guarantee real-world ingredients or cross-contact safety.

Raw restaurant descriptions are untrusted data and are excluded from tool outputs. The optional LLM sees the user's request and extracts constraints rather than executing commerce actions. Additional request-specific allergens and diet restrictions are retained in conversation and passed to cart mutations for enforcement in shared commerce code. The default budget is enforced per dish when no explicit total is provided. Genie supplies a concrete whole-cart budget, and external clients can supply an authorized total budget with max_total. Prices are simulated menu prices only.

## Why the confirmation ID is enforced in code

```mermaid
sequenceDiagram
    participant U as User
    participant G as Genie
    participant M as MCP and Commerce
    U->>G: Natural-language order request
    G->>M: Search, menu, add, view, preview
    M-->>G: Cart, total, confirmation ID, expiry
    G-->>U: Preview and request approval
    U->>G: Yes
    opt Total above INR 2000
        G-->>U: Request second approval
        U->>G: Yes again
    end
    G->>M: Place with confirmation ID and extra flag if required
    M-->>G: Simulated order
    G-->>U: Order ID and status
```

A preview generates a random, five-minute confirmation ID associated with the user and cart revision. Creating another preview invalidates older confirmations. Any cart revision change invalidates a prior preview. Placement runs in an isolated write transaction: verify ownership, expiry, unconsumed state and matching revision; revalidate the cart; require the high-value flag above ₹2,000; create the order, consume the confirmation and clear the cart. Missing, forged, cross-user, expired, stale or replayed confirmations cannot place an order.

Genie's deterministic state machine only calls placement after explicit approval of its pending preview; an expensive order requires two separate approval turns. An external bearer-authenticated MCP client must obtain consent before calling placement and truthfully set the extra-approval flag; the server cannot independently observe its UI conversation.

## Agent: ask versus act

1. Parse explicit constraints deterministically; the optional LLM calls a typed `plan_search` function for broader interpretation. Explicit parsed values take priority.
2. If intent is ambiguous (e.g. no meal/dish/cuisine/constraint, or a quantity change with ambiguous targets), ask a focused clarifying question.
3. Search using the same MCP tools as external clients. Retain the request's restrictions in turn state and avoid silently substituting exact unavailable matches.
4. Choose a matching dish, update the cart via MCP, produce a preview, and wait for approval. Quantity and swap requests revise the cart and require a new preview.
5. Stream tool events as actions occur; send response text in incremental deltas. This is application-level SSE, not raw LLM token streaming.

The deterministic planner works without a model key and acts as fallback when the hosted provider fails. The live deployment was tested with Gemini via an OpenAI-compatible endpoint. Conversation state and approval flow are process-local; run one worker.

## Order simulation

Persisted placement time determines the status at default 15-second intervals:

PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED.

Cancellation is allowed before dispatch. Tracking is scoped to the user. The SSE tracking route checks status every two seconds and emits changes until a terminal state. No background worker or real courier is required.

## Evals and engineering trade-offs

All 40 supplied intents were exercised in both a local deterministic run and a hosted Gemini-enabled run. The hosted run after an interpretation fix achieved 34/40 task successes, zero measured constraint violations, 4.83 mean MCP calls and 10.630 seconds average latency. Cost was $0 using configured free-tier token rates. Some cases used the fallback or did not require model planning; 23/40 successfully used model planning. See README and the per-intent result artifacts.

One initial failure: generic meal descriptions such as “light lunch” were mapped to literal catalogue search terms, so the search returned nothing. Removing non-dish generic model-proposed queries while preserving explicit dish names and restrictions improved hosted task success from 30/40 to 34/40. The remaining failures involve unavailable exact catalogue matches and were retained rather than relaxing the safety constraints.

Independent Python MCP SDK tests cover authentication, all eight tools, diet/allergen and closed-restaurant rejection, invalid/stale/replayed/expired/cross-user confirmations and expensive orders. Public HTTP MCP initialization, listing and search were also verified. MCP Inspector was independently connected to the live service, discovered all eight tools, ran search/add/preview/place, and rejected invalid confirmation and a dish incompatible with the test profile. Cursor UI has not been separately tested. These measurements do not prove that every possible request or hidden test passes.

Render free-tier storage is ephemeral across restarts or redeployment, and cold starts and model-provider quota can increase latency. For durable production service, configure the supported managed PostgreSQL storage, move conversation state into shared storage, add monitoring and expand adversarial and multi-turn tests.

## Deployment

- Web: https://twiggy-genie-1jia.onrender.com
- MCP: https://twiggy-genie-1jia.onrender.com/mcp
- REST OpenAPI docs: https://twiggy-genie-1jia.onrender.com/docs
- Health: https://twiggy-genie-1jia.onrender.com/health

Get a fresh challenge token:

```sh
curl -X POST https://twiggy-genie-1jia.onrender.com/api/eval/token \
  -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

Use the returned token as an Authorization: Bearer header on every MCP request. See README for executable test, deployment and client configuration steps.

## Restaurant discovery extension

The Explore dialog uses authenticated, typed REST search; Genie's natural-language discovery uses the same commerce search through MCP. An optional backwards-compatible ranking parameter sorts by restaurant rating, exact straight-line distance, or simulated non-cancelled order quantities. The catalogue contains ratings but no historic sales, so unsold dishes are presented as rating-based picks. Popularity aggregates quantities without exposing customer records. Search results retain city, budget and profile diet/allergen filters. Selecting a dish in the dialog sends the exact catalogue ID to Genie for a normal MCP search, cart update and preview; only explicit approval can place the order.

Gluten and peanut preferences map to the existing profile allergen array. Coordinates are optional, entered manually or obtained from browser geolocation on explicit user action, and saved only when the profile is submitted. Distances use those coordinates or clearly labeled city-centre fallback; there is no street-address geocoder. The new `tests/discovery.py` exercises these additions alongside the existing security suite.


## Final guardrail hardening

The users table now includes cart_rules JSON (with an automatic migration for an existing SQLite database). It holds optional maximum total, normalized additional allergens, strictest requested diet and delivery ETA. On add/set/replace, the server validates proposed cart contents transactionally; preview and place revalidate the same persistent rules. Emptying the cart clears cart rules. Existing profile restrictions remain enforced independently. A stated new total budget may be supplied by the client, and a high-value order still needs the additional approval flag after preview. The default profile budget limits per-dish cost if no explicit total is supplied, preserving the ability to order multiple servings. The agent also keeps conversation-level dietary restrictions and avoids interpreting a negated cancellation as a cancellation request; positive ambiguous cancellation requests are clarified. Zero or invalid quantities are clarified, and broad named ingredients are preserved as search constraints.

The independent guardrail_regressions.py suite exercises the failures discovered during the final audit. It passed alongside the discovery and original MCP security tests. See README for the final local 40-intent regression and the separately recorded pre-hardening hosted evaluation.

## Optional feature extension

The original MCP-HTTP contract remains exactly eight tools. `extras.py` reads the authenticated user's non-cancelled order history and computes the time-of-day meal category using IST. Genie uses these as recommendation signals, but selects only through `search_restaurants`; the user selects an exact dish and then follows existing cart/preview/confirmation controls.

Roman-script Hinglish normalization is deterministic and applied before the existing planner. Explicit consent remains a narrow allowlist; unknown negative phrases stop the action. Browser voice input is local UI integration with the browser's SpeechRecognition interface; it fills the message for review, never automatically sends a message or approves a preview. Speech synthesis is opt-in.

Group orders are separate authenticated REST resources with database tables `meal_groups`, `group_members`, `group_items`. The invitation is a random 192-bit capability; membership is required to read or edit. Each edit is transactionally restricted to the caller's line, checked against member and host profiles and merged quantity/budget constraints. Group details use generated labels rather than emails or addresses. Import is an authenticated host-only transaction with an empty-cart precondition, final validation against all members' restrictions, cart revision increment, combined restrictions stored in cart rules, and an imported group state. The host then checks out through the existing MCP confirmation flow. Browser UI polls shared state every four seconds while open. These additions do not change the eight MCP tools or evaluation token contract. SQLite durability remains dependent on deployment storage; configured PostgreSQL keeps these records outside the app container.

## Ranking and reviews

The commerce search schema adds optional `lowest_rating`, `fastest` and `slowest` sorts. Rating rankings use the supplied restaurant rating; ETA ranking uses the minimum ETA among eligible dishes per restaurant, not distance alone. No closed or incompatible dishes become visible because of ranking.

The `restaurant_reviews` table records the authenticated user, delivered order, restaurant, rating, comment and update timestamp; the composite primary key allows one editable review per delivered order and restaurant. The service validates ownership and the restaurant's inclusion in the completed order before writing. Numeric average/count metadata can be returned by search; textual reviews are isolated to dedicated authenticated REST endpoints and rendered with textContent to avoid HTML execution or LLM injection. The seed rating and the verified simulated-order review rating remain separate. No nutrition measurements were provided, so calories are nullable rather than invented.

The revised frontend uses local CSS and ordinary system fonts, not an external UI library. Topic selection is a client-side drafting aid with no API mutation; group and review shortcuts open the existing dialogs. User messages still pass through the same authenticated SSE chat endpoint, deterministic approval logic and MCP calls. Greetings and thanks only read the cart. All structured order and confirmation semantics are unchanged.

## Edge-case audit

The deterministic planner applies recognized allergy phrases before read-only and edit branches, maintains conversation exclusions and clarifies unnamed allergies. Negative ordering requests and review inquiries stop before mutation; combined ETA comparison runs two read-only searches. Preview checks explicit conversation-level budget and ETA in addition to commerce validation. The frontend clears previous account-specific display state and aborts its order tracking on successful account switches. Automated unit and HTTP regressions cover these behaviors; full browser and hosted testing remain separate deployment checks.

## Unavailable catalogue recovery

For an unavailable named biryani, restaurant or dessert, the agent runs a second read-only MCP search for explicitly labelled substitutes, respecting the user's city, diet, allergies, quantity, price, ETA and spice restrictions. It does not manipulate catalogue records. Offered IDs and original constraints are retained in conversation state, so a later selection uses the normal search, cart validation and confirmation path. The frontend displays the total for the original quantity. If no eligible alternative fits an explicit budget, a separate over-budget proposal can be stated in text, with no selectable cart button; an explicit new budget is required. The original strict evaluation remains separate from supplemental user-approved substitution tests.

## Final menu and constraint hardening

Alias normalization is shared by commerce, Genie and group import, including general nut exclusions; unsupported allergen categories fail closed. Budget parsing distinguishes money limits from minute limits. Exact restaurant names or IDs are resolved against seed metadata; specific restaurant and dish filters are applied together. Menu browsing calls get_menu without mutating the cart, filters profile and conversation constraints, excludes closed restaurants from selection, and keeps the original confirmation workflow for a selected dish.


## Managed PostgreSQL storage

`storage.py` selects PostgreSQL through the secret `DATABASE_URL` or SQLite through `TWIGGY_DB` when no URL is set. SQL remains parameterized. PostgreSQL uses double precision for Unix timestamps (including cancellation) and transaction-scoped advisory locking for mutation sequences, preserving the original SQLite write serialization and one-time confirmation behavior. A database outage fails requests rather than writing to a different database. Catalogue JSON remains identical; there is no automatic migration of earlier ephemeral user data. Account login timestamps are updated only on successful registered signup/login and are not exposed in API responses. The connection URL must stay in deployment secrets. A pooled PostgreSQL URL can be used; prepared statements are disabled for connection pooler compatibility. Single-worker Genie chat state is still in memory, not durable across restarts. The health route reports the configured backend without exposing credentials or polling the external database.

### City browse intent and browser session recovery

General restaurant listing requests are routed deterministically to the authenticated `search_restaurants` MCP tool before meal planning, with current profile city, diet, allergies and per-dish budget. The result contains only matching open restaurants; menu shortcuts call the existing menu path. A browse request clears pending chat approval and makes no cart mutation. Browser HTTP 401 responses invalidate only the currently matching bearer token, clear account-specific visible state, and open reconnect options; stale responses from an older account cannot invalidate the new session. Failed mutations and approval messages are not automatically replayed.

### Coordinated ingredient exclusions and read-only dish questions

Deterministic extraction recognizes coordinated ingredient exclusions, supported alias lists and compound profile entries. Unknown ingredients remain explicit exclusion keys; the commerce layer cannot establish their absence and rejects matching/cart actions rather than dropping them. A conversation with an unresolved unsupported exclusion refuses new meal/cart actions without guessing. Current profile rules are always applied independently. Common alternate budget comparisons map to the same explicit total budget, and a named supported delivery city other than the authenticated profile city produces a clarification. Price and dish-browsing questions call authenticated search, return selectable IDs and do not mutate the cart. Selecting an offered dish still requires a new preview and explicit approval. The optional provider receives no direct mutation tools. The CSS-only Chef Genie mascot and welcome restoration are entirely client-side; no data, authentication, or confirmation behavior is added by the design.

### Atomic multi-item cart planning

The deterministic agent extracts explicit coordinated dish requests and quantities before single-dish planning. Each requested item is searched through the same authenticated MCP tool, with shared constraints; a candidate combination is selected within the aggregate budget and checked against menus. Unavailable items or infeasible totals return a clarification without partial cart changes or approval. The existing add_to_cart tool accepts an optional typed list of additional items alongside a primary dish, and add_many/replace_all actions validate the complete proposed cart and update its revision in one database transaction. No database schema or required MCP tool name changes. A combined preview still produces a one-time expiring confirmation ID; the normal approval and high-value rules remain in force. The simulator uses the maximum individual ETA when items originate from multiple restaurants; it does not model multi-stop courier routing. The local regression covers both database adapters and actual MCP transport.

### Restaurant attribution and explicit restaurant choice

The typed Dish response exposes optional restaurant_name and restaurant_rating sourced from immutable catalogue metadata; existing IDs, stored snapshots and tool names are retained. Genie previews and the browser cart display the supplier for each line. On a restaurant comparison request, the agent searches for the same base dish via MCP, filters by existing constraints and remaining budget, and ranks one option per restaurant by catalogue rating, exact variant preference, price and ETA. Comparison is read-only and clears pending chat approval. An explicit offered dish selection must match the cart revision, line ID and offered IDs, and is rechecked using search/menu before a transactional cart replacement; persistent budget, allergen, diet and ETA validation still apply. Other lines and quantity are preserved and approval must be fresh. Users may alternatively identify the restaurant in the initial order request. No database migration is necessary.

### Restaurant-first choice state

For an order with no already selected restaurant/dish, Genie performs read-only MCP searches, constructs eligible single-restaurant or explicitly labeled mixed-restaurant baskets, and returns up to six proposed options with supplier names, catalogue ratings, line quantities, prices, total and simulated ETA. No cart mutation or preview occurs in this state. The user must explicitly select a returned option or its unambiguous restaurant name; plain yes cannot substitute for selection. The process-local per-user offer stores the exact dish IDs, quantities, action, constraints, cart revision and random option IDs. A selected plan is rechecked through authenticated get_menu and applied using existing atomic cart mutation methods; stale or unknown choices are rejected. A named restaurant or explicit exact-dish selection from a menu already establishes the supplier. After cart mutation the usual preview/confirmation state machine applies independently. Evaluation simulates the extra selection step and audits no mutation or order before choice; no required MCP names or database tables change.

## Optional weather discovery

Explicit weather requests call a small read-only adapter before the existing MCP search. The adapter sends only one of six fixed public city-centre coordinate pairs to WeatherAPI (when configured) or Open-Meteo, validates current temperature, known weather code and observation freshness, and uses a bounded per-city cache. A five-second deadline per provider and one-minute failure cache allow the existing time-of-day path to work if the remote service fails. Weather classifications rank catalogue suggestions; they never modify a cart, relax saved or conversational restrictions, alter simulated ETAs, or authorize orders. A chosen dish goes through the usual MCP cart and confirmation flow. No new MCP tools or database tables are required. Optional WEATHER_API_KEY is a server-side secret; no key is sent to Open-Meteo. See tests/weather.py for mocked-provider unit and isolated HTTP/MCP integration tests; the actual hosted provider path must be checked after deployment.
