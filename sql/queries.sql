-- устанавливаем кодировку для корректного отображения кириллицы
SET NAMES utf8mb4;
-- задаем id эксперимента один раз для всех запросов
SET @exp = 1;

-- 1. смотрим все предложения из первого набора в порядке условий из csv (неявное соединение трех таблиц через where)
SELECT e.name, s.item, c.code, c.num, s.sentence
FROM experiments AS e, stimuli AS s, conditions AS c
WHERE e.id = s.experiment_id AND s.experiment_id = c.experiment_id AND s.code = c.code
  AND e.id = @exp AND s.item = 1
ORDER BY c.num;

-- 2. сравниваем длину предложений в разных условиях, для каждого условия считаем количество стимулов, среднюю, минимальную и максимальную длину в символах
SELECT c.code, c.num, COUNT(*) AS n,
       ROUND(AVG(s.chars), 2) AS mean_length, MIN(s.chars) AS shortest, MAX(s.chars) AS longest
FROM stimuli AS s JOIN conditions AS c ON c.experiment_id = s.experiment_id AND c.code = s.code
WHERE s.experiment_id = @exp
GROUP BY c.code, c.num
ORDER BY c.num;

-- 3. ищем предложения, которые длиннее среднего для своего условия
SELECT s.item, s.code, s.sentence, s.chars
FROM stimuli AS s
WHERE s.experiment_id = @exp AND s.chars > (
-- для каждого стимула считаем среднюю длину предложений с тем же кодом условия в том же эксперименте
    SELECT AVG(other.chars) FROM stimuli AS other
    WHERE other.experiment_id = s.experiment_id AND other.code = s.code
)
ORDER BY s.chars DESC, s.item, s.code LIMIT 10;

-- 4. считаем, сколько раз каждое условие встречается в каждом списке, left join нужен, чтобы увидеть и условия, которые не попали в список
SELECT l.list_no, c.code, COUNT(t.item) AS n
FROM lists AS l JOIN conditions AS c ON c.experiment_id = l.experiment_id
LEFT JOIN trials AS t ON t.experiment_id = l.experiment_id
    AND t.list_no = l.list_no AND t.code = c.code
WHERE l.experiment_id = @exp
GROUP BY l.list_no, c.code, c.num ORDER BY l.list_no, c.num;

-- 5. смотрим, сколько еще участников можно назначить на каждый список, включая списки, которые пока никому не назначили
SELECT l.list_no, COUNT(a.participant) AS assigned, e.quota - COUNT(a.participant) AS free_places
FROM experiments AS e JOIN lists AS l ON l.experiment_id = e.id
LEFT JOIN assignments AS a ON a.experiment_id = l.experiment_id AND a.list_no = l.list_no
WHERE e.id = @exp
GROUP BY l.list_no, e.quota HAVING COUNT(a.participant) < e.quota
ORDER BY free_places DESC, l.list_no;

-- 6. проверяем, чередуются ли хорошие и плохие филлеры внутри каждого списка
WITH sequence_check AS (
-- сначала убираем экспериментальные стимулы, чтобы с помощью lag получить тип предыдущего филлера, даже если между ними были стимулы
    SELECT list_no, pos, kind, LAG(kind) OVER (PARTITION BY list_no ORDER BY pos) AS previous_kind
    FROM pcibex_trials WHERE experiment_id = @exp AND filler_id IS NOT NULL
)
-- выводим случаи, когда два филлера подряд оказались одного типа, если все чередуется, запрос ничего не вернет
SELECT * FROM sequence_check WHERE kind = previous_kind;

-- 7. ищем стимулы, которые не попали ни в один список или попали сразу в несколько (стимул определяем по item и code)
SELECT s.item, s.code, COUNT(t.list_no) AS occurrences
FROM stimuli AS s LEFT JOIN trials AS t
    ON t.experiment_id = s.experiment_id AND t.item = s.item AND t.code = s.code
WHERE s.experiment_id = @exp
GROUP BY s.item, s.code HAVING COUNT(t.list_no) <> 1;

-- 8. с помощью explain analyze проверяем, использует ли mysql составной первичный ключ для поиска первых десяти позиций списка
EXPLAIN ANALYZE
SELECT pos, item, code, filler_id FROM trials
WHERE experiment_id = @exp AND list_no = 1 ORDER BY pos LIMIT 10;
