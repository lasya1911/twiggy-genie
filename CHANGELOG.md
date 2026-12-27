# Twiggy Genie — development history

This archive preserves the previous README and the project’s chronological implementation notes, including historical evaluation snapshots, fixes and verification limitations. Some setup instructions and feature-status statements describe earlier versions. See [README.md](README.md) for the current submission guide and latest workflow.

**India AI Open — AI Engineer Build**

- [Live Genie](https://twiggy-genie-1jia.onrender.com)
- [Live MCP endpoint](https://twiggy-genie-1jia.onrender.com/mcp) (Bearer token required)
- [Public API documentation](https://twiggy-genie-1jia.onrender.com/docs)
- [Health endpoint](https://twiggy-genie-1jia.onrender.com/health)

A runnable food-ordering simulator with a commerce API, authenticated remote MCP server and a responsive streaming web assistant, seeded from the supplied 120 restaurants / 3,000 dishes / 40 intents. All IDs are preserved.

## Weather-based discovery (December 27, 2026)

Added an optional Weather picks shortcut and chat topic with Open-Meteo city-centre model data, bounded request timing, caching and honest time-of-day fallback. The weather path is read-only and uses the existing MCP search filters. Mocked rainy/hot/failure tests and isolated real HTTP/MCP integration tests passed, including budget, allergy, cart preservation and stale approval. Live external weather API access remains unverified in the development environment. No mandatory tool contracts or storage schema changed. The complete 40-intent local regression again measured 34/40 (85%), zero measured violations, 6.28 calls on average, 2,997.6 ms average latency and $0 model cost: [weather-eval-results.json](weather-eval-results.json). MCP security, guardrails, restaurant-first and bonus regressions passed.

## Latest verification — December 27, 2026

- Restaurant-first ordering: Genie presents eligible restaurant options before any cart mutation unless the user already specifies a restaurant or selects an exact catalogue dish from a menu.
- Original 40-intent deterministic evaluation (simulated user selects an offered restaurant, then separately confirms the order): **34/40 (85%)**, zero measured constraint violations, 6.28 mean MCP calls, 2427.1 ms mean latency, $0 model cost. See [restaurant-first-eval-results.json](restaurant-first-eval-results.json).
- The same six exact catalogue-related misses remain. Separate user-approved recovery tests passed; those are not counted as exact successes.
- Restaurant-first, multi-item, restaurant-switch, MCP security, guardrail, group, menu, allergy and browser-code regression tests passed locally. The latest full browser smoke test was blocked by a missing Chromium executable; live deployment and visual verification of this patch are separate.

## Quick start

Requires Python 3.12+.

```sh
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app:app --host 0.0.0.0 --port 8000
```

Open http://localhost:8000 for Genie, http://localhost:8000/docs for the Commerce API, or http://localhost:8000/health for readiness. SQLite creates its database on startup by default. Set DATABASE_URL to use a managed PostgreSQL database instead. All orders are simulated; no real payment, restaurant, rider or address verification. Use one application worker (Genie's conversation and approval state is process-local).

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

The model calls the typed `plan_search` function to produce search constraints, never order mutations. Genie controls state, tool execution and confirmation. Model output is merged with explicit parsed constraints; on model failure the deterministic planner remains available. The hosted LLM path has been verified using Gemini 3.1 Flash-Lite through its OpenAI-compatible endpoint. The deterministic fallback handles model unavailability. API keys are supplied as deployment secrets and not committed.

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
         │ SQLite or PostgreSQL transactions + immutable catalogue
         ▼
Users • carts/revisions • expiring confirmations • simulated orders
```

The catalogue is loaded from the supplied JSON. The raw CSV/JSON data is retained for reproducibility. Restaurant descriptions are deliberately omitted from every tool-facing response. Cart and order data are database records; no user identity or order is accepted from untrusted tool arguments.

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

Or start MCP Inspector with `npx @modelcontextprotocol/inspector`, select Streamable HTTP, enter the URL and bearer header, then connect and list tools. The repository's independent Python SDK integration test performs real initialize, list and calls via HTTP. MCP Inspector was independently verified on December 25 against the live URL: connected using a fresh bearer token, discovered all eight tools, searched for a matching dish, added it, previewed and placed a simulated order, rejected a fake confirmation ID, and rejected a gluten-containing dish for the test profile. Cursor UI was not separately tested.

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

Example flow: search with `{"cuisine":"South Indian","max_price":300,"max_eta":30,"min_spice":4}`, get a menu using its restaurant ID, add a matching dish, preview, **show the user the total and wait for an explicit yes**, then pass the exact confirmation ID. For totals above ₹2,000, ask explicitly twice and set `high_value_confirmed:true` only after the second approval. Remote clients must faithfully obtain that approval; a bearer holder is trusted to pass the flag. Server-side validation prevents missing, unknown, expired, cross-user, replayed or cart-stale IDs, checks the current cart and requires the high-value flag. Genie independently enforces both approval turns and never places an order on a mere request to order.

## Rules and assumptions

- Saved diet and allergies are enforced in search/menu, add, preview and place. Jain requires vegetarian and Jain-friendly; eggetarian permits vegetarian and egg; profile allergies can't be overridden by chat.
- Additional named allergen inference is conservative for clearly recognizable ingredients such as prawn, egg and paneer. Catalogue labels cannot guarantee cross-contact safety; this is a demo, not a medical or food-safety certification.
- Closed restaurants cannot take orders; all catalogue locations are limited to the user's city. ETA = prep + road-adjusted Haversine distance at 25 km/h + 3 minutes overhead. Supply optional profile lat/lng for an actual address location; otherwise city-centre coordinates are used. Multiple restaurant ETA is the maximum of line ETAs, modeling parallel deliveries.
- The default budget is a per-meal preference and a server-side per-dish limit when no explicit total budget is set. Genie passes a concrete cart total budget to the commerce service; the limit is validated on addition, editing, preview and placement. Explicit quantities without a total budget use budget × quantity. An authorized MCP client can explicitly set a new total using the optional max_total argument. Totals include menu price only; simulated fees are ₹0.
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

The evaluation runs all 40 supplied intents with fresh users via HTTP chat -> MCP -> database. It inspects cart constraints and whether an order exists before approval, confirms valid previews and verifies tracking. For expensive orders, it checks both approval steps where the catalogue can fulfill the request. A failure is retained when an exact request cannot be fulfilled. Latency includes chat streaming and confirmation turns; tests run five cases concurrently. Cost is model cost only, not hosting.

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


### Actual measured results (hosted Gemini-enabled mode, December 24, 2026)

| Metric | Before interpretation fix | After interpretation fix |
|---|---:|---:|
| Supplied intents exercised | 40 | 40 |
| Task successes | 30/40 (75%) | **34/40 (85%)** |
| Measured constraint violations | 0 | 0 |
| Mean MCP tool calls per intent | 4.33 | 4.83 |
| Mean end-to-end latency including public network | 9.553 s | 10.630 s |
| Intents with successful LLM planning | 27/40 | 23/40 |
| Model cost (configured free-tier token rates) | $0.00 | $0.00 |

The live Gemini model sometimes interpreted broad descriptions such as “light lunch” or “dinner without dairy” as exact catalogue names; these generated zero-result searches. The fix removes generic meal-name filters proposed by the model when they do not identify a catalogue dish, while retaining explicit parsed dish names and dietary/budget restrictions. The six post-fix misses correspond to the same unavailable catalogue matches documented above. Some test cases did not use the LLM, including clarification-only turns or model fallback. The measured zero violations applies to these tested scenarios, not all possible requests. Free-tier API quotas and network conditions can affect performance.

[Live evaluation details](live-eval-results.json).

**Browser verification:** a fresh vegetarian, peanut-free demo profile with a ₹300 budget was used in the hosted web app; the suggestion returned a ₹272 Mysore Masala Dosa with an estimated 23-minute ETA. The visible tool trace and cart were populated. The user approval control was required before simulated placement, after which the cart cleared and the order status appeared. Public MCP initialization, listing all eight tools and an authenticated search succeeded.

**Hosted provider configuration** (in Render environment settings; never commit API keys): `LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/`, `LLM_MODEL=gemini-3.1-flash-lite`, `LLM_API_KEY` set as a secret, model cost rates set to zero during free-tier tests. The app falls back on model failure. Cost is an estimate based on configured rates, not an invoice.


The independent MCP security test verifies actual Streamable HTTP access, all eight typed input/output schemas, invalid auth, blocked allergens/diet, closure, missing/expired/stale/replayed confirmation IDs, cross-user ownership, large orders and cancellation. The unavailable exact catalogue matches are intentionally reported as failures, not counted as successful substitutions.

## Deployment

This is a standard FastAPI service; deploy the Dockerfile to a container host with HTTPS and either a writable persistent volume for SQLite or a managed PostgreSQL database. Expose port 8000 (or map to the platform port), set `MCP_ALLOWED_HOSTS` to include the public hostname and localhost, and configure `MCP_ALLOWED_ORIGINS` as needed. Keep `INTERNAL_MCP_URL` pointing to the local app. Enable `ENABLE_EVAL_TOKEN=true` for challenge evaluation, disable it for a production deployment. The deployed demo uses Render with free-tier compute. It can cold-start; SQLite storage is not durable across container recreation on the free plan. The immutable catalogue is loaded at startup; user data on ephemeral disk can be lost. The optional managed PostgreSQL configuration below avoids that risk.

Create a **new public GitHub repository** after the brief unlock, then from the project directory:

```sh
git init -b main
git add .
git commit -m "Build Twiggy Genie commerce and MCP agent"
gh auth login
gh repo create twiggy-genie --public --source=. --remote=origin --push
```

The repository must not contain real credentials, database files, or user data. Dataset is the supplied challenge seed. This repository was created and uploaded after the brief unlocked, and deployed to Render. ChatGPT assisted with engineering, debugging, evaluation and documentation; the participant configured and deployed the repository.

## Restaurant discovery (December 25 update)

Open **Explore restaurants** in Genie. Three tabs provide top-rated restaurants, bestsellers and closest restaurants. Restaurant and dish ratings come directly from the supplied catalogue, not the LLM. Bestseller counts aggregate quantities from simulated non-cancelled orders; the seed contains no historical sales. Where there is no order history, the UI explicitly shows top-rated matching dishes rather than inventing popularity. No raw customer or order identity is exposed.

The profile has dedicated gluten and peanut exclusion checkboxes. They persist as ordinary profile allergens and are validated by the same commerce code when adding, previewing and placing orders. Existing incompatible cart items are removed on profile updates. The UI says “no gluten listed” or “no peanut listed”, not guaranteed allergen-free; cross-contact and ingredients outside the catalogue cannot be verified.

Closest means straight-line distance to the user's saved latitude/longitude; if absent, results are labeled as distances from the selected city centre. The optional browser location button requires permission and saving the profile. The app does not geocode street addresses. ETA still uses the road-adjusted distance plus prep and overhead.

The existing `search_restaurants` MCP tool and `GET /api/restaurants` support an optional `sort_by` of `rating` (default), `distance`, or `bestsellers`; a restaurant includes `distance_km` and `distance_basis`, and dishes include `simulated_sales` (populated for bestseller ranking and menus). The eight required tools and existing inputs remain compatible. Genie supports read-only questions such as “Which restaurant is the closest?”, “Show top-rated restaurants” and “Show bestsellers”; discovery does not add anything to the cart. An explicit selection from an Explore card goes through Genie and MCP, then requires a fresh preview and confirmation.

Run the new independent SDK regression test on a fresh local database alongside the server:

```sh
python tests/discovery.py
```

It verifies restaurant and distance ordering, dietary exclusions, REST/MCP parity, non-mutating discovery, exact dish selection and preview, simulated bestseller counts, and removal of cancelled orders from those counts. The original MCP security suite also passed.

**Post-update local regression run:** all 40 supplied intents exercised on December 25, 2026. 34/40 task successes (85%), zero measured constraint violations, 4.83 mean MCP calls, 1.5174 s mean latency and $0 model cost in deterministic mode. Same six unmet exact catalogue requests as previously documented. See [discovery-eval-results.json](discovery-eval-results.json). The December 24 live Gemini results above describe the previous deployed build; rerun hosted evaluation after deploying the update. JavaScript syntax, backend integration and subsequent live browser verification passed, including restaurant rankings, dietary exclusions, and a corrected exact dish selection.


## Final guardrail hardening (December 25)

The final audit discovered several cases beyond the supplied evaluation set: chat-only allergens could be lost across edits, negated cancellation could cause an unwanted order cancellation, zero quantity caused a generic error, and a broad named ingredient could be ignored. These are now independently regression-tested. Genie retains additional allergy/diet restrictions within its conversation; declared exclusions and explicit total-budget/ETA limits are also stored with the current cart and enforced transactionally by the shared commerce service. They survive direct cart quantity edits and are revalidated before preview and placement. Clearing the cart clears cart-specific constraints; saved profile restrictions persist. Conversation-level dietary exclusions remain conservative until a new conversation.

The existing eight MCP tool names are unchanged. The add_to_cart tool accepts optional max_total, allergens, diet and max_eta arguments (also supported by REST cart edits). The default budget remains per meal rather than rejecting a legitimate multi-serving order automatically; clients pass the user's authorized total as max_total to enforce a whole-cart cap. Changing that cap is an explicit request parameter, not evidence that the external client actually obtained user consent. High-value preview and extra approval are still required above ₹2,000. Other callers should obtain genuine consent rather than merely set flags.

Safety checks remain dependent on the supplied catalogue and are not a real-world allergen certification. No real payment or delivery occurs.

Regression command (fresh database, running local service):

```sh
python tests/guardrail_regressions.py
python tests/discovery.py
python tests/mcp_security.py
```

### Final measured results

| Metric | Hosted discovery build, before guardrail hardening | Final local guardrail build |
|---|---:|---:|
| Supplied intents | 40 | 40 |
| Success | 34/40 (85%) | 34/40 (85%) |
| Measured constraint violations | 0 | 0 |
| Mean MCP calls | 4.83 | 5.25 |
| Mean latency | 9.7166 s | 1.7363 s |
| Model cost (configured rates) | $0.00 | $0.00 |
| Successful LLM planning | 21/40 | 0/40 (deterministic run) |

See [final-hosted-eval-results.json](final-hosted-eval-results.json) and [safety-eval-results.json](safety-eval-results.json). The additional view_cart check on preview accounts for the modest increase in tool calls. All three regression suites passed. The six unavailable exact catalogue requests remain documented failures. The final local numbers are not claimed to be hosted performance; run the evaluation again after deploying the hardening patch.

## Optional features update (December 25)

All eight original MCP tools and their contracts remain unchanged.

- **Preference memory (G2):** ask “Show my usual order”. Genie counts dishes from up to 50 of the authenticated user's non-cancelled past orders and rechecks each suggested dish using the existing search MCP tool, current profile, explicit exclusions, budget, open restaurant and city. Nothing is added until you select a dish; a fresh preview is still required. No cross-account history is returned.
- **Hinglish:** type “Mujhe kuch teekha chahiye, 300 ke andar, 30 minute mein, bina moongfali, main veg hoon”. Common Roman-script Hindi phrases for budgets, time, allergies, meal preferences, quantity changes, and explicit confirmation are normalized before the existing planner. Some replies include a short Hinglish introduction and the precise English details. Unrecognized negative phrases trigger clarification rather than an action. This is limited Hinglish support, not a comprehensive Hindi translator.
- **Voice ordering:** the microphone button uses browser-native speech recognition (English India or English US). The transcript is placed in the editable message box and never automatically submitted; the user still presses Send and explicitly approves a pending order. “Read replies aloud” is opt-in and uses browser speech synthesis. Browser support varies, microphone permission is required, and the browser may process speech through its own provider. Typing remains available. No additional server speech API or fee is needed.
- **Group ordering:** create a group with a total budget, copy the invitation link, and invite up to 19 friends in the same city to sign in or create a demo profile and join. A group card updates every four seconds while open. Each person can edit only their own lines; anyone with the unguessable invitation and an authenticated same-city account can join until it expires after 24 hours. All dishes are checked against the host and joined members' dietary restrictions, per-meal budgets as applicable, closed restaurants, and the group total. If a newly joined person has an incompatible preference, members must remove conflicting items before importing. Only the host can atomically import the group into an **empty** personal cart. Import marks the group as closed, does not place any order, bounds the new cart by the group budget and combined restrictions, and requires the ordinary fresh Genie preview and explicit approval. Group order checkout is for one delivery address; payments and bill splitting are out of scope.
- **Time-of-day picks:** ask “What should I eat now?” for breakfast, lunch, snack or dinner recommendations based on current IST, filtered through the normal MCP search. This implements the prompt's *time of day or weather* option without an extra weather provider; live weather recommendations are not included.

### Verification of optional features

Run against a fresh local instance (see setup above):

```bash
python tests/bonus.py
python tests/mcp_security.py
python tests/guardrail_regressions.py
python tests/discovery.py
python evals.py --output bonus-eval-results.json
node --check static/app.js
```

Local HTTP regression tests passed for Hinglish budgets/allergens/ETA, explicit confirmation, negative cancellation, history isolation, time-based suggestions, group membership and ownership, aggregate budget, dietary restrictions, import and replay protection. All three existing integration suites also passed. The final local 40-intent deterministic run: **34/40 (85%) task success, 0 measured constraint violations, 5.25 mean tool calls, 1326.0 ms mean latency, $0 model cost**. See [bonus-eval-results.json](bonus-eval-results.json). The same six unavailable catalogue matches remain documented misses. These results do not assert hosted performance or hidden-test success.

Optional browser test: `python tests/bonus_browser.py` with Playwright (`pip install playwright`) and a locally installed Chromium (set `CHROMIUM_PATH` if needed). It is designed to mock speech APIs and check the browser group invitation flow. It could not run in the development environment because the Chromium executable was missing. Actual microphone and spoken output need a supported browser and manual permission/verification after deployment. No claim of live deployment of these additions is made until the upload and Render redeploy are verified.

## Restaurant ranking and customer review update

Explore and Genie now support highest and lowest **catalogue ratings** (a transparent proxy for most/least recommended, not actual recommendation counts), and fastest/slowest delivery. For a fair restaurant-level comparison, delivery ranking compares each open restaurant's **shortest eligible dish ETA**, after dietary, allergen, city, budget and delivery filters. The original rating, distance and bestsellers modes are preserved. Ask, for example, “Show fastest delivery” or “Show least recommended restaurants”. Discovery does not change the cart.

Customers can rate a restaurant from a delivered simulated order, on a scale of 1–5 stars, with an optional 500-character comment. Only the owner of the delivered order can submit or update one review per restaurant per order. The restaurant must be represented in that order. The explore UI shows the seed catalogue rating separately from the average and count of actual customer-entered ratings in this simulator. Review text is displayed as plain text, never supplied as agent instructions or MCP tool output. Public review display does not expose accounts, order IDs or delivery addresses. The app does not moderate user-generated reviews; do not include personal details.

Nutrition: the supplied dataset does not contain calories, ingredients by weight or portion sizes. Dish output exposes nullable `calories_kcal` (null throughout this dataset); the UI and Genie explain that values are unavailable rather than guessing. No calorie-based filtering or nutritional claims are made.

`python tests/reviews.py` covers ranking, read-only chat, unavailable calorie handling, review ownership, delivered-order checks, rating bounds, one review per restaurant/order and separation of raw review text from structured catalogue output. The test must use a disposable local database, because it advances an order timestamp for simulator testing. The mandatory eight MCP tools and original evaluation endpoint remain unchanged.

## AI Usage Log

ChatGPT was used as a development assistant for architecture planning, code generation, debugging and technical guidance.

The development process involved reviewing the competition requirements, prioritising features, managing GitHub updates, configuring the deployment and validating the application's functionality.

Additional features, including restaurant ratings, bestsellers, dietary filters and nearby restaurant discovery, were introduced to improve the user experience beyond the mandatory requirements.

AI assisted with implementing these enhancements, identifying edge cases, strengthening safety mechanisms and preparing automated evaluations. Hands-on validation included MCP Inspector testing, authentication, order confirmation and live application testing.

Google Gemini was integrated into Genie for natural-language interpretation, while critical validations and order confirmation are enforced through backend logic.

## Test Access and Feature Status

Open the deployed web app and select **Demo** to create a fresh test profile without fixed credentials, or use signup and login. All orders are simulated. All six mandatory requirements and three good-to-have features are implemented. Hinglish, preference memory, group orders and time-based recommendations have passed backend testing. Voice input/output requires a supported browser and microphone permission; real speech has not been independently verified. Weather-based recommendations are not included; time-of-day recommendations cover that bonus category.

### Latest local regression results

All five backend integration suites passed (MCP security, discovery, safety guardrails, bonus and reviews). The deterministic 40-intent evaluation after the ranking/review update recorded **34/40 task successes (85%), zero measured constraint violations, 5.25 mean tool calls, 1418.2 ms mean latency, $0 model cost**. See [reviews-eval-results.json](reviews-eval-results.json). The six unavailable catalogue requests remain recorded misses. JavaScript syntax checks passed; live deployment and the new review browser UI must still be verified.

## Interface and conversation refinement

The existing browser application has been restyled with a restrained editorial visual identity, local system fonts, responsive navigation, a more readable chat and cart, and consistent dialog controls. The chat topic selector offers meal search, recommendations, delivery speed, dietary preferences, usual orders, cart updates, tracking, cancellation, group orders and reviews, plus an Other option. Selecting a chat topic only fills an editable draft; it never sends a message or changes an order. Existing typed text is preserved. Group and review topics offer explicit buttons opening the appropriate existing dialogs.

Genie now handles short greetings and thanks as read-only turns and presents cart previews, refusals and confirmations in a more conversational tone. The structured result kinds and backend validation/confirmation state machine are unchanged. The optional LLM remains a search-constraint planner rather than a free-form commerce agent.

Latest local verification: all six backend regression suites (conversation, reviews, MCP security, safety guardrails, discovery and bonus) passed. The topic-selector JavaScript unit test (`node tests/chat_topics.js`) passed, including preserving typed text and no automatic sending. The deterministic 40-intent evaluation after the redesign recorded **34/40 task successes (85%), zero measured constraint violations, 5.25 average tool calls, 1384.5 ms mean latency and $0 model cost**. See [redesign-eval-results.json](redesign-eval-results.json). Same six unavailable catalogue requests. JavaScript syntax and HTML element-reference checks passed; visual browser inspection and live verification remain pending.

## Final edge-case audit

The conversational planner recognizes additional common allergy/intolerance phrases, including “peanut allergy”, “cannot eat peanuts” and “peanuts are not safe for me”. General nut exclusions cover both peanut and tree-nut categories. A declared but unidentified allergy triggers clarification instead of a cart change. Explicit negative ordering commands and review inquiries are read-only; asking for fastest and slowest in one turn returns both estimates. Conversation-level explicit budget and ETA are checked again at preview, in addition to commerce-layer persistent cart rules. Switching browser accounts clears the previous conversation and order display, stops tracking and ignores outdated cart-edit responses.

`python tests/adversarial.py` passed, along with the six earlier backend integration suites and the browser-code unit tests (`node tests/chat_topics.js`). Final local deterministic evaluation: **34/40 task successes (85%), zero measured constraint violations, 5.25 mean tool calls, 1483.7 ms mean latency, $0 model cost**. See [final-audit-eval-results.json](final-audit-eval-results.json). The same six catalogue-related misses remain. These tests are not proof that all hidden tests or arbitrary natural-language phrasing will pass; allergy matching relies on the supplied catalogue and is not a real-world cross-contact guarantee. Reviews are verified against simulated deliveries, not real purchases, and the public demo token endpoint has no production-grade abuse prevention. No new hosted or full-browser verification has been performed for this patch. Free hosting may affect uptime; local SQLite on ephemeral storage also affects persistence.

## Unavailable catalogue requests: safe recovery

The unmodified supplied dataset has no biryani in Pune or Delhi, no restaurant named Spice House 7, and no dessert menu in Mumbai or Hyderabad. Genie now handles these cases with a read-only search for explicitly labelled alternatives. It does not substitute a meal without the user's selection, change the city, relax dietary/allergen constraints, change quantity, or exceed an explicitly stated budget. Ingredient-related alternatives are offered for named biryani requests; missing restaurants lead to other eligible restaurants; unavailable desserts may lead to clearly labelled savoury suggestions. The user then selects a dish and receives a fresh, ordinary preview before placing it. A budget increase must be explicitly stated for an over-budget alternative; it is never displayed as a selectable within-budget option.

The original strict 40-intent evaluation and all seed files are unchanged. A separate supplemental regression, `python tests/unavailable_intents.py`, exercises the six previously unfulfilled requests with simulated follow-up user choices. It checks no mutation before selection, city, profile diet and allergens, original quantity, budget, preview, explicit approval and the extra confirmation above ₹2,000. Five cases have an alternative within the original restrictions. For Hyderabad's ₹150 request, the test explicitly approves a new ₹184 budget for a savoury alternative before preview. All six supplemental recovery scenarios passed; these are **not six additional exact successes**. [Supplemental recovery results](unavailable-recovery-results.json).

Latest local deterministic strict run after recovery hardening: **34/40 (85%) exact-intent task successes, zero measured constraint violations, 5.42 mean tool calls, 1806.3 ms mean latency, $0 model cost**. See [recovery-eval-results.json](recovery-eval-results.json). The extra calls arise from real read-only alternative searches. The six recovery scenarios and strict run were repeated after preserving offer constraints across typed alternatives. The earlier integration suites also passed during development of this update; the final recovery hardening was retested with the targeted suite and all 40 original intents. Live deployment and full browser checks are still pending.

## Final menu and constraint hardening

The same commerce validation now normalizes common allergy aliases (e.g. cashew to tree nut, prawn to shellfish, lactose to dairy); generic nut exclusions include peanut and tree nut. Unsupported nonempty allergen categories fail closed because the catalogue cannot verify them. The planner recognizes budget phrases such as “my budget is ₹300”, “I only have ₹300” and “no more than ₹300”; time-only limits are not parsed as budgets.

Ask “Show menu of Sweet Corner 85” or “Show menu of restaurant R085” to see a read-only compatible menu and prices. The Explore cards include a View menu button, and the chat topic dropdown has a menu option. A requested full restaurant name or ID identifies the exact restaurant, including when a dish is also named. Menus display eligible dishes within the profile or explicit budget, and closed restaurants have no selectable dishes. Selecting a dish creates a normal preview, not an order. No change to the MCP contract or seed dataset.

Test with `python tests/final_menu_safety.py` against a disposable local instance. The original evaluation and recovery tests were rerun unchanged. Final public browser verification is pending deployment restoration and the new commit.


## Persistent accounts on free hosting (optional PostgreSQL)

The application uses SQLite locally unless `DATABASE_URL` is configured. A managed PostgreSQL database (for example, Neon's free plan) stores accounts, profile preferences, carts, confirmation records, order history, reviews and groups outside the Render container. The latest successful signup/login timestamp is saved privately for registered accounts; demo accounts have no email or login timestamp. No public user listing or login analytics endpoint is exposed.

1. Create a free PostgreSQL project. Use a nearby region and copy the pooled connection URL with TLS enabled.
2. In the existing Render web service, open Environment and add `DATABASE_URL` with the generated connection URL as its secret value. Do not commit or share this URL. Keep the other environment variables unchanged.
3. Deploy the new code. The app automatically creates its tables on startup; `/health` reports `storage: postgresql`. Create a fresh demo token or log in to verify a database-backed request.
4. Test a new account and simulated order, redeploy, and verify that the account and order still exist.

Do not configure a production database when running tests. `tests/persistence.py` uses a disposable database and requires `ALLOW_DISPOSABLE_DB_TEST=1`. The test checks hashed credentials, token rotation, login timestamps, simultaneous placement with one confirmation, and a fresh application process reading the persisted account and order. Example with disposable SQLite:

```sh
TWIGGY_DB=/tmp/twiggy-persistence-test.sqlite3 ALLOW_DISPOSABLE_DB_TEST=1 python tests/persistence.py
```

For a disposable PostgreSQL instance, set its `DATABASE_URL` instead. PostgreSQL transaction-level advisory locks serialize writes, preserving the atomic confirmation and cart rules. A configured PostgreSQL connection failure does not silently fall back to SQLite.

Switching to a fresh PostgreSQL database does not automatically import prior ephemeral SQLite accounts or orders. The seed catalogue is unchanged. Free hosting can still cold-start and free database/model quotas still apply. In-progress chat and approval state remain process-local; after a restart users can re-preview their persisted cart. This simulator is for evaluation; use a test email, unique test password and fictional address rather than sensitive personal details. Passwords and bearer tokens are hashed; account and order records are private and should not be exported to the public repository.

### PostgreSQL regression results (December 27, 2026)

Local PostgreSQL 16.2, deterministic planner, supplied 40-intent test: **34/40 (85%)**, zero measured constraint violations, 5.42 average tool calls, 2652.7 ms mean latency and $0 model cost. See [postgres-eval-results.json](postgres-eval-results.json). The same six exact-catalogue failures remain; this is a local run, not a measurement of hosted Neon or Render latency. The persistence, MCP security, bonus/group, reviews, guardrail and menu safety suites passed against PostgreSQL. The existing SQLite account schema migration and cross-process persistence test also passed locally.

### City browsing and expired-session recovery

Plain questions such as “what r the available restaurants in the city” use the authenticated `search_restaurants` tool, list open restaurants with eligible dishes in the selected city, and offer read-only menu shortcuts. Diet, allergens, and the per-dish budget remain in force. Requests for another delivery city ask the user to update their profile. Browsing never places an order; an earlier pending approval is cleared. Invalid browser bearer tokens clear the previous account display and prompt the user to log in or start a new demo; no request is automatically retried. A temporary connection failure is not treated as a token expiry.

Run `python tests/city_restaurants.py` against a disposable local instance and `node tests/session_recovery.js` for the focused regressions.

Local regression on December 27: all six cities passed the restaurant-listing test, including the reported wording, menu selection, cross-city clarification, cart preservation and rejection of a stale chat approval. The JS session recovery and SSE 401 tests, previous topic/account-switch checks, menu safety and actual SDK security suites also passed. The deterministic 40-intent evaluation remained **34/40**, with 0 measured constraint violations, 5.42 average tool calls, 1624.2 ms mean latency and $0 model cost. See [city-session-eval-results.json](city-session-eval-results.json). This run used local SQLite; the database adapter and deployed PostgreSQL configuration were unchanged. Hosted verification and a full browser test of this patch are separate.

## Final natural-language safety and Chef Genie

Genie handles coordinated exclusions such as "peanuts and dairy" and "peanuts and sesame", including comma-separated and compound profile/MCP values. If an explicitly excluded ingredient cannot be verified from the catalogue, Genie refuses to guess; nothing is added or placed. The conversational guardrail also recognizes common negative budget comparisons, asks the user to change their profile when another supported delivery city is requested, and treats dish-price/availability questions as read-only search rather than ordering. Existing cart revisions and confirmation checks remain unchanged.

The optional cat-chef branding is an original CSS/HTML mascot and ordinary emoji; no generated illustration, stock picture, remote image request or additional runtime dependency is used. The mascot appears on the welcome screen after sign-in and when starting a new chat. The small header icon remains during conversation. Desktop and mobile keep the original ordering controls.

Run `python tests/final_chef_safety.py` against a disposable local server for the new guardrails. Optional actual-browser smoke test: install Playwright and Chromium, then run `ALLOW_DISPOSABLE_DB_TEST=1 python tests/chef_browser.py` (set `CHROMIUM_PATH` if needed). It uses fresh browser contexts and checks desktop/mobile mascot layout, read-only price enquiry, new-chat welcome restoration and the actual HTTP 401 reconnection path. Do not run mutation tests against a real user database.

**December 27 final regression:** `tests/final_chef_safety.py`, the prior bonus/adversarial/guardrail/menu and MCP security suites, JS topic/account-switch/session recovery tests, and actual Chromium desktop/mobile smoke test passed locally. The deterministic 40-intent evaluation remained **34/40 (85%)**, zero measured constraint violations, 5.42 mean tool calls, 1560.2 ms mean latency and $0 model cost. See [chef-eval-results.json](chef-eval-results.json). The six exact catalogue-related failures are retained. These local results do not guarantee hidden-test success or production allergen safety. The configured PostgreSQL deployment and eight-tool MCP contract are unchanged; the final patch must be separately deployed and checked live.

## Multiple-dish ordering

Genie recognizes explicit item lists, including "masala dosa, idly and fries", and normalizes common idli spellings. Each item is searched separately through MCP, with its own quantity and shared dietary, allergen, delivery and budget constraints. Genie checks the combined price before changing the cart. If any requested dish has no eligible catalogue match, Genie explains which items are missing and which are available, leaves the existing cart untouched and asks the user to make a new selection. Fries are not present in the supplied seed catalogue; no dishes are fabricated. A fresh request for available items generates a combined preview and requires explicit approval. A previous approval cannot authorize an incomplete request.

The existing add_to_cart MCP tool accepts optional additional_items (dish_id and quantity) and the add_many and replace_all actions for atomic cart changes. All eight required tool names, existing single-item inputs, confirmation flow and database schema are retained. The simulated cart can contain dishes from different restaurants; the estimated completion time is the maximum of their individual ETAs, not a real multi-stop delivery promise.

Run `python tests/multi_items.py` against a disposable database. This checks coordinated item parsing, missing items, quantities, total budget, no partial updates, explicit approval and REST/MCP validation. It and the actual SDK MCP security suite passed locally with both SQLite and PostgreSQL. Previous chef-safety, guardrail and bonus suites passed locally with SQLite.

**December 27 multi-item regression:** the original deterministic 40-intent evaluation remains **34/40 (85%)**, zero measured constraint violations, 5.42 average tool calls, 1275.7 ms average latency and $0 model cost. See [multi-item-eval-results.json](multi-item-eval-results.json). This was a local SQLite run without model calls; the six strict evaluation failures remain. Live deployment and hidden-test results are not implied by these results.

## Restaurant choice before checkout

Dish responses now include the source restaurant's catalogue name and rating alongside its existing ID. Genie displays these in every cart preview, and the web cart displays them next to each dish. The user can name a restaurant in the initial request ("Order masala dosa from Sweet Corner 85"), approve the suggested restaurant with the normal checkout confirmation, or use **Change restaurant** to compare eligible suppliers. With multiple items, choose which line to change. Genie recommends the highest catalogue-rated matching restaurant, with exact variant preference, price and ETA as tie-breakers, and shows the actual dish variant, quantity, line price and new whole-cart total. It does not invent restaurants or silently substitute a different base dish.

The comparison is read-only; choosing an offered alternative uses the same MCP menu and cart replacement tools. A choice is tied to the current cart revision and must still match current search constraints. The original cart budget, diet, allergens and ETA limits remain enforced by the commerce transaction. A fresh preview is required after selection, including second approval above ₹2,000. The optional restaurant name/rating output fields are backward compatible with stored order snapshots, and no database migration or mandatory MCP tool name changes are needed.

`python tests/restaurant_choice.py` passed locally, covering source attribution, multi-line comparison, unchanged cart during comparison, stale choice rejection, switching one line and confirming the new preview. The prior multi-item and actual SDK MCP security tests also passed locally. The 40-intent local deterministic regression remained **34/40 (85%)**, zero measured constraint violations, 5.42 average tool calls, 1624.4 ms mean latency, and $0 model cost. See [restaurant-choice-eval-results.json](restaurant-choice-eval-results.json). These local SQLite results are separate from hosted verification; no new full-browser test has been run for this patch.

## Restaurant-first ordering (latest workflow)

For a new natural-language order without a named restaurant, Genie now searches only and returns selectable restaurant options, labeled with the actual dishes, quantities, restaurant ratings, estimated ETA and proposed cart totals. It recommends a feasible option, but does **not** change the cart or call preview_order until the user selects one. For multiple dishes, it prefers feasible single-restaurant baskets where available, and may offer combinations of explicitly named restaurants. A single eligible restaurant also needs explicit selection. The UI displays a button for each offer; the user can type an offered restaurant name/ID or choose the specified option. A named restaurant in the original order, or a user selecting an exact dish from a displayed menu, already establishes restaurant choice.

Restaurant offers are process-local, per-user, bound to the cart revision and randomly identified. Selecting stale, cross-user or unoffered options fails without cart changes. A plain "yes" before restaurant selection does not add or place an order. The chosen plan is checked through MCP menu lookup and atomic cart mutation; persistent commerce restrictions remain enforced. A separate fresh preview and explicit approval are still required, with double approval above ₹2,000. Existing restaurant change buttons also remain available. The eight required MCP tools retain their names; add_to_cart's existing batch actions now also accept a single primary item to support atomic whole-cart replacement. No database migration is needed.

The eval script explicitly simulates the user's restaurant selection when offered, audits that the fresh cart remains empty and no order exists before choice, then checks the original ordering and safety outcomes. Original case inputs and expected outcomes are unchanged. Tool call counts and latency include the additional restaurant selection turn. Earlier evaluation reports measure the earlier workflow and are retained for comparison; the newest report is authoritative for this workflow.

Run `python tests/restaurant_first.py` against a disposable local server and `node tests/restaurant_first_ui.js` for the actual frontend choice-button handler. The earlier regressions' test drivers now explicitly select the recommended option where necessary to exercise the original post-selection assertions. Optional browser smoke test: `ALLOW_DISPOSABLE_DB_TEST=1 python tests/restaurant_first_browser.py` with Playwright and an installed Chromium executable. The attempted browser run in the local environment could not launch Chromium because its executable was missing. Frontend syntax and Node choice-handler tests passed; the latest actual visual browser walkthrough is pending.

The restaurant-first integration regression also passed on a disposable PostgreSQL 16.2 database initialized with UTF-8 encoding (as used by managed PostgreSQL services). Earlier temporary local fixture connection/SQL_ASCII setup issues were corrected before this successful run. Hosted Neon has not been modified.

### Weather provider resilience
Added optional WeatherAPI.com provider with Open-Meteo fallback, validated timestamps and temperature, bounded requests, and credential-safe diagnostic logging. The live provider must still be verified after deployment.
