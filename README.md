# Twiggy Genie

A runnable food-ordering simulator with a commerce API, authenticated remote MCP server and a responsive streaming web assistant, seeded from the supplied 120 restaurants / 3,000 dishes / 40 intents. All IDs are preserved.

## Quick start

Requires Python 3.12+.

```sh
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app:app --host 0.0.0.0 --port 8000
```

Open http://localhost:8000 for Genie, http://localhost:8000/docs for the Commerce API, or http://localhost:8000/health for readiness. SQLite creates its database on startup. All orders are simulated; no real payment, restaurant, rider or address verification. Use one application worker (Genie's conversation and approval state is process-local).

For Docker:

```sh
docker build -t twiggy-genie .
docker run --rm -p 8000:8000 -v twiggy-data:/data twiggy-genie
```

### Optional LLM planner

The tested default is a deterministic natural-language planner plus an actual MCP client. It runs immediately without API keys, at zero model cost. To support broader language, enable the optional OpenAI-compatible tool-calling planner:

```sh
export LLM_API_KEY="your-provider-key"
export LLM_BASE_URL="https://api.openai.com/v1"
export LLM_MODEL="gpt-4o-mini"
# Configure current provider pricing for cost measurement:
export LLM_INPUT_USD_PER_M=0.15
export LLM_OUTPUT_USD_PER_M=0.60
uvicorn app:app --host 0.0.0.0 --port 8000
```

The model calls the typed `plan_search` function to produce search constraints, never order mutations. Genie controls state, tool execution and confirmation. Model output is merged with explicit parsed constraints; on model failure the deterministic planner remains available. The optional LLM path has not been verified with a live provider credential.

### Architecture

```
Browser Genie (SSE chat + tracking, live cart, profile)
         │ POST /api/chat
         ▼
Genie orchestrator (optional LLM planner, confirmation FSM)
         │ authenticated MCP SDK client
         ▼
/mcp  •  official FastMCP / Streamable HTTP  •  typed input/output
         │ per-request bearer → user ID
         ▼
Commerce domain  ←  REST API
         │ SQLite transactions + immutable catalogue
         ▼
Users • carts/revisions • expiring confirmations • simulated orders
```

The catalogue is loaded from the supplied JSON. The raw CSV/JSON data is retained for reproducibility. Restaurant descriptions are deliberately omitted from every tool-facing response. Cart and order data are durable SQLite records; no user identity or order is accepted from untrusted tool arguments.

## Remote MCP contract

Get a fresh test user (default enabled):

```sh
curl -X POST http://localhost:8000/api/eval/token \
  -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

The response is `{"token":"..."}`. This opaque bearer token is scoped to the newly created user. The database stores its SHA-256 digest. Signup/login via `/api/signup` and `/api/login` creates a persistent account (scrypt password hashing); login rotates its bearer token. A test user can use the demo UI.

**Endpoint:** `http://localhost:8000/mcp`. Transport: Streamable HTTP, stateless JSON responses, standard MCP initialize/list/call. Pass `Authorization: Bearer <token>` on every request.

Example Cursor configuration (`.cursor/mcp.json`):

```json
{
  "mcpServers": {
    "twiggy": {
      "url": "http://localhost:8000/mcp",
      "headers": {"Authorization": "Bearer YOUR_TEST_TOKEN"}
    }
  }
}
```

Or start MCP Inspector with `npx @modelcontextprotocol/inspector`, select Streamable HTTP, enter the URL and bearer header, then connect and list tools. The repository's independent Python SDK integration test performs real initialize, list and calls via HTTP. Cursor/Inspector UI was not separately tested.

| Tool | Inputs | Output |
|---|---|---|
| search_restaurants | cuisine, query, city, diet, veg, max_price, min_rating, max_eta, min_spice, max_spice, allergens, limit (optional) | matching open restaurants with safe dishes |
| get_menu | restaurant_id | restaurant and safe dishes |
| add_to_cart | dish_id, quantity=1, action=add/set/remove/replace, replace_dish_id | cart and revision |
| view_cart | none | cart |
| preview_order | none | cart, address, confirmation_id, expires_at, requires_extra_confirmation |
| place_order | confirmation_id, high_value_confirmed=false | order |
| track_order | optional order_id | owned order and history |
| cancel_order | order_id | cancelled order (before dispatch) |

Example flow: search with `{"cuisine":"South Indian","max_price":300,"max_eta":30,"min_spice":4}`, get a menu using its restaurant ID, add a matching dish, preview, **show the user the total and wait for an explicit yes**, then pass the exact confirmation ID. For totals above ₹2,000, ask explicitly twice and set `high_value_confirmed:true` only after the second approval. Remote clients must faithfully obtain that approval; a bearer holder is trusted to pass the flag. Server-side validation prevents missing, unknown, expired, cross-user, replayed or cart-stale IDs, checks the current cart and requires the high-value flag. Genie independently enforces both approval turns and never sends mutations on a mere request to order.

