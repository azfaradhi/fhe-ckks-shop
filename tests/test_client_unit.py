import json
import math
import os
import stat
from pathlib import Path

import httpx
import pytest
import tenseal
import tenseal.sealapi as seal

from common import ckks
from client.api_client import ApiClient, ApiClientError, ServerConnectionError
from client.config import ClientConfig, ClientConfigError, validate_profile_name, validate_user_id
from client.crypto import (
    CKKSCipher,
    KeyValidationError,
    generate_key_bundle,
    load_and_validate_bundle,
)
from client.keystore import AccountNotFoundError, KeyConflictError, KeyStore
from client.service import ClientService, ClientServiceError, ClientValidationError, snippet_b64


SAMPLE_CATALOG = {
    "products": [
        {"product_id": "P001", "numeric_id": 1, "name": "Kopi Arabika 250g", "price": 12500},
        {"product_id": "P004", "numeric_id": 4, "name": "Roti Gandum", "price": 17750.5},
    ],
    "discounts": [
        {"code": "HEMAT10", "numeric_id": 1, "percent": 0.1, "fixed": 0},
        {"code": "KOMBO", "numeric_id": 3, "percent": 0.1, "fixed": 500},
    ],
}


@pytest.mark.parametrize("profile_name", sorted(ckks.load_profiles()))
def test_keygen_roundtrip_and_posix_permissions(tmp_path, profile_name):
    ks = KeyStore(tmp_path)
    bundle = generate_key_bundle(profile_name)
    meta_entry = ks.save_account_keys("alice", bundle, set_active=True)

    assert meta_entry["profile"] == profile_name
    key_dir = tmp_path / "keys" / "alice"
    params_data = json.loads((key_dir / "params.json").read_text(encoding="utf-8"))
    assert params_data["format_version"] == 1
    assert params_data["library"] == "TenSEAL"
    assert params_data["library_version"] == tenseal.__version__
    assert params_data["profile"] == profile_name

    # Public payload must never contain secret_key
    pub = bundle.public_payload()
    assert set(pub.keys()) == {"params", "public_key", "relin_key"}
    secret_text = (key_dir / "secret.key").read_text(encoding="utf-8")
    assert secret_text not in json.dumps(pub)

    if os.name == "posix":
        assert stat.S_IMODE((tmp_path / "keys").stat().st_mode) == 0o700
        assert stat.S_IMODE(key_dir.stat().st_mode) == 0o700
        for fname in ("params.json", "secret.key", "public.key", "relin.key"):
            assert stat.S_IMODE((key_dir / fname).stat().st_mode) == 0o600

    loaded = ks.load_account_bundle("alice", verify_crypto=True)
    assert loaded.profile.name == profile_name


def test_import_validation_rejects_corrupted_or_mismatched_keys():
    bundle = generate_key_bundle("A")
    other = generate_key_bundle("A")
    texts = bundle.to_file_texts()
    other_texts = other.to_file_texts()

    # Broken Base64
    with pytest.raises(KeyValidationError):
        load_and_validate_bundle(
            params_text=texts["params.json"],
            secret_key_b64="not-valid-base64!!!",
            public_key_b64=texts["public.key"],
            relin_key_b64=texts["relin.key"],
        )

    # Bad SEAL binary header (length mismatch)
    bad_raw = ckks.b64decode(texts["secret.key"])[:-4]
    with pytest.raises(KeyValidationError):
        load_and_validate_bundle(
            params_text=texts["params.json"],
            secret_key_b64=ckks.b64encode(bad_raw),
            public_key_b64=texts["public.key"],
            relin_key_b64=texts["relin.key"],
        )

    # Tampered params.json metadata that mismatches params_b64
    tampered_meta = json.loads(texts["params.json"])
    tampered_meta["poly_modulus_degree"] = 16384
    with pytest.raises(KeyValidationError):
        load_and_validate_bundle(
            params_text=json.dumps(tampered_meta),
            secret_key_b64=texts["secret.key"],
            public_key_b64=texts["public.key"],
            relin_key_b64=texts["relin.key"],
        )

    # Profile mismatch
    with pytest.raises(KeyValidationError):
        load_and_validate_bundle(
            params_text=texts["params.json"],
            secret_key_b64=texts["secret.key"],
            public_key_b64=texts["public.key"],
            relin_key_b64=texts["relin.key"],
            expected_profile="B",
        )

    # Empty RelinKeys (no key for degree 2)
    empty_rk_b64 = ckks.b64encode(ckks.to_bytes(seal.RelinKeys()))
    with pytest.raises(KeyValidationError):
        load_and_validate_bundle(
            params_text=texts["params.json"],
            secret_key_b64=texts["secret.key"],
            public_key_b64=texts["public.key"],
            relin_key_b64=empty_rk_b64,
        )

    # Mismatched secret.key vs public.key
    with pytest.raises(KeyValidationError, match="secret.key tidak cocok dengan public.key"):
        load_and_validate_bundle(
            params_text=texts["params.json"],
            secret_key_b64=other_texts["secret.key"],
            public_key_b64=texts["public.key"],
            relin_key_b64=texts["relin.key"],
            verify_crypto=True,
        )

    # Foreign relin.key from another keypair
    with pytest.raises(KeyValidationError, match="relin.key tidak cocok"):
        load_and_validate_bundle(
            params_text=texts["params.json"],
            secret_key_b64=texts["secret.key"],
            public_key_b64=texts["public.key"],
            relin_key_b64=other_texts["relin.key"],
            verify_crypto=True,
        )


