from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any

import tenseal
import tenseal.sealapi as seal

from common import ckks
from client.config import validate_profile_name

FORMAT_VERSION = 1
KEY_FILE_NAMES = ("params.json", "secret.key", "public.key", "relin.key")
REQUIRED_PARAMS_FIELDS = frozenset(
    {
        "format_version",
        "library",
        "library_version",
        "profile",
        "poly_modulus_degree",
        "coeff_mod_bit_sizes",
        "scale_bits",
        "params_b64",
    }
)


class KeyValidationError(ValueError):
    """Raised when serialized keys or parameters fail structural or cryptographic checks."""


@dataclass
class KeyBundle:
    """In-memory CKKS key material and SEAL context for a single client account."""

    profile: ckks.Profile
    context: Any
    params_b64: str
    secret_key: Any
    public_key: Any
    relin_keys: Any

    def params_metadata(self) -> dict[str, Any]:
        """Build the params.json metadata payload."""
        return {
            "format_version": FORMAT_VERSION,
            "library": "TenSEAL",
            "library_version": tenseal.__version__,
            "profile": self.profile.name,
            "poly_modulus_degree": self.profile.poly_modulus_degree,
            "coeff_mod_bit_sizes": list(self.profile.coeff_mod_bit_sizes),
            "scale_bits": self.profile.scale_bits,
            "params_b64": self.params_b64,
        }

    def public_payload(self) -> dict[str, str]:
        """Return only public artifacts safe to send to the server (never includes secret_key)."""
        return {
            "params": self.params_b64,
            "public_key": ckks.b64encode(ckks.to_bytes(self.public_key)),
            "relin_key": ckks.b64encode(ckks.to_bytes(self.relin_keys)),
        }

    def to_file_texts(self) -> dict[str, str]:
        """Serialize the four local key files (params.json + raw Base64 key files)."""
        return {
            "params.json": json.dumps(self.params_metadata(), indent=2) + "\n",
            "secret.key": ckks.b64encode(ckks.to_bytes(self.secret_key)),
            "public.key": ckks.b64encode(ckks.to_bytes(self.public_key)),
            "relin.key": ckks.b64encode(ckks.to_bytes(self.relin_keys)),
        }


def generate_key_bundle(profile_name: str) -> KeyBundle:
    """Generate fresh SEAL CKKS secret, public, and relinearization keys for profile_name."""
    validate_profile_name(profile_name)
    profile = ckks.load_profiles()[profile_name]
    context = ckks.seal_context(profile_name)
    keygen = seal.KeyGenerator(context)
    secret_key = keygen.secret_key()
    public_key = seal.PublicKey()
    keygen.create_public_key(public_key)
    relin_keys = seal.RelinKeys()
    keygen.create_relin_keys(relin_keys)
    params_b64 = ckks.b64encode(ckks.to_bytes(ckks.encryption_parameters(profile)))
    return KeyBundle(
        profile=profile,
        context=context,
        params_b64=params_b64,
        secret_key=secret_key,
        public_key=public_key,
        relin_keys=relin_keys,
    )


