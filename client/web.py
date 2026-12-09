from __future__ import annotations

import io
import threading
import zipfile
import zlib
from contextlib import asynccontextmanager
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlparse

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictFloat, StrictInt, StrictStr
from starlette.middleware.trustedhost import TrustedHostMiddleware

from client.api_client import ApiClientError, ServerConnectionError
from client.config import ClientConfig, ClientConfigError
from client.crypto import KEY_FILE_NAMES, KeyValidationError
from client.keystore import AccountNotFoundError, KeyConflictError, KeyStoreError
from client.service import ClientService, ClientServiceError, ClientValidationError
from common import ckks

STATIC_DIR = Path(__file__).resolve().parent / "static"
MAX_LOCAL_BODY_BYTES = 32 * 1024 * 1024
MAX_ZIP_EXTRACT_BYTES = 64 * 1024 * 1024
ALLOWED_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
ALLOWED_DOWNLOAD_TARGETS = frozenset({*KEY_FILE_NAMES, "keys.zip"})
MUTATING_METHODS = frozenset({"POST", "PUT", "DELETE"})

Number = StrictInt | StrictFloat


class StrictBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class UseAccountRequest(StrictBody):
    user_id: StrictStr


class KeygenRequest(StrictBody):
    user_id: StrictStr
    profile: StrictStr | None = None
    overwrite: StrictBool = False
    set_active: StrictBool = True


class UserOnlyRequest(StrictBody):
    user_id: StrictStr


class ExportKeysRequest(StrictBody):
    user_id: StrictStr
    include_secret: StrictBool = False


class DownloadKeysRequest(StrictBody):
    user_id: StrictStr
    target: StrictStr
    confirm_secret: StrictBool = False


class ImportKeysRequest(StrictBody):
    user_id: StrictStr
    overwrite: StrictBool = False
    set_active: StrictBool = True
    texts: dict[StrictStr, StrictStr] | None = None
    zip_b64: StrictStr | None = None


class ActivateLocalRequest(StrictBody):
    user_id: StrictStr | None = None
    profile: StrictStr | None = None


class TopupLocalRequest(StrictBody):
    amount: Number
    user_id: StrictStr | None = None


class TransactLocalRequest(StrictBody):
    product_id: StrictStr
    quantity: Number
    discount_code: StrictStr | None = None
    user_id: StrictStr | None = None


class InspectDecryptRequest(StrictBody):
    user_id: StrictStr
    ct_b64: StrictStr = Field(min_length=1)
    slots: StrictInt = 3


def _is_valid_loopback_origin(origin: str, request_port: int | None) -> bool:
    try:
        parsed = urlparse(origin)
        hostname = parsed.hostname
        origin_port = parsed.port if parsed.port is not None else 80
    except ValueError:
        return False
    if parsed.scheme != "http":
        return False
    if hostname not in ALLOWED_LOOPBACK_HOSTS:
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    if parsed.path not in ("", "/") or parsed.params or parsed.query or parsed.fragment:
        return False
    expected_port = request_port if request_port is not None else 80
    return origin_port == expected_port


