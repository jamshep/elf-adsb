import pytest

from ticker.countries import country, country_code
from ticker.names import describe
from ticker.render import FLAGS


@pytest.mark.parametrize("hex_, reg, name, code", [
    ("780a3c", "B-KQJ", "Hong Kong", "hk"),  # Cathay 777, in China's general block
    ("780000", "B-HNK", "Hong Kong", "hk"),
    ("780000", "B-LRL", "Hong Kong", "hk"),
    ("789000", "B-LRU", "Hong Kong", "hk"),  # Hong Kong's own block
    ("789000", None, "Hong Kong", "hk"),
    ("780000", "B-MCA", "Macau", "mo"),
    ("7824c8", "B-1234", "China", "cn"),
    ("7824c8", "B-304A", "China", "cn"),
    ("7824c8", None, "China", "cn"),
    ("899125", "B-16783", "Taiwan", "tw"),
    ("901000", None, "Cook Islands", "ck"),
    ("505800", None, "Slovakia", "sk"),
    ("a00001", "B-LRL", "United States", "us"),  # a registration can't override another country's block
])
def test_registration_settles_hong_kong_and_macau(hex_, reg, name, code):
    assert (country(hex_, reg), country_code(hex_, reg)) == (name, code)
    assert (FLAGS / f"{code}.png").exists()


def test_the_flag_on_a_row():
    assert describe({"hex": "780a3c", "r": "B-KQJ", "flight": "CPA873"}).flag == "hk"
    assert describe({"hex": "780a3c", "flight": "CPA873"}).flag == "cn"  # nothing else to go on
