import os
import sqlite3
import uuid
from typing import Annotated, Optional

import tenseal
from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictStr

from common import ckks
from server.db import Database
from server.evaluator import Evaluator

FORMAT_VERSION = 1
MAX_BODY_BYTES = 32 * 1024 * 1024
USER_ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"

UserId = Annotated[StrictStr, Field(pattern=USER_ID_PATTERN)]
Blob = Annotated[StrictStr, Field(min_length=1)]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ActivateRequest(Body):
    user_id: UserId
    params: Blob
    public_key: Blob
    relin_key: Blob
    balance_ct: Blob


class TopupRequest(Body):
    user_id: UserId
    amount_ct: Blob


class TransactRequest(Body):
    user_id: UserId
    product_id: StrictStr
    discount_code: Optional[StrictStr] = None
    quantity_ct: Blob
    metadata_ct: Blob


class BatchItem(Body):
    product_id: StrictStr
    discount_code: Optional[StrictStr] = None


class BatchBillRequest(Body):
    user_id: UserId
    items: Annotated[list[BatchItem], Field(min_length=1)]
    quantity_ct: Blob


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def create_app(db_path=None, catalog_file=None) -> FastAPI:
    db = Database(
        db_path or os.environ.get("SHOP_DB_PATH", ckks.ROOT / "data" / "shop.db"),
        catalog_file or os.environ.get("SHOP_CATALOG_FILE", ckks.ROOT / "config" / "catalog.json"),
    )
    for name in ckks.load_profiles():
        ckks.seal_context(name)

    app = FastAPI(title="Toko Daring FHE CKKS", version="1.0.0")

    @app.middleware("http")
    async def limit_body(request: Request, call_next):
        if request.method == "POST":
            length = request.headers.get("content-length", "")
            if not length.isdigit() or int(length) > MAX_BODY_BYTES:
                return JSONResponse({"error": "ukuran permintaan tidak valid"}, status_code=400)
        return await call_next(request)

    @app.exception_handler(RequestValidationError)
    async def on_validation_error(request, exc):
        details = [{"field": ".".join(str(p) for p in e["loc"]), "type": e["type"]} for e in exc.errors()]
        return JSONResponse({"error": "struktur atau tipe data tidak valid", "details": details}, status_code=400)

    @app.exception_handler(ApiError)
    async def on_api_error(request, exc):
        return JSONResponse({"error": exc.message}, status_code=exc.status)

    @app.exception_handler(ckks.InvalidArtifact)
    async def on_invalid_artifact(request, exc):
        return JSONResponse({"error": str(exc)}, status_code=400)

    def get_account(conn, user_id):
        row = conn.execute("SELECT * FROM accounts WHERE user_id = ?", (user_id,)).fetchone()
        if row is None:
            raise ApiError(404, "akun belum aktif")
        return row

    def get_rule(conn, product_id, discount_code):
        product = conn.execute("SELECT * FROM products WHERE product_id = ?", (product_id,)).fetchone()
        if product is None:
            raise ApiError(400, "produk tidak dikenal")
        if discount_code is None:
            return product["price"], 1.0, 0.0
        rule = conn.execute("SELECT * FROM discounts WHERE code = ?", (discount_code,)).fetchone()
        if rule is None:
            raise ApiError(400, "kode diskon tidak dikenal")
        return product["price"], 1.0 - rule["percent"], float(rule["fixed"])

    def make_evaluator(account):
        profile = ckks.load_profiles().get(account["profile"])
        if profile is None or ckks.match_profile(account["params"]) != profile:
            raise ApiError(500, "profil akun tidak lagi sesuai konfigurasi server")
        context = ckks.seal_context(profile.name)
        return Evaluator(
            profile,
            ckks.load_public_key(context, account["public_key"]),
            ckks.load_relin_keys(context, account["relin_key"]),
        )

    def client_ciphertext(evaluator, text):
        data = ckks.b64decode(text)
        ct = ckks.load_ciphertext(evaluator.context, data)
        ckks.check_fresh_ciphertext(evaluator.context, evaluator.profile, ct)
        return ct, data

    def evaluate(func, *args):
        try:
            return func(*args)
        except (ValueError, RuntimeError) as exc:
            raise ApiError(400, "evaluasi ciphertext ditolak pustaka") from exc

    @app.get("/api/info")
    def info():
        return {
            "library": "TenSEAL",
            "library_version": tenseal.__version__,
            "format_version": FORMAT_VERSION,
            "profiles": {
                p.name: {
                    "poly_modulus_degree": p.poly_modulus_degree,
                    "coeff_mod_bit_sizes": list(p.coeff_mod_bit_sizes),
                    "scale_bits": p.scale_bits,
                    "slot_count": p.slot_count,
                } for p in ckks.load_profiles().values()
            },
        }

    @app.get("/api/catalog")
    def catalog():
        with db.read() as conn:
            return {
                "products": [dict(r) for r in conn.execute("SELECT * FROM products ORDER BY numeric_id")],
                "discounts": [dict(r) for r in conn.execute("SELECT * FROM discounts ORDER BY numeric_id")],
            }

    @app.post("/api/activate", status_code=201)
    def activate(body: ActivateRequest):
        params = ckks.b64decode(body.params)
        profile = ckks.match_profile(params)
        context = ckks.seal_context(profile.name)
        public_key = ckks.b64decode(body.public_key)
        relin_key = ckks.b64decode(body.relin_key)
        ckks.load_public_key(context, public_key)
        ckks.load_relin_keys(context, relin_key)
        balance = ckks.b64decode(body.balance_ct)
        ckks.check_fresh_ciphertext(context, profile, ckks.load_ciphertext(context, balance))
        try:
            with db.write() as conn:
                conn.execute(
                    "INSERT INTO accounts (user_id, format_version, profile, params, public_key, relin_key,"
                    " balance_ct) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (body.user_id, FORMAT_VERSION, profile.name, params, public_key, relin_key, balance))
        except sqlite3.IntegrityError:
            raise ApiError(409, "akun sudah aktif")
        return {"status": "activated", "user_id": body.user_id, "profile": profile.name,
                "balance_ct": ckks.b64encode(balance)}

    @app.get("/api/balance")
    def check_balance(user_id: str = Query(pattern=USER_ID_PATTERN)):
        with db.read() as conn:
            account = get_account(conn, user_id)
        return {"user_id": user_id, "balance_ct": ckks.b64encode(account["balance_ct"])}

    @app.post("/api/topup")
    def topup(body: TopupRequest):
        with db.write() as conn:
            account = get_account(conn, body.user_id)
            evaluator = make_evaluator(account)
            amount, _ = client_ciphertext(evaluator, body.amount_ct)
            balance = ckks.load_ciphertext(evaluator.context, account["balance_ct"])
            new_balance = ckks.to_bytes(evaluate(evaluator.topup, balance, amount))
            conn.execute("UPDATE accounts SET balance_ct = ? WHERE user_id = ?", (new_balance, body.user_id))
        return {"user_id": body.user_id, "balance_ct": ckks.b64encode(new_balance)}

    @app.post("/api/transact", status_code=201)
    def transact(body: TransactRequest):
        transaction_id = uuid.uuid4().hex
        with db.write() as conn:
            account = get_account(conn, body.user_id)
            price, factor, cut = get_rule(conn, body.product_id, body.discount_code)
            evaluator = make_evaluator(account)
            quantity, _ = client_ciphertext(evaluator, body.quantity_ct)
            _, metadata = client_ciphertext(evaluator, body.metadata_ct)
            balance = ckks.load_ciphertext(evaluator.context, account["balance_ct"])
            bill = evaluate(evaluator.bill, quantity, price, factor, cut)
            bill_bytes = ckks.to_bytes(bill)
            new_balance = ckks.to_bytes(evaluate(evaluator.charge, balance, bill))
            conn.execute("UPDATE accounts SET balance_ct = ? WHERE user_id = ?", (new_balance, body.user_id))
            conn.execute(
                "INSERT INTO transactions (transaction_id, user_id, metadata_ct, bill_ct) VALUES (?, ?, ?, ?)",
                (transaction_id, body.user_id, metadata, bill_bytes))
        return {"transaction_id": transaction_id, "bill_ct": ckks.b64encode(bill_bytes),
                "balance_ct": ckks.b64encode(new_balance)}

    @app.get("/api/transactions")
    def get_transactions(user_id: str = Query(pattern=USER_ID_PATTERN)):
        with db.read() as conn:
            get_account(conn, user_id)
            rows = conn.execute(
                "SELECT transaction_id, metadata_ct, bill_ct, created_at FROM transactions"
                " WHERE user_id = ? ORDER BY seq", (user_id,)).fetchall()
        return {"user_id": user_id, "transactions": [
            {"transaction_id": r["transaction_id"], "metadata_ct": ckks.b64encode(r["metadata_ct"]),
             "bill_ct": ckks.b64encode(r["bill_ct"]), "created_at": r["created_at"]} for r in rows]}

    @app.post("/api/batch-bill")
    def batch_bill(body: BatchBillRequest):
        with db.read() as conn:
            account = get_account(conn, body.user_id)
            slot_count = ckks.load_profiles()[account["profile"]].slot_count
            if len(body.items) > slot_count:
                raise ApiError(400, f"batch melebihi kapasitas {slot_count} slot")
            rules = [get_rule(conn, i.product_id, i.discount_code) for i in body.items]
        evaluator = make_evaluator(account)
        quantity, _ = client_ciphertext(evaluator, body.quantity_ct)
        prices, factors, cuts = (list(column) for column in zip(*rules))
        bill = evaluate(evaluator.bill, quantity, prices, factors, cuts)
        return {"user_id": body.user_id, "count": len(rules), "slot_count": slot_count,
                "bill_ct": ckks.b64encode(ckks.to_bytes(bill))}

    return app
