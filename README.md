<p align="center">
  <img src="web/public/istad-seal.png" width="80" alt="ISTAD seal">
</p>

# ISTAD Payment Gateway Integration

A customer signs in to **ISTAD Market**, adds products to a cart, and pays for a Spring order with **Bakong KHQR** or **Stripe Checkout**. The checkout shows the order as paid once FastAPI verifies the payment and the Order Service confirms it.

[Architecture](#architecture) · [Local setup](#local-setup) · [Payment API](#payment-api) · [Stripe UI modes](#stripe-ui-modes) · [Testing](#testing)

## Assignment overview

| Part | What to look for | Implementation |
| --- | --- | --- |
| **1 · Bakong KHQR** | Dynamic QR with account, amount, currency, bill number, and expiry. Handwritten TLV, CRC-16, and MD5. All ten Bakong Open API calls. | [KHQR generator](khqr/generate.py) · [CRC and TLV](khqr/tlv.py) · [MD5](khqr/md5.py) · [Bakong client](services/bakong_client.py) |
| **2 · Stripe and custom checkout** | Four Checkout UI modes. The default Elements page shows the order summary and offers Stripe or Bakong. A signed webhook confirms Stripe payments. | [Storefront](web/app/pay/page.tsx) · [Stripe service](services/stripe_service.py) |
| **3 · E-commerce integration** | IAM login, a PostgreSQL product catalog, customer profiles, order creation, and a paid-order result. FastAPI reads the total from the customer's order. | [IAM verification](services/iam_client.py) · [Order client](services/order_client.py) · [Payment routes](routers/payment.py) |

## Architecture

```mermaid
flowchart LR
    Browser["Customer browser"] --> Gateway["Spring Gateway"]
    Gateway --> Web["Next.js storefront"]
    Gateway <-->|Sign in| IAM["IAM Service"]
    Gateway --> Catalog["Business Service · catalog"]
    Gateway --> Customer["Customer Service"]
    Gateway --> Order["Order Service"]
    Gateway --> Pay["FastAPI Payment Service"]
    Pay <-->|Read total / confirm payment| Order
    Pay --> DB[("Payment PostgreSQL")]
    Pay <-->|Verify KHQR by MD5| Bakong["Bakong Open API"]
    Pay -->|Create Checkout Session| Stripe["Stripe"]
    Stripe -->|Signed webhook| Pay
    Order -->|Paid order event| Kafka["Kafka"]
    Kafka --> Notify["Notification Service"]
```

**At checkout**, the browser sends product IDs and quantities. The Order Service looks up prices and saves the total. FastAPI verifies the IAM token, checks order ownership through the Order Service, and creates a payment for that total.

**At confirmation**, Bakong must report the expected receiver, amount, and currency. For Stripe, FastAPI verifies the webhook signature over the original request body and matches the payment metadata, order, amount, and currency. PostgreSQL allows one pending or paid attempt per order. The Order Service records the successful payment and publishes `order-payment-events`.

## Local setup

Use PowerShell from the payment project root. You need **Python 3.12+**, **uv**, **Node.js 20.9+** with npm, **Docker Compose**, the **Stripe CLI**, and the companion **istad-ite-platform** Spring project with **JDK 25**.

### 1. Configure the payment service

```powershell
if (!(Test-Path .env)) { Copy-Item .env.example .env }
uv sync --locked
docker compose up -d db
```

Compose starts the payment database on `127.0.0.1:5433`. Fill in the local `.env` using the [configuration template](.env.example).

| Settings | Values for local development |
| --- | --- |
| `BAKONG_TOKEN`, `BAKONG_EMAIL`, `BAKONG_ACCOUNT_ID`, `BAKONG_MERCHANT_NAME` | Use the approved account and its exact ASCII display name. |
| `STRIPE_SECRET_KEY`, `STRIPE_PUBLISHABLE_KEY` | Use the secret and publishable keys from the same Stripe test account. |
| `STRIPE_API_VERSION`, `STRIPE_RETURN_URL` | Use `2026-03-25.dahlia` and `http://localhost:9999/pay`. |
| `PAYMENT_SERVICE_TOKEN` | Generate a long random value and set the same value in the Spring Order Service. |
| `IAM_ISSUER_URI`, `ORDER_SERVICE_URL` | Defaults are `http://localhost:39000` and `http://localhost:9092`. Set `IAM_JWKS_URL` only for a custom signing-key endpoint. |
| `DATABASE_URL` | The template points to the payment database created by Compose. |

### 2. Start the Spring platform

In **istad-ite-platform**, start platform PostgreSQL, Consul, and Kafka. In IntelliJ, run IAM, Business, Customer, Order, Notification, and Gateway with the project JDK.

| Spring service | Local configuration |
| --- | --- |
| Business | Set `BUSINESS_DB_PASSWORD` for the platform PostgreSQL user (default `iteuser`). The default catalog URL is `jdbc:postgresql://localhost:9543/db_business`. Override it with `BUSINESS_JDBC_URL` if needed. |
| Order | Connect to the platform order database and set `PAYMENT_SERVICE_TOKEN` to the FastAPI value. Business and Customer listen on ports `9090` and `9091`. |
| Gateway | Route the storefront to `http://localhost:3000` and payments to `http://localhost:8000`. The defaults use these addresses. |

For local IDE runs, Business can load `business.env.local` from its service directory, and Order can load `order.env.local` from its main module. Liquibase seeds missing demo products while preserving existing prices. On a customer's first order, the Order Service can create a missing profile from verified IAM claims.

### 3. Start the webhook listener, API, and storefront

Use a separate terminal for each process. Start the listener first so FastAPI picks up the signing secret at startup.

**Stripe CLI** — run `stripe login` on first use, then forward the test events:

```powershell
stripe listen --events checkout.session.completed,checkout.session.async_payment_succeeded,checkout.session.async_payment_failed,checkout.session.expired,payment_intent.succeeded,payment_intent.payment_failed --forward-to http://127.0.0.1:8000/api/payments/webhooks/stripe
```

Copy the listener's signing secret into `STRIPE_WEBHOOK_SECRET` in `.env`. Restart FastAPI if you change this value while it is running.

**FastAPI** — from the payment project root:

```powershell
uv run uvicorn main:app --reload --host 127.0.0.1
```

**Next.js** — from a fresh terminal at the same root:

```powershell
Set-Location .\web
npm ci
npm run dev
```

Open the [storefront through Gateway](http://localhost:9999/pay) for IAM login and checkout. For direct API inspection, use [FastAPI Swagger UI](http://127.0.0.1:8000/docs) or the [health endpoint](http://127.0.0.1:8000/health).

## Payment API

| Endpoint | Authentication | Result |
| --- | --- | --- |
| `POST /api/payments` | Customer IAM bearer token | Creates a payment for an existing order · HTTP 201 |
| `GET /api/payments/{id}` | Customer IAM bearer token | Returns the owner's payment status |
| `GET /api/payments/{id}/qr` | Customer IAM bearer token | Returns the active KHQR as `image/png` |
| `POST /api/payments/webhooks/stripe` | `Stripe-Signature` | Processes a signed Stripe event |

**Create and check a Bakong payment.** Place an order in the storefront first. Supply its ID and a valid IAM access token in your local shell.

```powershell
$api = 'http://127.0.0.1:8000/api/payments'
$headers = @{ Authorization = "Bearer $env:IAM_ACCESS_TOKEN" }
$body = @{ order_id = '<order-id>'; method = 'BAKONG' } | ConvertTo-Json
$payment = Invoke-RestMethod -Method Post -Uri $api -Headers $headers -ContentType 'application/json' -Body $body
Invoke-RestMethod -Uri "$api/$($payment.id)" -Headers $headers
```

**Create a Stripe Elements payment.** Send this JSON to the same endpoint using a fresh order. FastAPI supplies the amount and currency from the Order Service.

```json
{
  "order_id": "<order-id>",
  "method": "STRIPE",
  "stripe_ui_mode": "elements"
}
```

**Payment states:** `PENDING` → `PAID`, `FAILED`, or `EXPIRED`. Cancelling an open Stripe Checkout Session expires it and lets the customer choose a new method. A declined card can be retried in the same open session. A browser return alone leaves the payment unconfirmed.

## Stripe UI modes

| Mode | Where the customer pays | What the site controls | Best fit |
| --- | --- | --- | --- |
| `hosted_page` | On Stripe after a redirect | Branding and the return experience | A quick hosted checkout |
| `embedded_page` | Inside the site with `EmbeddedCheckout` | The page surrounding Stripe's full checkout | Keeping customers on the storefront |
| `form` | Inside the site with `CheckoutForm` | The surrounding layout and form appearance | An integrated, ready-made payment form |
| **`elements`** (default) | On the custom page with `PaymentElement` | Layout, styling, order summary, and method selection | One checkout offering both Stripe and Bakong |

Hosted Checkout uses `success_url` and `cancel_url`. The other modes use `return_url`. Stripe receives USD and KHR amounts in minor units. The storefront accepts whole riel for KHR orders.

## Bakong verification

The async client covers token renewal, QR deeplinks, account lookup, and transaction lookup by MD5, full hash, short hash, instruction reference, external reference, MD5 list, and hash list. After an upstream 401, the client renews the token and retries once. Manual token renewal requires `X-Payment-Service-Token`.

- **While the QR is active**, the page displays its amount and countdown. Customers can scan it or open the bank app through `POST /api/payments/{id}/deeplink`.
- **During polling**, the default interval is 60 seconds. One request can check up to 50 due MD5s. Renewals and retries count toward the persisted limit of 100 requests per UTC day.
- **After expiry**, a fresh provider lookup checks for a last-minute settlement. A confirmed unpaid result allows a new QR. An unavailable provider or missing batch result leaves the payment pending.

## Testing

**Last verified on 31 December 2026.** The payment suite passed **35 tests and 14 subtests**, and the frontend passed lint and its production build. Stripe test mode accepted all four Checkout modes. The success and decline checks passed, and the authentication-required payment succeeded after a browser challenge.

> **Live Bakong check pending.** The merchant lookup returned HTTP 503, provider code 20, at 7:57 PM Cambodia time on 31 December. When service resumes, use one small payment and verify that the same order reaches `PAID`. If the bank has already debited the customer, keep the receipt and recheck the order before attempting another payment.

Run the local checks from the payment project root.

```powershell
uv run pytest tests -q
npm --prefix web run lint
npm --prefix web run build
```

| Manual check | Expected result |
| --- | --- |
| Success · `4242 4242 4242 4242` | A signed webhook marks the Stripe test payment paid and the storefront shows the confirmed order. |
| Decline · `4000 0000 0000 0002` | The form reports a decline and the customer can retry. |
| Authentication · `4000 0025 0000 3155` | Complete the 3-D Secure challenge and wait for webhook confirmation. |
| Hosted cancellation or expired QR | The order stays unpaid and checkout offers another attempt once expiry is confirmed. |
| Invalid IAM token or unsigned webhook | The protected API returns 401 for an invalid token. The webhook returns 400 for a missing or incorrect signature. |
| Duplicate payment attempt or event | An active order payment blocks a second attempt. Replaying a success event leaves a single paid payment record. |

Use a future expiry and any three-digit CVC with the Stripe test cards. For a complete walkthrough, sign in through Gateway, add a product, place the order, pay, and check the order result. The Notification Service receives the paid-order event through Kafka.

This setup is for local coursework. Keep `.env`, `*.env.local`, and signing secrets private. A public deployment also needs HTTPS, production service credentials, network restrictions, and durable delivery of order-payment events.