def _parse_params_metadata(params_text: str) -> tuple[dict[str, Any], ckks.Profile]:
    try:
        meta = json.loads(params_text)
    except (json.JSONDecodeError, TypeError) as exc:
        raise KeyValidationError("params.json bukan JSON yang valid") from exc

    if not isinstance(meta, dict):
        raise KeyValidationError("params.json harus berupa objek JSON")

    missing = sorted(REQUIRED_PARAMS_FIELDS - set(meta.keys()))
    if missing:
        raise KeyValidationError(f"params.json kekurangan field wajib: {', '.join(missing)}")

    if type(meta["format_version"]) is not int or meta["format_version"] != FORMAT_VERSION:
        raise KeyValidationError(
            f"format_version params.json tidak didukung: {meta['format_version']!r}"
        )

    if meta["library"] != "TenSEAL":
        raise KeyValidationError(f"pustaka params.json tidak didukung: {meta['library']!r}")

    if not isinstance(meta["library_version"], str) or not meta["library_version"].strip():
        raise KeyValidationError("library_version pada params.json tidak valid")

    params_b64 = meta["params_b64"]
    if not isinstance(params_b64, str) or not params_b64.strip():
        raise KeyValidationError("params_b64 pada params.json kosong atau tidak valid")

    try:
        params_bytes = ckks.b64decode(params_b64.strip())
        profile = ckks.match_profile(params_bytes)
    except ckks.InvalidArtifact as exc:
        raise KeyValidationError(f"params_b64 tidak valid atau tidak cocok profil: {exc}") from exc

    if meta["profile"] != profile.name:
        raise KeyValidationError(
            f"metadata profile ({meta['profile']!r}) tidak cocok dengan params_b64 ({profile.name!r})"
        )
    if type(meta["poly_modulus_degree"]) is not int or meta["poly_modulus_degree"] != profile.poly_modulus_degree:
        raise KeyValidationError("metadata poly_modulus_degree tidak cocok dengan params_b64")
    if (
        not isinstance(meta["coeff_mod_bit_sizes"], list)
        or any(type(x) is not int for x in meta["coeff_mod_bit_sizes"])
        or tuple(meta["coeff_mod_bit_sizes"]) != profile.coeff_mod_bit_sizes
    ):
        raise KeyValidationError("metadata coeff_mod_bit_sizes tidak cocok dengan params_b64")
    if type(meta["scale_bits"]) is not int or meta["scale_bits"] != profile.scale_bits:
        raise KeyValidationError("metadata scale_bits tidak cocok dengan params_b64")

    return meta, profile


def _decode_b64_field(text: str, field_name: str) -> bytes:
    if not isinstance(text, str) or not text.strip():
        raise KeyValidationError(f"berkas {field_name} kosong atau bukan teks")
    try:
        return ckks.b64decode(text.strip())
    except ckks.InvalidArtifact as exc:
        raise KeyValidationError(f"Base64 pada {field_name} tidak valid: {exc}") from exc


def verify_key_pair_consistency(bundle: KeyBundle) -> None:
    """Verify cryptographically that pk, sk, and rk belong to the same key pair."""
    encoder = seal.CKKSEncoder(bundle.context)
    encryptor = seal.Encryptor(bundle.context, bundle.public_key)
    decryptor = seal.Decryptor(bundle.context, bundle.secret_key)
    evaluator = seal.Evaluator(bundle.context)

    # Check pk <-> sk via vector encrypt/decrypt
    probe = [1.25, -3.5, 42.0]
    try:
        plain = seal.Plaintext()
        encoder.encode(probe, bundle.profile.scale, plain)
        ct = seal.Ciphertext()
        encryptor.encrypt(plain, ct)
        dec_plain = seal.Plaintext()
        decryptor.decrypt(ct, dec_plain)
        decoded = encoder.decode_double(dec_plain)[: len(probe)]
    except (ValueError, RuntimeError) as exc:
        raise KeyValidationError("gagal menguji konsistensi public.key dan secret.key") from exc

    if len(decoded) < len(probe) or any(
        not math.isfinite(got) or abs(got - exp) > 0.01 for got, exp in zip(decoded, probe)
    ):
        raise KeyValidationError("secret.key tidak cocok dengan public.key")

    # Check rk <-> sk via ciphertext multiplication + relinearization + rescale
    try:
        pt_a = seal.Plaintext()
        pt_b = seal.Plaintext()
        encoder.encode(2.0, bundle.profile.scale, pt_a)
        encoder.encode(3.5, bundle.profile.scale, pt_b)
        ct_a = seal.Ciphertext()
        ct_b = seal.Ciphertext()
        encryptor.encrypt(pt_a, ct_a)
        encryptor.encrypt(pt_b, ct_b)

        prod = seal.Ciphertext()
        evaluator.multiply(ct_a, ct_b, prod)
        evaluator.relinearize_inplace(prod, bundle.relin_keys)
        evaluator.rescale_to_next_inplace(prod)

        prod_plain = seal.Plaintext()
        decryptor.decrypt(prod, prod_plain)
        val = float(encoder.decode_double(prod_plain)[0])
    except (ValueError, RuntimeError) as exc:
        raise KeyValidationError("gagal menguji relin.key terhadap secret.key") from exc

    if not math.isfinite(val) or abs(val - 7.0) > 0.05:
        raise KeyValidationError(
            "relin.key tidak cocok dengan pasangan kunci (secret.key/public.key)"
        )