## Rules and assumptions

- Saved diet and allergies are enforced in search/menu, add, preview and place. Jain requires vegetarian and Jain-friendly; eggetarian permits vegetarian and egg; profile allergies can't be overridden by chat.
- Additional named allergen inference is conservative for clearly recognizable ingredients such as prawn, egg and paneer. Catalogue labels cannot guarantee cross-contact safety; this is a demo, not a medical or food-safety certification.
- Closed restaurants cannot take orders; all catalogue locations are limited to the user's city. ETA = prep + road-adjusted Haversine distance at 25 km/h + 3 minutes overhead. Supply optional profile lat/lng for an actual address location; otherwise city-centre coordinates are used. Multiple restaurant ETA is the maximum of line ETAs, modeling parallel deliveries.
- The budget defaults to the user's budget per meal; an explicit stated budget is a hard filter in the agent. Explicit quantities without a total budget use budget × quantity. Totals include menu price only; simulated fees are ₹0.
- Order statuses advance at 15-second intervals (set `ORDER_STAGE_SECONDS`), calculated from persisted timestamps. Orders may be cancelled before dispatch; SSE streams status changes.
- Descriptions containing injection strings are kept in raw dataset only, never exposed to the model. No arbitrary tool from restaurant text is executed.
- Exact matches are not silently substituted. If the catalogue cannot fulfil a request, Genie explains that and asks whether to change dish or budget.
- Signup, login, profile editing, streaming trace and cart controls are supported. Use the demo profile or create an account. The browser stores the demo bearer in local storage; a production implementation should use a hardened session design, rate limits and revocation, CSRF controls where applicable, deployment secrets, monitoring and independent testing.

## Tests and evaluation

Start the application with a fresh database and run:

```sh
export TWIGGY_DB=/tmp/twiggy-eval.sqlite3
uvicorn app:app --host 127.0.0.1 --port 8000
# In a second terminal, using the same TWIGGY_DB for the expiration fixture:
TWIGGY_DB=/tmp/twiggy-eval.sqlite3 python tests/mcp_security.py
python evals.py --base http://127.0.0.1:8000 --output eval-results.json
```

The evaluation runs all 40 supplied intents with fresh users via HTTP chat -> MCP -> SQLite. It inspects cart constraints and whether an order exists before approval, confirms valid previews and verifies tracking. For expensive orders, it checks both approval steps where the catalogue can fulfill the request. A failure is retained when an exact request cannot be fulfilled. Latency includes chat streaming and confirmation turns; tests run five cases concurrently. Cost is model cost only, not hosting.

### Actual measured results (local deterministic mode)

| Metric | Result |
|---|---:|
| Supplied intents exercised | 40 |
| Task successes | 34/40 (85%) |
| Constraint violations | 0 |
| Mean MCP tool calls per intent, including confirmation turns | 4.83 |
| Mean end-to-end latency | 1.357 s |
| Total model cost | $0.00 |

Six misses: #5 Paneer Biryani in Pune (unavailable), #6 Spice House 7 (does not exist in seed), #15 and #29 chicken biryani in Delhi and Pune (unavailable), #20 and #34 safe dessert under ₹150 in Mumbai and Hyderabad (unavailable). No constraints were relaxed to complete them. The high-value independent security test passed, despite the high-value sample's requested item being unavailable.

See [eval-results.json](eval-results.json) for per-intent results, actual initial carts, counts, timings and reasons. This is one local measured run, not a guarantee of production performance or safety.


The independent MCP security test verifies actual Streamable HTTP access, all eight typed input/output schemas, invalid auth, blocked allergens/diet, closure, missing/expired/stale/replayed confirmation IDs, cross-user ownership, large orders and cancellation. The unavailable exact catalogue matches are intentionally reported as failures, not counted as successful substitutions.

## Deployment

This is a standard FastAPI service; deploy the Dockerfile to a persistent-container host with HTTPS and a writable volume for SQLite. Expose port 8000 (or map to the platform port), set `MCP_ALLOWED_HOSTS` to include the public hostname and localhost, and configure `MCP_ALLOWED_ORIGINS` as needed. Keep `INTERNAL_MCP_URL` pointing to the local app. Enable `ENABLE_EVAL_TOKEN=true` for challenge evaluation, disable it for a production deployment. No hosted public URL is provided by the source archive.

Create a **new public GitHub repository** after the brief unlock, then from the project directory:

```sh
git init -b main
git add .
git commit -m "Build Twiggy Genie commerce and MCP agent"
gh auth login
gh repo create twiggy-genie --public --source=. --remote=origin --push
```

The repository must not contain real credentials, database files, or user data. Dataset is the supplied challenge seed. This project has not been pushed to GitHub because the execution environment has no authenticated GitHub session.
