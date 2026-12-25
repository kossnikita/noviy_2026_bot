from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import pytest

from bot.plugins.system.guest_payments import matching as matching_module
from bot.plugins.system.guest_payments.matching import (
    NAMES_CSV_PATH,
    build_user_name_data,
    find_candidate,
    get_name_index,
    load_name_index,
    match_candidate,
    script_variants,
    tokenize_name,
    translit_variants,
)

DEFAULT_NAMES_CSV_PATH = NAMES_CSV_PATH

MINIMAL_NAMES_CSV = """name,slug,short_forms,international_forms
Ирина,irina,Ира;Ириша,Irina;Irene
Ирек,irek,Ира;Иречек,Irek
Александр,aleksandr,Саша;Сашка;Алекс,Alexander;Sascha
Александра,aleksandra,Саша;Сашенька,Alexandra
Юлия,yuliya,Юля;Юлечка,Julia;Yuliya
Илья,ilya,Илюша;Иля,Ilya;Ilia
Мария,mariya,Маша;Маруся,Maria;Mary
Амир,amir,Амирчик,Amir
"""


@pytest.fixture(autouse=True)
def _minimal_names_csv(tmp_path, monkeypatch):
    path = tmp_path / "names.csv"
    path.write_text(MINIMAL_NAMES_CSV, encoding="utf-8-sig")
    monkeypatch.setattr(matching_module, "NAMES_CSV_PATH", path)
    matching_module._load_name_index_cached.cache_clear()
    yield path


@dataclass
class UserStub:
    id: int
    username: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    is_admin: bool = False
    is_blacklisted: bool = False


def _id(user):
    return None if user is None else user.id


def test_name_index_loads_from_csv_and_maps_forms(_minimal_names_csv):
    assert DEFAULT_NAMES_CSV_PATH == Path(
        matching_module.__file__
    ).with_name("names.csv")
    index = load_name_index()
    assert get_name_index() is index
    assert index.size() > 10
    assert "ирина" in index.canonicals("ира")
    assert "александр" in index.canonicals("саша")
    assert "александра" in index.canonicals("саша")
    assert "александр" in index.canonicals("alexander")
    assert "александр" in index.canonicals("sasha")
    assert "мария" in index.canonicals("маша")


def test_missing_names_csv_falls_back_to_empty_index(tmp_path, monkeypatch):
    missing = tmp_path / "missing.csv"
    monkeypatch.setattr(matching_module, "NAMES_CSV_PATH", missing)
    matching_module._load_name_index_cached.cache_clear()
    index = load_name_index()
    assert index.size() == 0
    # Direct normalized/transliterated fallback still matches without dataset.
    users = [UserStub(1, username="amir", first_name="Амир", last_name="Анасян")]
    assert _id(match_candidate("Amir", users, admin_id=999)) == 1


def test_normalization_and_transliteration():
    assert tokenize_name("  Ёлкин-Иван  ") == ["елкин", "иван"]
    assert "sasha" in script_variants("саша")
    assert "aleksandr" in translit_variants("александр")
    assert "yuliya" in translit_variants("юлия")
    assert "kh" in " ".join(translit_variants("михаил")) or any(
        "kh" in v for v in translit_variants("михаил")
    )
    assert any("ts" in v for v in translit_variants("царь"))
    assert any("zh" in v for v in translit_variants("жора"))


def test_match_username_priority_and_at_without_fallback():
    users = [
        UserStub(10, username="amir", first_name="Иван", last_name="Петров"),
        UserStub(11, username="other", first_name="Амир", last_name="Анасян"),
    ]
    # exact username wins over matching first name
    assert _id(match_candidate("amir", users, admin_id=999)) == 10
    assert _id(match_candidate("@Amir", users, admin_id=999)) == 10
    # @ username not found -> no fallback to name matching
    assert match_candidate("@Амир", users, admin_id=999) is None
    # plain username not found falls back to names
    assert _id(match_candidate("Амир", users, admin_id=999)) == 11


