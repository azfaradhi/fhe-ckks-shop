import time

import tenseal.sealapi as seal

from common import ckks


class Evaluator:
    def __init__(self, profile, public_key, relin_keys):
        self.profile = profile
        self.context = ckks.seal_context(profile.name)
        self.relin_keys = relin_keys
        self.encoder = seal.CKKSEncoder(self.context)
        self.encryptor = seal.Encryptor(self.context, public_key)
        self.evaluator = seal.Evaluator(self.context)
        self.timings = []
        self.trace = []

    def _timed(self, name, func, *args):
        start = time.perf_counter()
        func(*args)
        self.timings.append((name, time.perf_counter() - start))

    def _record(self, stage, ct):
        self.trace.append((stage, ckks.level_of(self.context, ct), ct.scale))

    def encrypt(self, value, scale):
        plain = seal.Plaintext()
        self.encoder.encode(value, scale, plain)
        out = seal.Ciphertext()
        self.encryptor.encrypt(plain, out)
        return out

    def _aligned(self, ct, target):
        if ct.parms_id() == target.parms_id():
            return ct
        out = seal.Ciphertext()
        self._timed("mod_switch", self.evaluator.mod_switch_to, ct, target.parms_id(), out)
        return out

    def multiply(self, a, b):
        b = self._aligned(b, a)
        out = seal.Ciphertext()
        self._timed("multiply", self.evaluator.multiply, a, b, out)
        self._timed("relinearize", self.evaluator.relinearize_inplace, out, self.relin_keys)
        self._timed("rescale", self.evaluator.rescale_to_next_inplace, out)
        return out

    def add(self, a, b):
        b = self._aligned(b, a)
        out = seal.Ciphertext()
        self._timed("add", self.evaluator.add, a, b, out)
        return out

    def sub(self, a, b):
        b = self._aligned(b, a)
        out = seal.Ciphertext()
        self._timed("sub", self.evaluator.sub, a, b, out)
        return out

    def topup(self, balance, amount):
        result = self.add(balance, amount)
        self._record("c_b'", result)
        return result

    def bill(self, quantity, price, factor, cut):
        delta = self.profile.scale
        c_p = self.encrypt(price, delta)
        c_u = self.multiply(c_p, quantity)
        self._record("c_u", c_u)

        # s_d = delta * q_next / c_u.scale, supaya skala c_v kembali delta
        q_next = self.context.get_context_data(c_u.parms_id()).parms().coeff_modulus()[-1].value()
        c_d = self.encrypt(factor, delta * q_next / c_u.scale)
        c_v = self.multiply(c_u, c_d)
        if abs(c_v.scale / delta - 1.0) > 1e-12:
            raise RuntimeError("skala hasil menyimpang dari delta")
        c_v.scale = delta
        self._record("c_v", c_v)

        c_k = self.encrypt(cut, delta)
        c_t = self.sub(c_v, c_k)
        self._record("c_t", c_t)
        return c_t

    def charge(self, balance, bill):
        balance = self._aligned(balance, bill)
        result = self.sub(balance, bill)
        self._record("c_b'", result)
        return result
