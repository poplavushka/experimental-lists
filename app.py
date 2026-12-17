import mysql.connector
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from generator import get_connection, get_experiment, generate

app = FastAPI(title="Experimental lists")


class Sentence(BaseModel):
    sentence: str = Field(min_length=1, max_length=1000, pattern=r"\S")


class Stimulus(Sentence):
    item: int = Field(gt=0, le=2_147_483_647, strict=True)
    code: str = Field(min_length=1, max_length=100, pattern=r"\S")


@app.get("/experiments")
def experiments():
    with get_connection() as con, con.cursor(dictionary=True) as cur:
# выводим эксперименты и число готовых списков, включая черновики
        cur.execute("""
            SELECT e.*, COUNT(l.list_no) AS lists_ready
            FROM experiments AS e LEFT JOIN lists AS l ON l.experiment_id = e.id
            GROUP BY e.id ORDER BY e.id
        """)
        return cur.fetchall()


def check_draft(cur, exp):
    settings, list_count = get_experiment(cur, exp)
    if not settings:
        raise HTTPException(404, "Эксперимент не найден.")
    if list_count:
        raise HTTPException(409, "Списки уже созданы. Импортируйте новый черновик.")


@app.get("/experiments/{exp}/stimuli")
def get_stimuli(exp: int):
    with get_connection() as con, con.cursor(dictionary=True) as cur:
# выводим стимулы по наборам и условиям
        cur.execute("""
            SELECT item, code, sentence, chars FROM stimuli
            WHERE experiment_id = %s ORDER BY item, code
        """, (exp,))
        return cur.fetchall()


@app.post("/experiments/{exp}/stimuli", status_code=201)
def add_stimulus(exp: int, data: Stimulus):
    with get_connection() as con, con.cursor() as cur:
        check_draft(cur, exp)
        code = data.code.strip().upper()
        try:
# добавляем стимул в черновик
            cur.execute("""
                INSERT INTO stimuli (experiment_id, item, code, sentence) VALUES (%s, %s, %s, %s)
            """, (exp, data.item, code, data.sentence.strip()))
            con.commit()
        except mysql.connector.IntegrityError as error:
            if error.errno == 1452:
                raise HTTPException(422, "Такого кода нет среди условий этого эксперимента.")
            raise HTTPException(409, "Такая версия набора уже есть.")
    return {"item": data.item, "code": code}


@app.patch("/experiments/{exp}/stimuli/{item}/{code:path}")
def edit_stimulus(exp: int, item: int, code: str, data: Sentence):
    code = code.strip().upper()
    with get_connection() as con, con.cursor() as cur:
        check_draft(cur, exp)
# меняем текст стимула
        cur.execute("""
            UPDATE stimuli SET sentence = %s WHERE experiment_id = %s AND item = %s AND code = %s
        """, (data.sentence.strip(), exp, item, code))
# получаем новую длину предложения
        cur.execute("""
            SELECT chars FROM stimuli WHERE experiment_id = %s AND item = %s AND code = %s
        """, (exp, item, code))
        row = cur.fetchone()
        if not row:
            raise HTTPException(404, "Стимул не найден.")
        con.commit()
    return {"chars": row[0]}


@app.delete("/experiments/{exp}/stimuli/{item}/{code:path}")
def delete_stimulus(exp: int, item: int, code: str):
    code = code.strip().upper()
    with get_connection() as con, con.cursor() as cur:
        check_draft(cur, exp)
# удаляем стимул из черновика
        cur.execute("""
            DELETE FROM stimuli WHERE experiment_id = %s AND item = %s AND code = %s
        """, (exp, item, code))
        if not cur.rowcount:
            raise HTTPException(404, "Стимул не найден.")
        con.commit()
    return {"deleted": True}


@app.post("/experiments/{exp}/generate")
def generate_experiment(exp: int):
    with get_connection() as con, con.cursor() as cur:
        try:
            list_count = generate(cur, exp)
            con.commit()
        except (ValueError, mysql.connector.Error) as error:
            con.rollback()
            raise HTTPException(422, str(error))
    return {"lists": list_count}


@app.get("/experiments/{exp}/lists/{group}")
def get_list(exp: int, group: int):
    with get_connection() as con, con.cursor(dictionary=True) as cur:
# выводим список в порядке предъявления
        cur.execute("""
            SELECT * FROM pcibex_trials
            WHERE experiment_id = %s AND list_no = %s ORDER BY pos
        """, (exp, group))
        rows = cur.fetchall()
        if not rows:
            raise HTTPException(404, "Список не найден.")
        return rows


# при read committed после ожидания видны уже подтвержденные назначения
def assign(con, exp, participant):
    con.start_transaction(isolation_level="READ COMMITTED")
    with con.cursor() as cur:
# получаем квоту и блокируем строку эксперимента на время назначения
        cur.execute("SELECT quota FROM experiments WHERE id = %s FOR UPDATE", (exp,))
        row = cur.fetchone()
        if not row:
            raise ValueError("Эксперимент не найден.")
        quota = row[0]

# проверяем, назначали ли участнику список
        cur.execute("""
            SELECT list_no FROM assignments WHERE experiment_id = %s AND participant = %s
        """, (exp, participant))
        existing = cur.fetchone()
        if existing:
            return existing[0]

# выбираем наименее заполненный список со свободными местами
        cur.execute("""
            SELECT l.list_no FROM lists AS l
            LEFT JOIN assignments AS a ON a.experiment_id = l.experiment_id AND a.list_no = l.list_no
            WHERE l.experiment_id = %s
            GROUP BY l.list_no HAVING COUNT(a.participant) < %s
            ORDER BY COUNT(a.participant), l.list_no LIMIT 1
        """, (exp, quota))
        row = cur.fetchone()
        if not row:
            raise ValueError("Нет свободных мест или списки ещё не созданы.")
        group = row[0]
# сохраняем номер списка для участника
        cur.execute("""
            INSERT INTO assignments (experiment_id, participant, list_no) VALUES (%s, %s, %s)
        """, (exp, participant, group))
        return group


@app.post("/experiments/{exp}/assign")
def assign_participant(exp: int, participant: str):
    if not 1 <= len(participant.strip()) <= 64:
        raise HTTPException(422, "Код участника должен содержать от 1 до 64 символов.")
    with get_connection() as con:
        try:
            group = assign(con, exp, participant.strip())
            con.commit()
        except ValueError as error:
            con.rollback()
            raise HTTPException(409, str(error))
# в PCIbex нумерация начинается с нуля
    return {"list_no": group, "withsquare": group - 1}