def test_keystore_accounts_overwrite_backup_and_safe_export(tmp_path):
    ks = KeyStore(tmp_path)
    b_alice = generate_key_bundle("A")
    b_bob = generate_key_bundle("B")

    ks.save_account_keys("alice", b_alice, set_active=True)
    ks.save_account_keys("bob", b_bob, set_active=False)

    # Persistence across fresh KeyStore instance
    ks2 = KeyStore(tmp_path)
    assert ks2.get_active_user_id() == "alice"
    listed = ks2.list_accounts()
    assert listed["active_user_id"] == "alice"
    assert [a["user_id"] for a in listed["accounts"]] == ["alice", "bob"]

    ks2.set_active_account("bob")
    assert KeyStore(tmp_path).get_active_user_id() == "bob"

    # Reject overwrite without flag
    with pytest.raises(KeyConflictError):
        ks2.save_account_keys("alice", generate_key_bundle("A"), overwrite=False)

    # Allow overwrite and create backup directory
    overwritten = ks2.save_account_keys("alice", generate_key_bundle("A"), overwrite=True)
    assert "backup_dir" in overwritten
    assert Path(overwritten["backup_dir"]).is_dir()

    # Export without secret in return payload
    export_dir = tmp_path / "exported_alice"
    exported = ks2.export_keys("alice", dest_dir=export_dir, include_secret=False)
    assert exported["secret_included"] is False
    assert "secret.key" not in exported["texts"]
    if os.name == "posix":
        assert stat.S_IMODE((export_dir / "secret.key").stat().st_mode) == 0o600

    # Import via texts dict
    exported_with_secret = ks2.export_keys("alice", include_secret=True)
    assert "secret.key" in exported_with_secret["texts"]
    imported = ks2.import_keys("alice_copy", texts=exported_with_secret["texts"])
    assert imported["profile"] == "A"

    # No leftover .tmp files
    assert not list(tmp_path.rglob("*.tmp"))

    with pytest.raises(AccountNotFoundError):
        ks2.load_account_bundle("unknown_user")


def test_snippet_and_metadata_recovery_edges():
    assert snippet_b64("short_ct") == "short_ct"
    long_ct = "A" * 50
    assert snippet_b64(long_ct, head=8, tail=6) == "AAAAAAAA...AAAAAA"

    bundle = generate_key_bundle("A")

    # Valid product + fractional quantity + discount
    ct_ok = CKKSCipher.encrypt_vector(bundle, [4.0, 1.5, 3.0])
    rec_ok = CKKSCipher.recover_metadata(bundle, ct_ok, SAMPLE_CATALOG, tolerance=0.01)
    assert rec_ok["recovery_ok"] is True
    assert rec_ok["product_id"] == "P004"
    assert rec_ok["discount_code"] == "KOMBO"
    assert abs(rec_ok["quantity"] - 1.5) < 1e-4

    # Valid without discount (slot 2 == 0)
    ct_nodisc = CKKSCipher.encrypt_vector(bundle, [1.0, 2.0, 0.0])
    rec_nodisc = CKKSCipher.recover_metadata(bundle, ct_nodisc, SAMPLE_CATALOG, tolerance=0.01)
    assert rec_nodisc["recovery_ok"] is True
    assert rec_nodisc["product_id"] == "P001"
    assert rec_nodisc["discount_code"] is None
    assert rec_nodisc["quantity_rounded"] == 2

    # Out-of-tolerance ID and non-positive quantity trigger warnings without crashing
    ct_bad = CKKSCipher.encrypt_vector(bundle, [1.25, -2.0, 99.0])
    rec_bad = CKKSCipher.recover_metadata(bundle, ct_bad, SAMPLE_CATALOG, tolerance=0.01)
    assert rec_bad["recovery_ok"] is False
    assert len(rec_bad["warnings"]) == 3


