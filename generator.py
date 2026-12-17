import argparse
import csv
import os
import random
from pathlib import Path

import mysql.connector


def get_connection():
    return mysql.connector.connect(
        host="db", user="researcher", password=os.environ["DB_PASSWORD"],
        database="latin_square", charset="utf8mb4"
    )


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
        for number, row in enumerate(rows, 2):
            if None in row or None in row.values():
                raise ValueError(f"{path}, запись {number}: число полей не совпадает с заголовком. Проверь запятые и кавычки.")
        return rows


def import_data(cur, name, stimuli, fillers, every, count, seed, quota):
    if min(every, count, quota) < 1:
        raise ValueError("укажи для --every, --count и --quota числа больше нуля")

# сохраняем настройки эксперимента
    cur.execute("""
        INSERT INTO experiments (name, every_n, fillers_per_block, seed, quota)
        VALUES (%s, %s, %s, %s, %s)
    """, (name, every, count, seed, quota))
    exp = cur.lastrowid

    if not stimuli:
        raise ValueError("в файле со стимулами нет предложений")
    targets = []
    codes = {}
    for row in stimuli:
        code = row["condition"].strip().upper()
        if not 1 <= len(code) <= 100:
            raise ValueError(f"проверь код условия в наборе {row['item']} — нужно от 1 до 100 символов")
        if code not in codes:
            codes[code] = len(codes) + 1
        targets.append((exp, int(row["item"]), code, row["sentence"].strip()))

# добавляем условия в порядке их появления в csv
    cur.executemany("""
        INSERT INTO conditions (experiment_id, code, num) VALUES (%s, %s, %s)
    """, [(exp, code, num) for code, num in codes.items()])

# загружаем стимулы
    cur.executemany("""
        INSERT INTO stimuli (experiment_id, item, code, sentence) VALUES (%s, %s, %s, %s)
    """, targets)

    materials = []
    for i, row in enumerate(fillers, 1):
        kind = row["kind"].strip().lower()
        if kind not in ("good", "bad"):
            raise ValueError(f"укажи good или bad в столбце kind у филлера {i}")
        materials.append((exp, i, kind, row["sentence"].strip()))

    if not materials:
        raise ValueError("в файле с филлерами нет предложений")
# загружаем филлеры
    cur.executemany("""
        INSERT INTO fillers (experiment_id, filler_id, kind, sentence) VALUES (%s, %s, %s, %s)
    """, materials)
    return exp


def get_experiment(cur, exp):
# получаем настройки и блокируем строку эксперимента до конца транзакции
    cur.execute("""
        SELECT every_n, fillers_per_block, seed FROM experiments WHERE id = %s FOR UPDATE
    """, (exp,))
    settings = cur.fetchone()
# проверяем, есть ли готовые списки
    cur.execute("SELECT COUNT(*) FROM lists WHERE experiment_id = %s", (exp,))
    return settings, cur.fetchone()[0]


def generate(cur, exp):
    settings, list_count = get_experiment(cur, exp)
    if not settings:
        raise ValueError(f"не удалось найти эксперимент с номером {exp}")
    if list_count:
        raise ValueError(f"списки уже готовы, для повторной выгрузки укажи --export {exp}")
    every, count, seed = settings
    rng = random.Random(seed)

# распределяем условия по спискам с помощью латинского квадрата
    cur.callproc("generate_lists", (exp,))
    groups = {}
    for group, item, code in next(cur.stored_results()).fetchall():
        groups.setdefault(group, []).append((item, code))

# получаем номера и типы филлеров
    cur.execute("""
        SELECT filler_id, kind FROM fillers WHERE experiment_id = %s ORDER BY filler_id
    """, (exp,))
    pool = {"good": [], "bad": []}
    for number, kind in cur.fetchall():
        pool[kind].append(number)

    n = len(groups[1])
    if every > n:
        raise ValueError(f"в списке всего {n} стимулов, уменьши --every до {n} или меньше")

