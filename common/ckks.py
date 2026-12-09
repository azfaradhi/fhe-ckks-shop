import base64
import binascii
import json
import os
import tempfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import tenseal.sealapi as seal

ROOT = Path(__file__).resolve().parent.parent
PROFILES_FILE = Path(os.environ.get("CKKS_PROFILES_FILE", ROOT / "config" / "ckks_profiles.json"))


class InvalidArtifact(ValueError):
    pass


@dataclass(frozen=True)
class Profile:
    name: str
    poly_modulus_degree: int
    coeff_mod_bit_sizes: tuple
    scale_bits: int

    @property
    def scale(self) -> float:
        return 2.0 ** self.scale_bits

    @property
    def slot_count(self) -> int:
        return self.poly_modulus_degree // 2


@lru_cache(maxsize=None)
def load_profiles() -> dict:
    raw = json.loads(PROFILES_FILE.read_text(encoding="utf-8"))
    return {
        name: Profile(name, p["poly_modulus_degree"], tuple(p["coeff_mod_bit_sizes"]), p["scale_bits"])
        for name, p in raw.items()
    }


def encryption_parameters(profile: Profile):
    params = seal.EncryptionParameters(seal.SCHEME_TYPE.CKKS)
    params.set_poly_modulus_degree(profile.poly_modulus_degree)
    params.set_coeff_modulus(
        seal.CoeffModulus.Create(profile.poly_modulus_degree, list(profile.coeff_mod_bit_sizes))
    )
    return params


@lru_cache(maxsize=None)
def seal_context(profile_name: str):
    profile = load_profiles()[profile_name]
    context = seal.SEALContext(encryption_parameters(profile), True, seal.SEC_LEVEL_TYPE.TC128)
    if not context.parameters_set():
        raise ValueError(f"Profil {profile_name} ditolak SEAL: {context.parameters_error_message()}")
    return context


def level_of(context, obj) -> int:
    return context.get_context_data(obj.parms_id()).chain_index()


def to_bytes(obj) -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "obj.bin")
        obj.save(path)
        with open(path, "rb") as f:
            return f.read()


def _check_header(data: bytes) -> None:
    # byte 8..15 header SEAL = ukuran objek; SEAL tidak menolak byte tambahan
    if len(data) < 16 or int.from_bytes(data[8:16], "little") != len(data):
        raise InvalidArtifact("panjang objek biner tidak sesuai header SEAL")


def _load(obj, data: bytes, context=None):
    _check_header(data)
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "obj.bin")
        with open(path, "wb") as f:
            f.write(data)
        try:
            if context is None:
                obj.load(path)
            else:
                obj.load(context, path)
        except Exception as exc:
            raise InvalidArtifact("objek biner gagal dimuat") from exc
    return obj


def match_profile(params_bytes: bytes) -> Profile:
    params = _load(seal.EncryptionParameters(seal.SCHEME_TYPE.CKKS), params_bytes)
    if params.scheme() != seal.SCHEME_TYPE.CKKS:
        raise InvalidArtifact("skema bukan CKKS")
    primes = [m.value() for m in params.coeff_modulus()]
    for profile in load_profiles().values():
        expected = encryption_parameters(profile)
        if (params.poly_modulus_degree() == profile.poly_modulus_degree
                and primes == [m.value() for m in expected.coeff_modulus()]):
            return profile
    raise InvalidArtifact("parameter tidak cocok dengan profil yang didukung")


def load_public_key(context, data: bytes):
    return _load(seal.PublicKey(), data, context)


def load_secret_key(context, data: bytes):
    return _load(seal.SecretKey(), data, context)


def load_relin_keys(context, data: bytes):
    keys = _load(seal.RelinKeys(), data, context)
    if not keys.has_key(2):
        raise InvalidArtifact("relinearization key kosong")
    return keys


def load_ciphertext(context, data: bytes):
    return _load(seal.Ciphertext(context), data, context)


def check_fresh_ciphertext(context, profile: Profile, ct) -> None:
    if ct.size() != 2 or not ct.is_ntt_form() or ct.is_transparent():
        raise InvalidArtifact("bentuk ciphertext tidak sesuai")
    if ct.parms_id() != context.first_parms_id():
        raise InvalidArtifact("ciphertext masukan harus berada di level teratas")
    if ct.scale != profile.scale:
        raise InvalidArtifact("skala ciphertext tidak sama dengan delta profil")


def b64encode(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def b64decode(text: str) -> bytes:
    try:
        return base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise InvalidArtifact("Base64 tidak valid") from exc