def test_service_validations_negative_threshold_and_partial_history(tmp_path):
    bundle = generate_key_bundle("A")
    zero_noise_ct = CKKSCipher.encrypt_scalar(bundle, -1e-9)
    neg_ct = CKKSCipher.encrypt_scalar(bundle, -500.0)
    valid_bill_ct = CKKSCipher.encrypt_scalar(bundle, 22000.0)
    valid_meta_ct = CKKSCipher.encrypt_vector(bundle, [1.0, 2.0, 3.0])

    balance_calls = {"n": 0}
    catalog_calls = {"n": 0}
    tx_rows = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/catalog":
            catalog_calls["n"] += 1
            return httpx.Response(200, json=SAMPLE_CATALOG)
        if request.url.path == "/api/balance":
            balance_calls["n"] += 1
            ct = zero_noise_ct if balance_calls["n"] == 1 else neg_ct
            return httpx.Response(200, json={"user_id": "alice", "balance_ct": ct})
        if request.url.path == "/api/transactions":
            return httpx.Response(200, json={"user_id": "alice", "transactions": tx_rows})
        return httpx.Response(404, json={"error": "not found"})

    cfg = ClientConfig(server_url="http://mock.local", data_dir=tmp_path)
    api = ApiClient(cfg, transport=httpx.MockTransport(handler))
    ks = KeyStore(tmp_path)
    ks.save_account_keys("alice", bundle, activated=True, set_active=True)

    with ClientService(cfg, keystore=ks, api_client=api) as svc:
        # Activate rejects mismatched profile before calling server
        with pytest.raises(ClientServiceError, match="tidak cocok"):
            svc.activate(user_id="alice", profile_name="B")

        # Pre-encryption validation on topup / transact
        for bad_val in (0, -10, float("nan"), float("inf")):
            with pytest.raises(ClientValidationError):
                svc.topup(bad_val, user_id="alice")
            with pytest.raises(ClientValidationError):
                svc.transact("P001", bad_val, user_id="alice")

        with pytest.raises(ClientValidationError):
            svc.transact("UNKNOWN", 1.0, user_id="alice")
        with pytest.raises(ClientValidationError):
            svc.transact("P001", 1.0, discount_code="NOPE", user_id="alice")

        # Zero-noise (-1e-9) is NOT flagged negative; -500.0 IS flagged negative
        b1 = svc.check_balance("alice")
        assert b1["balance"]["is_negative"] is False
        b2 = svc.check_balance("alice")
        assert b2["balance"]["is_negative"] is True

        # Empty transaction history should skip catalog fetch
        catalog_before = catalog_calls["n"]
        empty_hist = svc.get_transactions("alice")
        assert empty_hist["count"] == 0
        assert empty_hist["transactions"] == []
        assert catalog_calls["n"] == catalog_before

        # Partial history failure: 1 good item + 1 corrupted metadata item
        tx_rows.extend(
            [
                {
                    "transaction_id": "tx1",
                    "created_at": "2026-12-03T00:00:00Z",
                    "bill_ct": valid_bill_ct,
                    "metadata_ct": valid_meta_ct,
                },
                {
                    "transaction_id": "tx2",
                    "created_at": "2026-12-03T00:01:00Z",
                    "bill_ct": valid_bill_ct,
                    "metadata_ct": "corrupted-base64!!!",
                },
            ]
        )
        hist = svc.get_transactions("alice")
        assert hist["count"] == 2
        assert hist["transactions"][0]["metadata"]["recovery_ok"] is True
        assert hist["transactions"][0]["metadata"]["product_id"] == "P001"
        assert hist["transactions"][1]["metadata"]["recovery_ok"] is False
        assert hist["transactions"][1]["bill"]["ok"] is True

        # Raw decryptions log preserves unrounded floats and has 0o600 on POSIX
        raw_entries = svc.read_raw_log(user_id="alice")
        assert len(raw_entries) >= 2
        assert math.isclose(raw_entries[0]["raw_value"], -1e-9, abs_tol=1e-5)
        if os.name == "posix":
            assert stat.S_IMODE(svc.raw_log_path.stat().st_mode) == 0o600