def load_and_validate_bundle(
    *,
    params_text: str,
    secret_key_b64: str,
    public_key_b64: str,
    relin_key_b64: str,
    expected_profile: str | None = None,
    verify_crypto: bool = True,
) -> KeyBundle:
    """Parse, structurally validate, and optionally cryptographically verify a 4-file key bundle."""
    meta, profile = _parse_params_metadata(params_text)
    if expected_profile is not None and profile.name != expected_profile:
        raise KeyValidationError(
            f"profil kunci ({profile.name}) tidak cocok dengan profil akun ({expected_profile})"
        )

    context = ckks.seal_context(profile.name)
    sk_bytes = _decode_b64_field(secret_key_b64, "secret.key")
    pk_bytes = _decode_b64_field(public_key_b64, "public.key")
    rk_bytes = _decode_b64_field(relin_key_b64, "relin.key")

    try:
        secret_key = ckks.load_secret_key(context, sk_bytes)
    except ckks.InvalidArtifact as exc:
        raise KeyValidationError(f"secret.key rusak atau tidak cocok konteks: {exc}") from exc

    try:
        public_key = ckks.load_public_key(context, pk_bytes)
    except ckks.InvalidArtifact as exc:
        raise KeyValidationError(f"public.key rusak atau tidak cocok konteks: {exc}") from exc

    try:
        relin_keys = ckks.load_relin_keys(context, rk_bytes)
    except ckks.InvalidArtifact as exc:
        raise KeyValidationError(f"relin.key rusak atau kosong: {exc}") from exc

    bundle = KeyBundle(
        profile=profile,
        context=context,
        params_b64=meta["params_b64"].strip(),
        secret_key=secret_key,
        public_key=public_key,
        relin_keys=relin_keys,
    )
    if verify_crypto:
        verify_key_pair_consistency(bundle)
    return bundle


