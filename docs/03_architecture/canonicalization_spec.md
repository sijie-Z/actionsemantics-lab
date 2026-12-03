# Semantic Payload Canonicalization Specification

**Version:** `contract_canonical_v1`  
**Purpose:** Make idempotency payload comparison deterministic across retries and supported language implementations.

## 1. Scope

This specification defines the fingerprint of the business-effect payload. It does not define the business identity of an operation and does not create an idempotency key.

- `identity_fields` group attempts into one logical business action.
- `effect_fields` are required fields that determine the effect.
- `optional_effect_fields` are effect-relevant fields included only when present.
- `ignored_fields` are explicitly excluded diagnostic or descriptive fields.
- The idempotency key scopes the provider-side claim; the payload hash detects reuse of that key with changed effect parameters.

The contract validator must reject a field declared in both `effect_fields` and `optional_effect_fields`, or in either effect list and `ignored_fields`. A field omitted from all three lists is not silently accepted as fingerprint input; the tool schema/contract validator must either reject it or the contract must explicitly add it to `ignored_fields`.

## 2. Canonicalization algorithm

1. Validate the input against the tool schema and Effect Contract before canonicalization.
2. Construct a new object containing every `effect_fields` property and every present `optional_effect_fields` property. Do not copy arbitrary input keys.
3. Require all money values to be integer minor units. Reject floats, NaN, Infinity, and booleans where an integer is required.
4. Validate currency as an uppercase ISO-4217-style three-letter code at the contract boundary; do not silently uppercase it during hashing.
5. Preserve identifier and string values exactly. Do not trim whitespace, case-fold, or Unicode-normalize silently. If a business domain requires normalization, define it as explicit contract validation before hashing and version that behavior.
6. Serialize the selected object using RFC 8785 JSON Canonicalization Scheme (JCS), UTF-8 encoded. Use a maintained RFC 8785 implementation; do not implement key ordering or number serialization ad hoc.
7. For this version, numeric values must be integers within the IEEE-754 safe integer range `[-9007199254740991, 9007199254740991]`. Larger numeric identifiers/amounts must be represented as validated decimal strings in a future contract version.
8. Compute `SHA-256(canonical_utf8_bytes)`. Store the algorithm identifier and digest; never store raw idempotency keys.

## 3. Excluded values

Never include `run_id`, `attempt_id`, `mcp_request_record_id`, JSON-RPC Request ID, `trace_id`, `span_id`, timestamps, transport headers, or the idempotency key itself unless a future explicitly versioned business contract says a field changes the business effect. `ignored_fields` are excluded even if present.

## 4. Same-key behavior

- Same scope + same key digest + same fingerprint: return original committed result or the existing in-progress result according to the contract.
- Same scope + same key digest + different fingerprint: reject with `IDEMPOTENCY_KEY_PAYLOAD_MISMATCH`; do not create a new job/effect.
- Missing key when the contract requires one: record a contract deviation. The test fixture may deliberately permit it in a labelled negative-control arm; production behavior should follow the declared contract.
- Different key for the same logical action: the Effect Contract still groups effects by `identity_fields` and evaluates `max_effects_per_action`; a new key must not redefine the user's intent.

## 5. Golden test vectors

The sample vectors are in [`../04_api/examples/fingerprint-test-vectors.json`](../04_api/examples/fingerprint-test-vectors.json). Implementations must prove that object property order does not change the digest, ignored fields do not change the digest, and effect-relevant field changes do change it.

## 6. Sample refund contract interpretation

For `refund-write-v1`, `refund_case_id`, `order_id`, `provider_payment_id`, `amount_minor`, and `currency` determine the refund effect. `reason` is descriptive and appears in `ignored_fields`; changing its text does not change the sample fingerprint. If a particular business provider gives `reason` accounting/legal semantics, that provider must create a new contract version that includes it as an effect field.


## 7. Implementation conformance tests

The package's static fingerprint-vector check covers only the current ASCII-string/integer fixture subset. It is a consistency check, **not** an implementation of RFC 8785 and not proof of full JCS conformance. The implementation must use a maintained RFC 8785 library and add runtime tests for Unicode ordering/escaping, numeric serialization boundaries, negative zero/float rejection policy, nested objects/arrays, omitted optional fields, and cross-language digest equality. Record the library name/version and include upstream RFC 8785 test vectors where licensing permits.