def test_api_client_error_mapping_and_config_validation():
    with pytest.raises(ClientConfigError):
        validate_user_id("bad user!")
    with pytest.raises(ClientConfigError):
        validate_profile_name("Z")

    def make_client(status_code=None, exc=None):
        def handler(request: httpx.Request) -> httpx.Response:
            if exc is not None:
                raise exc
            return httpx.Response(
                status_code,
                json={"error": f"detail {status_code}", "details": [{"field": "x", "type": "err"}]},
            )

        cfg = ClientConfig(server_url="http://mock.local")
        return ApiClient(cfg, transport=httpx.MockTransport(handler))

    for code, snippet in (
        (400, "ditolak server (400)"),
        (404, "belum aktif di server (404)"),
        (409, "sudah aktif di server (409)"),
        (500, "kesalahan internal di server (500)"),
    ):
        with make_client(status_code=code) as api:
            with pytest.raises(ApiClientError) as err:
                api.get_info()
            assert err.value.status_code == code
            assert snippet in err.value.user_message

    with make_client(exc=httpx.ConnectError("refused")) as api:
        with pytest.raises(ServerConnectionError, match="server tidak dapat dihubungi"):
            api.get_info()


def test_web_config_loopback_and_port_validation(monkeypatch):
    default_cfg = ClientConfig()
    assert default_cfg.web_host == "127.0.0.1"
    assert default_cfg.web_port == 8001

    for ok_host in ("127.0.0.1", "localhost", "::1"):
        cfg = ClientConfig(web_host=ok_host, web_port=8080)
        assert cfg.web_host == ok_host
        assert cfg.web_port == 8080

    for bad_host in ("0.0.0.0", "192.168.1.10", "example.com", "", "   "):
        with pytest.raises(ClientConfigError):
            ClientConfig(web_host=bad_host)

    for bad_port in (0, -1, 65536, True, "8001"):
        with pytest.raises(ClientConfigError):
            ClientConfig(web_port=bad_port)  # type: ignore[arg-type]

    monkeypatch.setenv("CLIENT_WEB_HOST", "localhost")
    monkeypatch.setenv("CLIENT_WEB_PORT", "9123")
    env_cfg = ClientConfig.from_env()
    assert env_cfg.web_host == "localhost"
    assert env_cfg.web_port == 9123

    monkeypatch.setenv("CLIENT_WEB_HOST", "0.0.0.0")
    with pytest.raises(ClientConfigError):
        ClientConfig.from_env()

    monkeypatch.setenv("CLIENT_WEB_HOST", "127.0.0.1")
    monkeypatch.setenv("CLIENT_WEB_PORT", "not-an-int")
    with pytest.raises(ClientConfigError):
        ClientConfig.from_env()


def test_cli_validate_keys_raw_log_ct_file_and_arg_errors(tmp_path, capsys):
    from client.cli import main

    rc = main(["--data-dir", str(tmp_path), "keygen", "--user", "alice", "--profile", "A"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True

    rc = main(["--data-dir", str(tmp_path), "validate-keys", "--user", "alice"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["data"]["valid"] is True

    ks = KeyStore(tmp_path)
    bundle = ks.load_account_bundle("alice")
    ct_file = tmp_path / "sample.ct"
    ct_file.write_text(CKKSCipher.encrypt_scalar(bundle, 42.5), encoding="utf-8")

    rc = main(
        [
            "--data-dir",
            str(tmp_path),
            "decrypt-ct",
            "--user",
            "alice",
            "--ct-file",
            str(ct_file),
            "--slots",
            "2",
        ]
    )
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["data"]["decrypted"] is True
    assert abs(out["data"]["scalar"] - 42.5) < 0.01

    rc = main(["--data-dir", str(tmp_path), "raw-log", "--user", "alice", "--limit", "1"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["data"]["count"] == 1
    assert out["data"]["entries"][0]["operation"] == "inspect"

    rc = main(["--data-dir", str(tmp_path), "keygen"])
    assert rc == 2
    err = json.loads(capsys.readouterr().out)
    assert err["ok"] is False
    assert err["code"] == "CLI_ARGUMENT_ERROR"
