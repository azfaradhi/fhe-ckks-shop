from server.evaluator import Evaluator
from tests.conftest import TOLERANCE
from tests.sim_client import SimClient


def test_u09_foreign_relin_key(profile, record):
    me, other = SimClient(profile), SimClient(profile)
    p, q, d, k, expected = 12500.0, 2.0, 0.1, 500.0, 22000.0

    def run(relin_keys):
        evaluator = Evaluator(me.profile, me.public_key, relin_keys)
        try:
            return {"ditolak": False, "dekripsi": me.decrypt(evaluator.bill(me.encrypt(q), p, 1 - d, k))}
        except (ValueError, RuntimeError) as exc:
            return {"ditolak": True, "pesan": str(exc)}

    own, foreign = run(me.relin_keys), run(other.relin_keys)
    record("U09", profile, {"p": p, "q": q, "d": d, "k": k, "acuan": expected},
           ["evaluasi tagihan dengan rk sendiri (pembanding)", "ulangi dengan rk pasangan kunci lain"],
           {"rk_sendiri": "mendekati acuan", "rk_lain": "ditolak pustaka atau tidak sesuai acuan"},
           {"rk_sendiri": own, "rk_lain": foreign})

    assert abs(own["dekripsi"] - expected) <= TOLERANCE
    assert foreign["ditolak"] or abs(foreign["dekripsi"] - expected) > TOLERANCE
