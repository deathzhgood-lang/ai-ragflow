# Payments API Integration Guide

## Metadata

- Service: `payments-service`
- Document type: `api-guide`
- Version: `2.1`

## Create a payment intent

Send `POST /v1/payment-intents` with an idempotency key unique to the business operation. Required fields are `order_id`, `amount`, `currency` and `customer_id`; amount uses the currency's smallest unit.

## Retry and errors

Reuse the same key when retrying the same operation. Retry HTTP 429 and transient 5xx responses with exponential backoff and jitter. Do not automatically retry validation or authentication errors. For 409, retrieve the existing operation using the same idempotency key. Log request IDs and sanitized order IDs, never credentials, authorization headers or full customer data.