# Extract and strictly validate the 4 key files from a Base64-encoded ZIP archive.
def _extract_zip_key_texts(zip_b64: str) -> dict[str, str]:
    raw_zip = ckks.b64decode(zip_b64.strip())
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw_zip), "r")
    except zipfile.BadZipFile as exc:
        raise ClientValidationError("berkas ZIP tidak valid atau rusak") from exc

    extracted: dict[str, str] = {}
    parent_folder: str | None = None
    total_bytes = 0

    with zf:
        for info in zf.infolist():
            raw_name = info.filename
            if "\\" in raw_name or raw_name.startswith("/"):
                raise ClientValidationError("arsip ZIP mengandung jalur tidak aman")
            parts = PurePosixPath(raw_name).parts
            if not parts or ".." in parts or ":" in parts[0]:
                raise ClientValidationError("arsip ZIP mengandung jalur tidak aman")
            if parts[0] == "__MACOSX":
                continue

            # Reject Unix symlinks inside archives
            unix_mode = (info.external_attr >> 16) & 0o170000
            if unix_mode == 0o120000:
                raise ClientValidationError("arsip ZIP tidak boleh berisi symbolic link")

            if info.is_dir():
                continue

            if info.file_size > MAX_ZIP_EXTRACT_BYTES:
                raise ClientValidationError("ukuran ekstrak arsip ZIP melebihi batas 64 MiB")

            basename = parts[-1]
            if basename not in KEY_FILE_NAMES:
                continue
            if len(parts) > 2:
                raise ClientValidationError("struktur subfolder arsip ZIP terlalu dalam")

            folder = parts[0] if len(parts) == 2 else ""
            if parent_folder is None:
                parent_folder = folder
            elif parent_folder != folder:
                raise ClientValidationError("berkas kunci di arsip ZIP tidak berada dalam satu folder")

            if basename in extracted:
                raise ClientValidationError(f"berkas kunci duplikat di arsip ZIP: {basename}")

            chunks: list[bytes] = []
            try:
                with zf.open(info, "r") as member:
                    while True:
                        chunk = member.read(65536)
                        if not chunk:
                            break
                        total_bytes += len(chunk)
                        if total_bytes > MAX_ZIP_EXTRACT_BYTES:
                            raise ClientValidationError("ukuran ekstrak arsip ZIP melebihi batas 64 MiB")
                        chunks.append(chunk)
            except (zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, NotImplementedError) as exc:
                raise ClientValidationError(
                    "berkas di dalam arsip ZIP rusak, terenkripsi, atau kompresinya tidak didukung"
                ) from exc

            try:
                extracted[basename] = b"".join(chunks).decode("utf-8")
            except UnicodeDecodeError as exc:
                raise ClientValidationError(f"berkas {basename} di arsip ZIP bukan UTF-8 valid") from exc

    missing = [name for name in KEY_FILE_NAMES if name not in extracted]
    if missing:
        raise ClientValidationError(f"arsip ZIP kekurangan berkas kunci: {', '.join(missing)}")
    return extracted


def _plain_profiles_dict() -> dict[str, dict[str, Any]]:
    return {
        p.name: {
            "poly_modulus_degree": p.poly_modulus_degree,
            "coeff_mod_bit_sizes": list(p.coeff_mod_bit_sizes),
            "scale_bits": p.scale_bits,
            "slot_count": p.slot_count,
        }
        for p in ckks.load_profiles().values()
    }


