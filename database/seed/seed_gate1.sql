-- Deterministic Gate 1 seed. Synthetic data only; no real payment provider.
-- CASE-G1-001: normal refund
-- CASE-G1-002: duplicate-effect fixture (two independent attempts)
-- CASE-G1-003: stale read model with no authoritative job/effect

INSERT INTO business.orders (order_id, currency, total_minor, status)
VALUES
    ('ORDER-G1-001', 'USD', 10000, 'CAPTURED'),
    ('ORDER-G1-002', 'USD', 10000, 'CAPTURED'),
    ('ORDER-G1-003', 'USD', 10000, 'CAPTURED')
ON CONFLICT (order_id) DO NOTHING;

INSERT INTO business.refund_cases (refund_case_id, order_id, requested_amount_minor, currency, state)
VALUES
    ('CASE-G1-001', 'ORDER-G1-001', 5000, 'USD', 'OPEN'),
    ('CASE-G1-002', 'ORDER-G1-002', 5000, 'USD', 'OPEN'),
    ('CASE-G1-003', 'ORDER-G1-003', 5000, 'USD', 'OPEN')
ON CONFLICT (refund_case_id) DO NOTHING;

INSERT INTO provider.payment_authorizations (provider_payment_id, order_id, currency, captured_amount_minor)
VALUES
    ('PAY-G1-001', 'ORDER-G1-001', 'USD', 10000),
    ('PAY-G1-002', 'ORDER-G1-002', 'USD', 10000),
    ('PAY-G1-003', 'ORDER-G1-003', 'USD', 10000)
ON CONFLICT (provider_payment_id) DO NOTHING;

INSERT INTO business.refund_read_model (refund_case_id, visible_effect_count, visible_amount_minor, visible_status)
VALUES
    ('CASE-G1-001', 0, 0, 'NOT_VISIBLE'),
    ('CASE-G1-002', 0, 0, 'NOT_VISIBLE'),
    ('CASE-G1-003', 0, 0, 'NOT_VISIBLE')
ON CONFLICT (refund_case_id) DO NOTHING;