def test_match_names_latin_cyrillic_short_forms_and_initials():
    users = [
        UserStub(1, username="ira", first_name="Ирина", last_name="Смирнова"),
        UserStub(2, username="sasha", first_name="Александр", last_name="Петров"),
        UserStub(3, username="sashaa", first_name="Александра", last_name="Иванова"),
        UserStub(4, username="yuliya", first_name="Юлия", last_name="Ким"),
        UserStub(5, username="ilya", first_name="Илья", last_name="Кузнецов"),
    ]
    assert _id(match_candidate("Ира", users, admin_id=999)) == 1
    assert _id(match_candidate("Irina", users, admin_id=999)) == 1
    assert _id(match_candidate("Саша", users, admin_id=999)) == 2
    assert _id(match_candidate("Sasha", users, admin_id=999)) == 2
    assert _id(match_candidate("Александра", users, admin_id=999)) == 3
    assert _id(match_candidate("Юля", users, admin_id=999)) == 4
    assert _id(match_candidate("Yuliya", users, admin_id=999)) == 4
    assert _id(match_candidate("Илья Кузнецов", users, admin_id=999)) == 5
    assert _id(match_candidate("Кузнецов Илья", users, admin_id=999)) == 5
    assert _id(match_candidate("Илья К.", users, admin_id=999)) == 5
    assert _id(match_candidate("Ilya K.", users, admin_id=999)) == 5
    assert _id(match_candidate("Кузнецов", users, admin_id=999)) == 5


def test_match_full_name_inside_first_name_and_fallback():
    users = [
        UserStub(7, username="amir", first_name="Amir Anasyan", last_name=None),
        UserStub(8, username=None, first_name="Амир", last_name="Анасян"),
        UserStub(9, username=None, first_name="Мария", last_name="Иванова"),
        UserStub(12, username=None, first_name=None, last_name=None),
    ]
    data = build_user_name_data(users[0])
    assert data.given_tokens == ("amir",)
    assert data.surname_tokens == ("anasyan",)
    assert _id(match_candidate("Amir", users, admin_id=999)) == 7
    assert _id(match_candidate("Амир", users, admin_id=999)) == 7
    assert _id(match_candidate("Anasyan", users, admin_id=999)) == 7
    assert _id(match_candidate("Анасян", users, admin_id=999)) == 7
    assert _id(match_candidate("Amir Anasyan", users, admin_id=999)) == 7
    assert _id(match_candidate("Amir A.", users, admin_id=999)) == 7
    # Ambiguous equal-score match picks lower user.id deterministically.
    assert _id(match_candidate("Амир Анасян", users, admin_id=999)) == 7
    assert _id(match_candidate("Амир Анасян", [users[1]], admin_id=999)) == 8
    # 3+ tokens with patronymic ignored when first name + surname matched
    assert _id(
        match_candidate("Мария Сергеевна Иванова", users, admin_id=999)
    ) == 9
    assert _id(match_candidate("Иванова Мария", users, admin_id=999)) == 9
    assert match_candidate("Несуществующее Имя", users, admin_id=999) is None
    # User with no name fields is never matched by text
    assert match_candidate("Мария", [users[3]], admin_id=999) is None
    # find_candidate alias
    assert find_candidate("Мария", users, admin_id=999) is not None


def test_postanovka_irina_short_forms_ambiguous_deterministic():
    users = [
        UserStub(20, first_name="Ирек", last_name="Тест"),
        UserStub(21, first_name="Ирина", last_name="Тест"),
    ]
    # Ира maps to both Ирина/Ирек short form sets; deterministic lowest id wins.
    picked = match_candidate("Ира", users, admin_id=999)
    assert picked is not None
    assert picked.id == 20


def test_excludes_admins_includes_blacklisted_and_tie_break():
    users = [
        UserStub(1, first_name="Амир", is_admin=True),
        UserStub(2, first_name="Амир", is_blacklisted=True),
        UserStub(3, first_name="Амир", is_blacklisted=False),
    ]
    # ADMIN_ID excluded
    only_admin = [UserStub(4, first_name="Амир", is_admin=True)]
    assert match_candidate("Амир", only_admin, admin_id=4) is None
    # is_admin users excluded, tie-break by lowest id among allowed users
    assert _id(match_candidate("Амир", users, admin_id=999)) == 2
    # ADMIN_ID is excluded even if DB row doesn't have is_admin
    assert _id(match_candidate("Амир", [UserStub(5, first_name="Амир")], admin_id=5)) is None
    # exclude_ids honoured
    assert _id(
        match_candidate("Амир", users, admin_id=999, exclude_ids=[2])
    ) == 3