# порядок филлеров общий для всех списков
    rng.shuffle(pool["good"])
    rng.shuffle(pool["bad"])
    filler_order = []
    for i in range(n // every * count):
        kind = "good" if i % 2 == 0 else "bad"
        if not pool[kind]:
            raise ValueError(f"не хватает филлеров типа {kind}, добавь их в файл или уменьши --count")
        filler_order.append(pool[kind].pop())

# стимулы перемешиваем отдельно для каждого списка
    entries = []
    for group, targets in groups.items():
        rng.shuffle(targets)
        fillers = iter(filler_order)
        trials = []
        for i, (item, code) in enumerate(targets, 1):
            trials.append((item, code, None))
            if i % every == 0:
                for _ in range(count):
                    trials.append((None, None, next(fillers)))

        for pos, (item, code, filler_id) in enumerate(trials, 1):
            entries.append((exp, group, pos, item, code, filler_id))

# сохраняем позиции стимулов и филлеров в каждом списке
    cur.executemany("""
        INSERT INTO trials (experiment_id, list_no, pos, item, code, filler_id)
        VALUES (%s, %s, %s, %s, %s, %s)
    """, entries)
    return len(groups)


def write_table(path, header, rows, delimiter=","):
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, delimiter=delimiter)
        writer.writerow(header)
        writer.writerows(rows)


def export(cur, exp):
# выгружаем списки в порядке предъявления
    cur.execute("""
        SELECT list_no, pos, item, code, filler_id, kind, sentence
        FROM pcibex_trials WHERE experiment_id = %s ORDER BY list_no, pos
    """, (exp,))
    rows = cur.fetchall()
    if not rows:
        raise ValueError("для этого эксперимента пока нет готовых списков")
    folder = Path("exports") / str(exp)
    folder.mkdir(parents=True, exist_ok=True)
    header = ["Group", "Position", "Item", "Condition", "FillerID", "Type", "Sentence"]
# для PCIbex сохраняем все списки в одном csv
    write_table(folder / "stimuli.csv", header, rows)
    groups = {}
    for group, *trial in rows:
        groups.setdefault(group, []).append(trial)
    for group, trials in groups.items():
        write_table(folder / f"list_{group}.csv", header[1:], trials)
        write_table(folder / f"list_{group}.txt", header[1:], trials, "\t")
    print(f"списки для эксперимента {exp} сохранены в {folder}/")
    print(f"всего списков — {len(groups)}, в каждом по {len(rows) // len(groups)} предложений")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="генерация экспериментальных списков по латинскому квадрату")
    parser.add_argument("--name", default="Род и оформление винительного падежа у названий животных",
                        help="название эксперимента")
    parser.add_argument("--stimuli", default="data/stimuli.csv", help="путь к файлу со стимулами")
    parser.add_argument("--fillers", default="data/fillers.csv", help="путь к файлу с филлерами")
    parser.add_argument("--every", type=int, default=1, help="после скольких стимулов вставлять филлеры")
    parser.add_argument("--count", type=int, default=2, help="сколько филлеров вставлять за раз")
    parser.add_argument("--seed", type=int, default=42, help="число для воспроизведения порядка предложений")
    parser.add_argument("--quota", type=int, default=20,
                        help="сколько участников можно назначить на один список через API (по умолчанию 20)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--draft", action="store_true", help="сохранить материалы как черновик без генерации списков")
    mode.add_argument("--export", type=int, help="выгрузить готовые списки по номеру эксперимента")
    args = parser.parse_args()

    with get_connection() as con, con.cursor() as cur:
        try:
            if args.export is not None:
                export(cur, args.export)
            else:
                exp = import_data(cur, args.name, read_csv(args.stimuli), read_csv(args.fillers),
                                  args.every, args.count, args.seed, args.quota)
                if args.draft:
                    con.commit()
                    print(f"черновик сохранен, его номер — {exp}")
                else:
                    generate(cur, exp)
                    con.commit()
                    export(cur, exp)
        except mysql.connector.IntegrityError as error:
            con.rollback()
            if error.errno == 1062:
                raise SystemExit("в одном наборе повторяется условие, проверь столбцы item и condition")
            raise SystemExit(f"проверь номер набора и текст предложения — {error.msg}")
        except KeyError as error:
            con.rollback()
            raise SystemExit(f"в файле нет столбца {error}, проверь заголовки и разделитель (запятая)")
        except (ValueError, OSError, mysql.connector.Error) as error:
            con.rollback()
            raise SystemExit(f"ошибка — {error}")
