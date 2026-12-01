CREATE TABLE IF NOT EXISTS products (
    product_id TEXT PRIMARY KEY,
    numeric_id INTEGER NOT NULL UNIQUE,
    name       TEXT NOT NULL,
    price      REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS discounts (
    code       TEXT PRIMARY KEY,
    numeric_id INTEGER NOT NULL UNIQUE,
    percent    REAL NOT NULL CHECK (percent >= 0 AND percent <= 1),
    fixed      REAL NOT NULL CHECK (fixed >= 0)
);

CREATE TABLE IF NOT EXISTS accounts (
    user_id        TEXT PRIMARY KEY,
    format_version INTEGER NOT NULL,
    profile        TEXT NOT NULL,
    params         BLOB NOT NULL,
    public_key     BLOB NOT NULL,
    relin_key      BLOB NOT NULL,
    balance_ct     BLOB NOT NULL,
    created_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE IF NOT EXISTS transactions (
    seq            INTEGER PRIMARY KEY AUTOINCREMENT,
    transaction_id TEXT NOT NULL UNIQUE,
    user_id        TEXT NOT NULL REFERENCES accounts(user_id),
    metadata_ct    BLOB NOT NULL,
    bill_ct        BLOB NOT NULL,
    created_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS transactions_by_user ON transactions(user_id, seq);