class CKKSCipher:
    """Stateless CKKS encoding/encryption and decryption/decoding helpers using KeyBundle."""

    @staticmethod
    def encrypt_scalar(bundle: KeyBundle, value: float) -> str:
        scalar = float(value)
        if not math.isfinite(scalar):
            raise ValueError("nilai skalar untuk enkripsi harus berupa angka finite")
        encoder = seal.CKKSEncoder(bundle.context)
        encryptor = seal.Encryptor(bundle.context, bundle.public_key)
        plain = seal.Plaintext()
        encoder.encode(scalar, bundle.profile.scale, plain)
        ct = seal.Ciphertext()
        encryptor.encrypt(plain, ct)
        return ckks.b64encode(ckks.to_bytes(ct))

    @staticmethod
    def encrypt_vector(bundle: KeyBundle, values: list[float]) -> str:
        if not values or len(values) > bundle.profile.slot_count:
            raise ValueError(
                f"panjang vektor harus 1..{bundle.profile.slot_count} slot"
            )
        floats = [float(v) for v in values]
        if any(not math.isfinite(v) for v in floats):
            raise ValueError("seluruh elemen vektor untuk enkripsi harus finite")
        encoder = seal.CKKSEncoder(bundle.context)
        encryptor = seal.Encryptor(bundle.context, bundle.public_key)
        plain = seal.Plaintext()
        encoder.encode(floats, bundle.profile.scale, plain)
        ct = seal.Ciphertext()
        encryptor.encrypt(plain, ct)
        return ckks.b64encode(ckks.to_bytes(ct))

    @staticmethod
    def decrypt_slots(bundle: KeyBundle, ct_b64: str) -> list[float]:
        raw = ckks.b64decode(ct_b64.strip())
        ct = ckks.load_ciphertext(bundle.context, raw)
        encoder = seal.CKKSEncoder(bundle.context)
        decryptor = seal.Decryptor(bundle.context, bundle.secret_key)
        plain = seal.Plaintext()
        decryptor.decrypt(ct, plain)
        return [float(x) for x in encoder.decode_double(plain)]

    @staticmethod
    def decrypt_scalar(bundle: KeyBundle, ct_b64: str) -> float:
        return float(CKKSCipher.decrypt_slots(bundle, ct_b64)[0])

    @staticmethod
    def recover_metadata(
        bundle: KeyBundle,
        metadata_ct_b64: str,
        catalog: dict[str, Any],
        tolerance: float = 0.01,
    ) -> dict[str, Any]:
        """Decrypt metadata_ct slots [product_num_id, quantity, discount_num_id] and resolve IDs."""
        warnings: list[str] = []
        raw_slots = CKKSCipher.decrypt_slots(bundle, metadata_ct_b64)[:3]
        if len(raw_slots) < 3:
            return {
                "recovery_ok": False,
                "warnings": ["jumlah slot metadata hasil dekripsi kurang dari 3"],
                "raw_slots": raw_slots,
                "product_numeric_id": None,
                "product_id": None,
                "product_name": None,
                "quantity": None,
                "quantity_rounded": None,
                "discount_numeric_id": None,
                "discount_code": None,
            }

        products_by_num = {
            int(p["numeric_id"]): p for p in catalog.get("products", [])
        }
        discounts_by_num = {
            int(d["numeric_id"]): d for d in catalog.get("discounts", [])
        }

        raw_prod, raw_qty, raw_disc = raw_slots[0], raw_slots[1], raw_slots[2]

        # Slot 0: product numeric_id
        prod_num: int | None = None
        prod_obj: dict[str, Any] | None = None
        if not math.isfinite(raw_prod):
            warnings.append("slot 0 (produk) bernilai non-finite")
        else:
            candidate_prod = round(raw_prod)
            prod_diff = abs(raw_prod - candidate_prod)
            if prod_diff > tolerance:
                warnings.append(
                    f"ID produk melewati toleransi {tolerance} (mentah={raw_prod}, selisih={prod_diff:.6g})"
                )
            else:
                prod_num = int(candidate_prod)
                prod_obj = products_by_num.get(prod_num)
                if prod_obj is None:
                    warnings.append(
                        f"numeric_id produk {prod_num} tidak ditemukan di katalog"
                    )

        # Slot 1: quantity
        qty_rounded: int | None = None
        if not math.isfinite(raw_qty) or raw_qty <= 0:
            warnings.append(
                f"slot 1 (kuantitas) tidak valid: {raw_qty}"
            )
        else:
            nearest_qty = round(raw_qty)
            if abs(raw_qty - nearest_qty) <= tolerance:
                qty_rounded = int(nearest_qty)

        # Slot 2: discount numeric_id (0 = no discount)
        disc_num: int | None = None
        disc_obj: dict[str, Any] | None = None
        if not math.isfinite(raw_disc):
            warnings.append("slot 2 (diskon) bernilai non-finite")
        else:
            candidate_disc = round(raw_disc)
            disc_diff = abs(raw_disc - candidate_disc)
            if disc_diff > tolerance:
                warnings.append(
                    f"ID diskon melewati toleransi {tolerance} (mentah={raw_disc}, selisih={disc_diff:.6g})"
                )
            else:
                disc_num = int(candidate_disc)
                if disc_num != 0:
                    disc_obj = discounts_by_num.get(disc_num)
                    if disc_obj is None:
                        warnings.append(
                            f"numeric_id diskon {disc_num} tidak ditemukan di katalog"
                        )

        return {
            "recovery_ok": len(warnings) == 0,
            "warnings": warnings,
            "raw_slots": raw_slots,
            "product_numeric_id": prod_num,
            "product_id": prod_obj["product_id"] if prod_obj else None,
            "product_name": prod_obj["name"] if prod_obj else None,
            "quantity": raw_qty,
            "quantity_rounded": qty_rounded,
            "discount_numeric_id": disc_num,
            "discount_code": disc_obj["code"] if disc_obj else None,
        }
