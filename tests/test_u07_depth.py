import math

from common import ckks
from server.evaluator import Evaluator
from tests.conftest import TOLERANCE
from tests.sim_client import SimClient


def test_u07_multiplicative_depth(profile, record):
    me = SimClient(profile)
    evaluator = Evaluator(me.profile, me.public_key, me.relin_keys)
    x, factor = 1000.0, 1.5
    ct = me.encrypt(x)
    expected = x

    def stage(step, ct, expected):
        actual = me.decrypt(ct)
        return {"perkalian_ke": step, "level": ckks.level_of(me.context, ct),
                "skala_log2": math.log2(ct.scale), "acuan": expected, "dekripsi": actual,
                "galat_absolut": abs(expected - actual)}

    stages = [stage(0, ct, expected)]
    failure = None
    for step in range(1, 8):
        evaluator.timings.clear()
        try:
            ct = evaluator.multiply(ct, me.encrypt(factor))
        except (ValueError, RuntimeError) as exc:
            done = [name for name, _ in evaluator.timings]
            failed_at = ["multiply", "relinearize", "rescale"][len([n for n in done if n != "mod_switch"])]
            failure = {"perkalian_ke": step, "operasi": failed_at, "pesan": str(exc)}
            break
        expected *= factor
        stages.append(stage(step, ct, expected))

    depth = len(me.profile.coeff_mod_bit_sizes) - 2
    record("U07", profile,
           {"x": x, "pengali": factor, "toleransi": TOLERANCE},
           ["enkripsi x", "kalikan berulang dengan Enc(pengali), relinearize dan rescale",
            "catat level, skala, dan hasil dekripsi tiap tahap"],
           {"perkalian_berhasil": depth, "perkalian_berikutnya": "ditolak pustaka atau galat > toleransi"},
           {"tahap": stages, "penolakan": failure})

    assert depth >= 2
    assert len(stages) - 1 == depth
    assert failure is not None and failure["perkalian_ke"] == depth + 1
    assert all(s["galat_absolut"] < TOLERANCE for s in stages)
