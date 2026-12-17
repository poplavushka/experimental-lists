from unittest import TestCase

import mysql.connector

from app import assign, get_list
from generator import generate, get_connection, import_data, read_csv

stimuli = read_csv("data/stimuli.csv")
fillers = read_csv("data/fillers.csv")
test = TestCase()

with get_connection() as a, get_connection() as b, a.cursor() as cur:
# оставляем один филлер, чтобы вызвать ошибку после создания списков
    failed = import_data(cur, "проверка отката", stimuli, fillers[:1], 1, 2, 42, 1)
    with test.assertRaisesRegex(ValueError, "не хватает филлеров"):
        generate(cur, failed)
# считаем списки до отката
    cur.execute("SELECT COUNT(*) FROM lists WHERE experiment_id = %s", (failed,))
    before = cur.fetchone()[0]
    a.rollback()
# проверяем, остался ли эксперимент после отката
    cur.execute("SELECT COUNT(*) FROM experiments WHERE id = %s", (failed,))
    assert before > 0 and cur.fetchone()[0] == 0
    print(f"не хватило филлеров, до отката было списков — {before}, после rollback эксперимент не сохранился")

# создаем эксперимент с одним местом на список
    exp = import_data(cur, "проверка квоты", stimuli, fillers, 2, 1, 42, 1)
    k = generate(cur, exp)
    a.commit()

# сравниваем филлеры и их позиции во всех списках
    for group in range(1, k + 1):
        rows = get_list(exp, group)
        extras = [(r["pos"], r["filler_id"], r["kind"]) for r in rows if r["filler_id"] is not None]
        if group == 1:
            reference = extras
            assert len(extras) == len(stimuli) // k // 2
            for i, (pos, _, kind) in enumerate(extras, 1):
                assert pos == 3 * i and kind == ("good" if i % 2 else "bad")
        else:
            assert extras == reference
    print("порядок филлеров проверен")

    key = (exp, int(stimuli[0]["item"]), stimuli[0]["condition"].strip().upper())
    with test.assertRaises(mysql.connector.Error) as error:
# пробуем изменить стимул после генерации списков
        cur.execute("UPDATE stimuli SET sentence = 'тест' WHERE experiment_id = %s AND item = %s AND code = %s", key)
    assert error.exception.sqlstate == "45000"
# проверяем, что текст не изменился еще до отката
    cur.execute("SELECT sentence FROM stimuli WHERE experiment_id = %s AND item = %s AND code = %s", key)
    assert cur.fetchone()[0] == stimuli[0]["sentence"].strip()
    a.rollback()
    print("триггер запретил изменение стимула")

# занимаем последнее место в A без commit
    for i in range(1, k):
        assign(a, exp, f"p{i}")
        a.commit()
    print("соединение A занимает последнее место в списке", assign(a, exp, f"p{k}"))

    with b.cursor() as other:
# ограничиваем ожидание блокировки в B одной секундой
        other.execute("SET SESSION innodb_lock_wait_timeout = 1")
    with test.assertRaises(mysql.connector.Error) as error:
        assign(b, exp, "extra")
    assert error.exception.errno == 1205
    b.rollback()
    print("соединение B дождалось тайм-аута блокировки (1205)")

# после commit в A повторяем попытку в B
    a.commit()
    with test.assertRaisesRegex(ValueError, "Нет свободных мест"):
        assign(b, exp, "extra")
    b.rollback()
    print("после commit свободных мест нет")
# проверяем, что на каждый список назначен один участник
    cur.execute("SELECT list_no, participant FROM assignments WHERE experiment_id = %s ORDER BY list_no", (exp,))
    assert cur.fetchall() == [(i, f"p{i}") for i in range(1, k + 1)]
