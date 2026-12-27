# Twiggy Genie

**India AI Open · AI Engineer Build**

Genie helps users discover restaurants and order food in natural language, while keeping dietary restrictions, allergies, budgets, restaurant choice and order confirmation under the user's control. Built on the supplied dataset of **120 restaurants, 3,000 dishes and 40 evaluation intents across six Indian cities**.

[Live demo](https://twiggy-genie-1jia.onrender.com/) · [MCP endpoint](https://twiggy-genie-1jia.onrender.com/mcp) · [API documentation](https://twiggy-genie-1jia.onrender.com/docs) · [Health check](https://twiggy-genie-1jia.onrender.com/health) · [Architecture](ARCHITECTURE.md) · [Development history](CHANGELOG.md)

![Chef Genie web interface with a live cart](genie-screenshot.jpg)

## Try it

1. Open the live demo. Choose **Demo** for a fresh test profile (no fixed password), or sign up and log in using test credentials.
2. Select Bengaluru, vegetarian, avoid peanuts and a ₹300 budget.
3. Ask: **"Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian."**
4. Choose an offered restaurant. Review the item, quantity, total and ETA. Nothing is added before restaurant selection unless you already specified a restaurant or picked an exact dish.
5. Reply **yes** or use the confirmation button to place the simulated order. Orders above ₹2,000 require another explicit approval.
6. Track your order or explore more restaurants.

All orders are simulated. No real payments, food delivery or third-party restaurant integration. Use a fictional delivery address and test credentials.

## Features

| Requirement | Implementation |
|---|---|
| M1 — Auth and profile | Sign up, login, hashed tokens/passwords, user-specific address, diet, allergies and budget |
| M2 — Commerce | Search, filtered menus, distance-based ETA, cart, closed-restaurant rules and order-status simulator |
| M3 — MCP | Official Python MCP SDK, authenticated Streamable HTTP, eight typed tools, expiring cart-bound confirmation IDs |
| M4 — Genie | Natural-language ordering, multi-turn edits, clarification, restaurant choice, cart preview and explicit confirmation |
| M5 — Guardrails | Code-level diet, allergen, budget and confirmation enforcement; untrusted restaurant descriptions excluded |
| M6 — Evals | All 40 supplied intents exercised; success, violations, tool calls, latency and model cost reported |
| G1–G3 | Streaming tool trace, private preference memory and SSE order tracking |
| Bonus | Hinglish, browser speech input and read-aloud, group ordering via share links, time- and weather-based suggestions |
| Additional discovery | Restaurant ratings, highest/lowest ratings, fastest/slowest ETA, closest restaurants, simulated bestsellers, peanut/gluten exclusions, verified-order ratings and reviews |

Voice support depends on a compatible browser and microphone permissions. The participant confirmed voice works; automated speech simulation is not an independent test of actual audio. Weather picks use the public city-centre forecast; payment and bill splitting are not included. Calories are shown as unavailable when missing from the supplied catalogue.

### Weather-based recommendations

Choose **Weather picks** on the welcome screen, select **Weather-based suggestions** in the chat topic menu, or ask “Recommend food based on the weather under ₹300”. Genie uses [WeatherAPI](https://www.weatherapi.com/) when the optional server-side WEATHER_API_KEY is configured, otherwise [Open-Meteo](https://open-meteo.com/). If WeatherAPI fails, Open-Meteo is tried. Both use the selected city centre. Only fixed public city-centre coordinates are sent, not precise location, account data, allergies or the bearer token.

Rain and cool weather favour comfort-food options; hot weather favours lighter options. This is meal inspiration, not nutritional advice. All recommendations are drawn from the same MCP-filtered catalogue, honour restrictions and stay read-only until a dish is chosen. A fresh preview and confirmation are still required. Weather does not change simulated delivery ETAs. A five-second deadline per provider, ten-minute success cache and one-minute failure cache keep the lookup bounded. When weather is unavailable or malformed, Genie explicitly says so and falls back to existing time-of-day suggestions; it never fabricates current conditions. Weather availability on the deployed host is not guaranteed.

Weather provider unit tests and isolated HTTP/MCP integration tests use simulated rainy, hot and unavailable conditions. The live Open-Meteo request previously used the time-based fallback. WeatherAPI parsing and fallback are tested with mocked responses; actual WeatherAPI access must be verified after deployment. The screenshot above depicts the earlier interface, before this additional shortcut.

## Architecture

```mermaid
flowchart TD
    U[Genie web app] -->|SSE chat and REST| A[Genie agent]
    A -->|Optional constraint extraction| L[LLM planner]
    A -->|Bearer authenticated SDK calls| M[Streamable HTTP MCP]
    C[External MCP client] --> M
    M --> D[Commerce domain]
    U -->|REST| D
    D --> S[(SQLite or PostgreSQL)]
    D --> K[Seed catalogue]
    D --> O[Order status simulator]
```

**Stack:** Python 3.12, FastAPI, official MCP Python SDK, vanilla HTML/CSS/JavaScript, SQLite for local development, managed PostgreSQL (Neon) for durable hosted data, Docker and Render. Gemini-compatible optional LLM planning with a deterministic fallback.

The same commerce rules govern Genie and external MCP clients. The LLM may interpret search constraints, but the orchestrator and commerce domain control mutations and confirmations. See [ARCHITECTURE.md](ARCHITECTURE.md) for the data model, workflows and trade-offs.

## Local setup

```sh
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app:app --host 0.0.0.0 --port 8000
```

On Windows Command Prompt, activate with `.venv\Scripts\activate` instead of `source`.

Open [Genie](http://localhost:8000), [API docs](http://localhost:8000/docs) or [health](http://localhost:8000/health). SQLite initializes automatically, so no API key or database account is required to run the deterministic mode.

Alternatively:

```sh
docker build -t twiggy-genie .
docker run --rm -p 8000:8000 -v twiggy-data:/data twiggy-genie
```

### Configuration

See [`.env.example`](.env.example). Supply values through your shell, deployment environment, or Docker environment variables; never commit real credentials.

| Variable | Purpose |
|---|---|
| WEATHER_API_KEY | Optional WeatherAPI.com key; keep in server environment only |
| DATABASE_URL | Optional managed PostgreSQL URL; blank uses SQLite |
| TWIGGY_DB | Optional local SQLite file path |
| LLM_API_KEY | Optional model API key |
| LLM_BASE_URL, LLM_MODEL | OpenAI-compatible planner endpoint and model |
| LLM_INPUT_USD_PER_M, LLM_OUTPUT_USD_PER_M | Configured token rates for model cost estimates |
| MCP_ALLOWED_HOSTS, MCP_ALLOWED_ORIGINS | Allowed MCP hosts and origins |
| INTERNAL_MCP_URL | Local MCP endpoint (default http://127.0.0.1:8000/mcp) |
| ENABLE_EVAL_TOKEN | Enable fresh test accounts (default true; disable outside evaluation) |
| ORDER_STAGE_SECONDS | Order simulator stage duration (default 15 seconds) |

The hosted planner was tested with Gemini through its OpenAI-compatible endpoint. For optional local LLM planning, export the provider endpoint, model, real API key and configured token rates before starting. The deterministic fallback remains available when no key is supplied or the model is unavailable. Do not confuse its zero model cost with free production hosting.

## Remote MCP contract and test access

Create a fresh authenticated user against the **live service**:

```sh
curl -X POST https://twiggy-genie-1jia.onrender.com/api/eval/token \
  -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

Returns `{"token":"..."}`. The token identifies the newly created user; do not publish it. For local testing, use the same endpoint at `http://localhost:8000/api/eval/token`.

**MCP URL:** `https://twiggy-genie-1jia.onrender.com/mcp`  
**Transport:** Streamable HTTP  
**Authentication:** `Authorization: Bearer YOUR_TEST_TOKEN` on every request.

Run `npx @modelcontextprotocol/inspector`, add the remote server using Streamable HTTP, and set the above Authorization custom header using the actual generated token. Connect and open Tools. MCP Inspector was verified against the live server, including the eight tools, search, cart preview, order placement and safety rejection paths. Cursor UI was not independently tested.

Example MCP client config:

```json
{
  "mcpServers": {
    "twiggy": {
      "url": "https://twiggy-genie-1jia.onrender.com/mcp",
      "headers": { "Authorization": "Bearer YOUR_TEST_TOKEN" }
    }
  }
}
```

| Tool | Main inputs | Output |
|---|---|---|
| search_restaurants | query, cuisine, city, diet, veg, max_price, min_rating, max_eta, min_spice, max_spice, allergens, sort_by, limit | Restaurants with matching dishes |
| get_menu | restaurant_id | Filtered restaurant menu |
| add_to_cart | dish_id, quantity, action, optional additional_items, replace_dish_id, max_total, allergens, diet, max_eta | Updated cart and revision |
| view_cart | None | Cart |
| preview_order | None | Cart, address, confirmation_id, expiry and extra-approval flag |
| place_order | confirmation_id, high_value_confirmed (optional) | Placed order |
| track_order | order_id (optional) | Owned order and history |
| cancel_order | order_id | Cancelled order (before dispatch) |

A typical tool sequence is search → menu → add → preview → explicit approval → place → track. Cart actions include add, set, remove, replace, replace_all and add_many. Search price is per dish; max_total explicitly caps the whole cart.

## Safety and assumptions

- All cart/order operations are scoped to the authenticated user. Saved diet and allergies are validated in commerce code, including before placement; unknown allergy requests trigger clarification.
- Jain-friendly and eggetarian rules are enforced; chat cannot override saved dietary restrictions. Catalogue allergen labels do not guarantee real-world cross-contact safety.
- Confirmations expire after five minutes and are bound to the user and current cart revision; invalid, stale, expired, replayed or cross-user IDs are rejected. Genie independently requires a fresh user's approval and two approvals above ₹2,000. External MCP clients must obtain the second approval before passing the high-value flag; the server cannot independently verify what their user said.
- Restaurant descriptions are treated as untrusted catalogue data and omitted from tool-facing responses. No hidden instruction can authorize a mutation.
- Closed restaurants cannot take orders. ETA combines prep time and road-adjusted Haversine distance at 25 km/h plus three minutes. Optional profile coordinates improve the estimate; otherwise distance uses the city centre. Simulated fees are zero.
- Explicit total budget and ETA constraints persist with the cart. The default budget is a per-meal preference and a per-dish server limit unless a cart total is specified. Quantity-only requests without a total budget use budget × quantity.
- Order lifecycle: PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED, calculated from persisted timestamps; cancellation is allowed before dispatch.
- Group orders use authenticated same-city members, an expiring invitation, per-member edit ownership, aggregate budget and combined dietary validation. Only the host can import into an empty personal cart; import does not place an order.
- Actual cuisine, ratings and availability come from the catalogue. Popularity counts simulated non-cancelled orders, with rating-based discovery as a labelled fallback when sales are absent. The agent does not invent dishes, calories or unavailable restaurants.

## Evaluation and testing

**Latest evaluation (December 27, 2026)** — after adding weather discovery, local deterministic planner, 40 original intents. The original intents do not exercise weather; weather has separate integration tests.

| Metric | Measured result |
|---|---:|
| Task success | **34/40 (85%)** |
| Measured constraint violations | **0** |
| Average MCP calls per intent | 6.28 |
| Average end-to-end latency | 2,997.6 ms |
| Total model cost | $0.00 |

[Full per-intent results](weather-eval-results.json). The evaluation creates fresh test profiles, simulates restaurant selection where needed, checks cart constraints and absence of premature placement, confirms valid previews, then verifies order tracking. Latency includes all turns and five concurrent cases; cost is model cost only. The previous [restaurant-first report](restaurant-first-eval-results.json) measured the same success, safety and call count. The zero applies to these measured cases, not all possible user inputs.

**Six exact misses:** #5 paneer biryani in Pune; #6 named Spice House 7 absent; #15/#29 chicken biryani for two in Delhi/Pune; #20/#34 dessert under ₹150 in Mumbai/Hyderabad. Eligible exact matches were unavailable. Separate safe recovery tests passed but are not counted as successes. The high-value independent confirmation test passed despite the unavailable high-value sample.

**One evaluation-driven fix:** Earlier hosted tests scored 30/40 because the model sometimes interpreted broad phrases like “light lunch” as literal dish names. Removing model-proposed generic dish-name filters while preserving explicit constraints improved that run to 34/40. See [historical hosted results](live-eval-results.json) and [CHANGELOG.md](CHANGELOG.md). The latest local result is not a claim of current hosted LLM latency.

### Reproduce locally

Start a disposable server (never run destructive test fixtures against the hosted database).

```sh
export TWIGGY_DB=/tmp/twiggy-test.sqlite3
uvicorn app:app --host 127.0.0.1 --port 8000
```

In a second terminal, use the same local database for test fixtures:

```sh
export TWIGGY_DB=/tmp/twiggy-test.sqlite3
python evals.py --base http://127.0.0.1:8000 --output local-eval-results.json
python tests/mcp_security.py
python tests/guardrail_regressions.py
python tests/adversarial.py
python tests/restaurant_first.py
python tests/restaurant_choice.py
python tests/multi_items.py
python tests/city_restaurants.py
python tests/conversation.py
python tests/discovery.py
python tests/final_chef_safety.py
python tests/final_menu_safety.py
python tests/unavailable_intents.py
python tests/bonus.py
python tests/weather.py
python tests/reviews.py
node tests/restaurant_first_ui.js
node tests/chat_topics.js
node tests/session_recovery.js
```

Persistence and single-use concurrent confirmation test (separate disposable database):

```sh
TWIGGY_DB=/tmp/twiggy-persistence-test.sqlite3 ALLOW_DISPOSABLE_DB_TEST=1 python tests/persistence.py
```

The corresponding PostgreSQL regression also passed in a disposable local PostgreSQL environment; [report](postgres-eval-results.json). The latest local regression suites passed, including reviews, group membership, account persistence, closed restaurants, allergy and diet conflicts, and cart-bound confirmation. Live verification covered remote MCP, authenticated search, restaurant choice, budget/ETA, preview, explicit order and tracking. The latest browser walkthrough also verified recommendations and menus with an unchanged cart. Voice and different browser/device combinations require manual testing.

## Deployment and known limitations

Deploy the Dockerfile to Render (or another HTTPS container host), configure port 8000, health path `/health`, the MCP host allowlist, internal MCP URL and the required secret environment variables. For durable user data, set `DATABASE_URL` to a managed PostgreSQL URL in the deployment environment. The schema initializes on startup; `/health` reports the storage type. The free Render instance may cold-start; free tiers have quotas and uninterrupted uptime is not guaranteed. Keep one app worker because in-progress chat and restaurant choices are process-local. A restart preserves database-backed carts/orders but may require a fresh preview.

This competition simulator is not production food delivery software. It does not verify real-world allergens/cross-contact, addresses, payments, rider routes or food preparation. Natural-language interpretation and catalogue matching have limitations. Production would require stronger session handling, rate limiting, monitoring and further adversarial testing. Avoid sensitive personal data and do not commit secrets or databases.

## AI usage log

AI was used throughout development and is acknowledged here.

- **Participant contributions:** reviewed the brief and prioritised requirements; proposed features including restaurant choice, rankings, closest restaurants, dietary filters, group orders and the cat-chef theme; created and managed the GitHub repository, configured Render and Neon, tested the live UI and MCP Inspector, reported issues and requested fixes.
- **ChatGPT assistance:** architecture and implementation guidance; substantial code generation and revisions; investigation of authentication errors, stale approvals, multi-item parsing and dietary edge cases; regression-test and evaluation scripts; deployment guidance and documentation.
- **Application AI:** Gemini-compatible model planning for natural-language search constraints, with a deterministic fallback. Ordering and profile safety remain code-enforced rather than delegated to the model.
- **Validation:** automated results are reported as measured, including misses, and manual voice testing is distinguished from automated testing. The development history records the iterations and decisions in [CHANGELOG.md](CHANGELOG.md).

## Repository layout

```
app.py             FastAPI, authentication and SSE endpoints
commerce.py        Catalogue, carts, safety, confirmations and orders
tools_server.py    Eight typed authenticated MCP tools
agent.py           Genie planning, conversation and approval logic
storage.py         SQLite/PostgreSQL persistence
extras.py          Group orders, history and reviews
weather_service.py Optional cached city-centre weather lookup
static/            Genie web application
data/              Original challenge dataset
tests/             Regression and integration tests
evals.py           40-intent evaluation runner
ARCHITECTURE.md    Architectural design and trade-offs
CHANGELOG.md       Historical implementation and evaluation notes
```
