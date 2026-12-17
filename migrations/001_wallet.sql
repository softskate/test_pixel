CREATE TABLE users (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 100)
);

CREATE TABLE wallets (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL UNIQUE REFERENCES users(id),
    balance bigint NOT NULL DEFAULT 0 CHECK (balance >= 0)
);

-- A NULL sender represents money entering the system via a deposit.
CREATE TABLE operations (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sender_id uuid REFERENCES wallets(id),
    recipient_id uuid NOT NULL REFERENCES wallets(id),
    amount bigint NOT NULL CHECK (amount > 0),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK (sender_id IS DISTINCT FROM recipient_id)
);

CREATE INDEX operations_incoming ON operations (recipient_id, id DESC);
CREATE INDEX operations_outgoing ON operations (sender_id, id DESC);

-- No wallet FKs here: a failed request can reference a non-existent wallet.
CREATE TABLE transfer_requests (
    key varchar(128) PRIMARY KEY,
    sender_id uuid NOT NULL,
    recipient_id uuid NOT NULL,
    amount bigint NOT NULL CHECK (amount > 0),
    operation_id bigint UNIQUE REFERENCES operations(id),
    error_code text CHECK (error_code IN (
        'wallet_not_found', 'insufficient_funds', 'balance_limit_exceeded'
    )),
    CHECK (operation_id IS NULL OR error_code IS NULL)
);