# Build the local FastAPI application serving the offline web GUI and /local/* API.
def create_client_app(
    config: ClientConfig | None = None,
    *,
    service: ClientService | None = None,
) -> FastAPI:
    resolved_config = config or (service.config if service is not None else ClientConfig.from_env())
    resolved_service = service or ClientService(resolved_config)
    svc_lock = threading.Lock()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            yield
        finally:
            resolved_service.close()

    app = FastAPI(title="Klien GUI Toko Daring FHE CKKS", version="1.0.0", lifespan=lifespan)

    @app.middleware("http")
    async def local_security_middleware(request: Request, call_next):
        is_local_api = request.url.path.startswith("/local/")
        if is_local_api and request.method in MUTATING_METHODS:
            origin = request.headers.get("origin")
            if origin is not None and not _is_valid_loopback_origin(origin, request.url.port):
                return JSONResponse(
                    {"error": "origin tidak diizinkan"},
                    status_code=403,
                    headers={"Cache-Control": "no-store"},
                )

            content_length = request.headers.get("content-length")
            if content_length is not None:
                if not content_length.isdigit():
                    return JSONResponse(
                        {"error": "header Content-Length tidak valid"},
                        status_code=400,
                        headers={"Cache-Control": "no-store"},
                    )
                if int(content_length) > MAX_LOCAL_BODY_BYTES:
                    return JSONResponse(
                        {"error": "ukuran permintaan melebihi batas maksimum 32 MiB"},
                        status_code=413,
                        headers={"Cache-Control": "no-store"},
                    )
            else:
                body = await request.body()
                if len(body) > MAX_LOCAL_BODY_BYTES:
                    return JSONResponse(
                        {"error": "ukuran permintaan melebihi batas maksimum 32 MiB"},
                        status_code=413,
                        headers={"Cache-Control": "no-store"},
                    )

        response = await call_next(request)
        if is_local_api:
            response.headers["Cache-Control"] = "no-store"
        elif request.url.path == "/" or request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=["127.0.0.1", "localhost", "[::1]", "::1"],
        www_redirect=False,
    )

    @app.exception_handler(RequestValidationError)
    async def on_validation_error(_request: Request, exc: RequestValidationError):
        # Omit raw user input values so sensitive numbers/keys never echo in errors
        details = [
            {"field": ".".join(str(p) for p in err["loc"]), "type": err["type"]}
            for err in exc.errors()
        ]
        return JSONResponse(
            {"error": "struktur atau tipe permintaan tidak valid", "details": details},
            status_code=400,
        )

    @app.exception_handler(ServerConnectionError)
    async def on_server_connection_error(_request: Request, _exc: ServerConnectionError):
        return JSONResponse({"error": "server tidak dapat dihubungi"}, status_code=503)

    @app.exception_handler(ApiClientError)
    async def on_api_client_error(_request: Request, exc: ApiClientError):
        return JSONResponse(
            {
                "error": exc.user_message,
                "status_code": exc.status_code,
                "details": exc.details,
            },
            status_code=exc.status_code,
        )

    @app.exception_handler(KeyConflictError)
    async def on_key_conflict(_request: Request, exc: KeyConflictError):
        return JSONResponse(
            {"error": str(exc), "code": "key_conflict"},
            status_code=409,
        )

    @app.exception_handler(AccountNotFoundError)
    async def on_account_not_found(_request: Request, exc: AccountNotFoundError):
        return JSONResponse({"error": str(exc)}, status_code=404)

    @app.exception_handler(ClientValidationError)
    @app.exception_handler(ClientConfigError)
    @app.exception_handler(KeyValidationError)
    @app.exception_handler(ckks.InvalidArtifact)
    @app.exception_handler(ClientServiceError)
    @app.exception_handler(KeyStoreError)
    async def on_client_bad_request(_request: Request, exc: Exception):
        return JSONResponse({"error": str(exc)}, status_code=400)

    # --- Static GUI routes ---

    @app.get("/")
    def index():
        return FileResponse(STATIC_DIR / "index.html")

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    # --- Status & catalog ---

    @app.get("/local/status")
    def local_status():
        with svc_lock:
            accounts = resolved_service.list_accounts()
            server_info = None
            server_error = None
            server_reachable = False
            try:
                server_info = resolved_service.get_info()
                server_reachable = True
            except (ServerConnectionError, ApiClientError) as exc:
                server_error = str(exc)

        return {
            "server_url": resolved_config.server_url,
            "server_reachable": server_reachable,
            "server_info": server_info,
            "server_error": server_error,
            "accounts": accounts,
            "profiles": _plain_profiles_dict(),
            "id_tolerance": resolved_config.id_tolerance,
            "negative_threshold": resolved_config.negative_threshold,
        }

    @app.get("/local/catalog")
    def local_catalog():
        with svc_lock:
            return resolved_service.get_catalog()

    # --- Account & key management ---

    @app.get("/local/accounts")
    def local_accounts():
        with svc_lock:
            return resolved_service.list_accounts()

    @app.post("/local/accounts/use")
    def local_use_account(body: UseAccountRequest):
        with svc_lock:
            return resolved_service.use_account(body.user_id)

    @app.post("/local/accounts/delete")
    def local_delete_account(body: UserOnlyRequest):
        with svc_lock:
            return resolved_service.delete_account(body.user_id)

    @app.post("/local/keys/keygen")
    def local_keygen(body: KeygenRequest):
        with svc_lock:
            return resolved_service.keygen(
                body.user_id,
                body.profile,
                overwrite=body.overwrite,
                set_active=body.set_active,
            )

    @app.post("/local/keys/validate")
    def local_validate_keys(body: UserOnlyRequest):
        with svc_lock:
            return resolved_service.validate_keys(body.user_id)

    @app.post("/local/keys/export")
    def local_export_keys(body: ExportKeysRequest):
        with svc_lock:
            return resolved_service.export_keys(
                body.user_id,
                include_secret=body.include_secret,
            )

    @app.post("/local/keys/download")
    def local_download_keys(body: DownloadKeysRequest):
        if body.target not in ALLOWED_DOWNLOAD_TARGETS:
            raise ClientValidationError(
                f"target unduhan tidak valid: {body.target!r}"
            )
        needs_secret = body.target in ("secret.key", "keys.zip")
        if needs_secret and not body.confirm_secret:
            raise ClientValidationError(
                "unduhan secret.key atau keys.zip memerlukan konfirmasi eksplisit (confirm_secret=true)"
            )

        with svc_lock:
            exported = resolved_service.export_keys(
                body.user_id,
                include_secret=needs_secret,
            )

        if body.target == "keys.zip":
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for filename in KEY_FILE_NAMES:
                    zf.writestr(filename, exported["texts"][filename])
            return Response(
                content=buf.getvalue(),
                media_type="application/zip",
                headers={
                    "Content-Disposition": f'attachment; filename="{body.user_id}_keys.zip"',
                    "Cache-Control": "no-store",
                },
            )

        media_type = (
            "application/json; charset=utf-8"
            if body.target == "params.json"
            else "text/plain; charset=utf-8"
        )
        return Response(
            content=exported["texts"][body.target],
            media_type=media_type,
            headers={
                "Content-Disposition": f'attachment; filename="{body.user_id}_{body.target}"',
                "Cache-Control": "no-store",
            },
        )

    @app.post("/local/keys/import")
    def local_import_keys(body: ImportKeysRequest):
        if (body.texts is None) == (body.zip_b64 is None):
            raise ClientValidationError(
                "harus menyediakan tepat satu dari texts atau zip_b64"
            )
        texts = (
            _extract_zip_key_texts(body.zip_b64)
            if body.zip_b64 is not None
            else dict(body.texts or {})
        )
        with svc_lock:
            return resolved_service.import_keys(
                body.user_id,
                texts=texts,
                overwrite=body.overwrite,
                set_active=body.set_active,
            )

    # --- Five shop services ---

    @app.post("/local/activate")
    def local_activate(body: ActivateLocalRequest):
        with svc_lock:
            return resolved_service.activate(
                user_id=body.user_id,
                profile_name=body.profile,
            )

    @app.get("/local/balance")
    def local_balance(user_id: str | None = Query(default=None)):
        with svc_lock:
            return resolved_service.check_balance(user_id=user_id)

    @app.post("/local/topup")
    def local_topup(body: TopupLocalRequest):
        with svc_lock:
            return resolved_service.topup(float(body.amount), user_id=body.user_id)

    @app.post("/local/transact")
    def local_transact(body: TransactLocalRequest):
        with svc_lock:
            return resolved_service.transact(
                body.product_id,
                float(body.quantity),
                discount_code=body.discount_code,
                user_id=body.user_id,
            )

    @app.get("/local/transactions")
    def local_transactions(user_id: str | None = Query(default=None)):
        with svc_lock:
            return resolved_service.get_transactions(user_id=user_id)

    # --- Inspection (raw log & cross-key U03) ---

    @app.post("/local/inspect/decrypt")
    def local_inspect_decrypt(body: InspectDecryptRequest):
        with svc_lock:
            return resolved_service.decrypt_ciphertext_with_account(
                body.user_id,
                body.ct_b64,
                slots=body.slots,
            )

    @app.get("/local/raw-log")
    def local_raw_log(
        user_id: str | None = Query(default=None),
        limit: int | None = Query(default=None, ge=0),
    ):
        with svc_lock:
            entries = resolved_service.read_raw_log(user_id=user_id, limit=limit)
        return {
            "user_id": user_id,
            "count": len(entries),
            "entries": entries,
        }

    @app.get("/local/raw-log/download")
    def local_raw_log_download():
        with svc_lock:
            with resolved_service.keystore.lock():
                content = (
                    resolved_service.raw_log_path.read_text(encoding="utf-8")
                    if resolved_service.raw_log_path.exists()
                    else ""
                )
        return Response(
            content=content,
            media_type="application/x-ndjson; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="raw_decryptions.jsonl"',
                "Cache-Control": "no-store",
            },
        )

    return app
