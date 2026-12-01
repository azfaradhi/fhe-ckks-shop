import tenseal.sealapi as seal

from common import ckks


class SimClient:
    def __init__(self, profile_name):
        self.profile = ckks.load_profiles()[profile_name]
        self.context = ckks.seal_context(profile_name)
        keygen = seal.KeyGenerator(self.context)
        self.public_key = seal.PublicKey()
        keygen.create_public_key(self.public_key)
        self.relin_keys = seal.RelinKeys()
        keygen.create_relin_keys(self.relin_keys)
        self.encoder = seal.CKKSEncoder(self.context)
        self.encryptor = seal.Encryptor(self.context, self.public_key)
        self.decryptor = seal.Decryptor(self.context, keygen.secret_key())

    def encrypt(self, value):
        plain = seal.Plaintext()
        self.encoder.encode(value, self.profile.scale, plain)
        out = seal.Ciphertext()
        self.encryptor.encrypt(plain, out)
        return out

    def enc64(self, value):
        return ckks.b64encode(ckks.to_bytes(self.encrypt(value)))

    def decrypt_slots(self, ct):
        if isinstance(ct, str):
            ct = ckks.load_ciphertext(self.context, ckks.b64decode(ct))
        plain = seal.Plaintext()
        self.decryptor.decrypt(ct, plain)
        return self.encoder.decode_double(plain)

    def decrypt(self, ct):
        return self.decrypt_slots(ct)[0]

    def activation_body(self, user_id):
        return {
            "user_id": user_id,
            "params": ckks.b64encode(ckks.to_bytes(ckks.encryption_parameters(self.profile))),
            "public_key": ckks.b64encode(ckks.to_bytes(self.public_key)),
            "relin_key": ckks.b64encode(ckks.to_bytes(self.relin_keys)),
            "balance_ct": self.enc64(0.0),
        }

    def activate(self, http, user_id):
        return http.post("/api/activate", json=self.activation_body(user_id))

    def topup(self, http, user_id, amount):
        return http.post("/api/topup", json={"user_id": user_id, "amount_ct": self.enc64(float(amount))})

    def transact_body(self, user_id, product, quantity, discount=None):
        metadata = [float(product["numeric_id"]), float(quantity),
                    float(discount["numeric_id"] if discount else 0)]
        return {
            "user_id": user_id,
            "product_id": product["product_id"],
            "discount_code": discount["code"] if discount else None,
            "quantity_ct": self.enc64(float(quantity)),
            "metadata_ct": self.enc64(metadata),
        }

    def balance(self, http, user_id):
        response = http.get("/api/balance", params={"user_id": user_id})
        response.raise_for_status()
        return self.decrypt(response.json()["balance_ct"])
