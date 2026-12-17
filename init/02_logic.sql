-- устанавливаем кодировку для соединения с бд, чтобы корректно отображалась кириллица
SET NAMES utf8mb4;

DELIMITER //

-- триггер запрещает менять текст стимула после генерации списков, так как участники могут увидеть разные версии одного и того же предложения
-- проверяем только update, удалить стимул из готового списка уже не дает внешний ключ в trials
CREATE TRIGGER freeze_stimulus
BEFORE UPDATE ON stimuli
FOR EACH ROW
BEGIN
-- по id эксперимента из старой записи проверяем, есть ли у него хотя бы один список
    IF EXISTS (SELECT 1 FROM lists WHERE experiment_id = OLD.experiment_id) THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Списки уже созданы. Для правок импортируйте новую версию эксперимента.';
    END IF;
END//

-- процедура для генерации латинского квадрата, для каждого списка определяем, в каком условии предъявлять каждый набор
-- порядок предъявления и позиции филлеров задаем в generator.py в рамках той же транзакции
CREATE PROCEDURE generate_lists(IN p_id INT)
BEGIN
    DECLARE condition_count INT;
    DECLARE item_count INT;
    DECLARE incomplete INT;
    DECLARE msg VARCHAR(128);

-- считаем количество условий в эксперименте, столько же будет списков
    SELECT COUNT(*) INTO condition_count FROM conditions WHERE experiment_id = p_id;
    IF condition_count = 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'У эксперимента нет условий.';
    END IF;

-- если есть неполные наборы, берем первый по номеру, чтобы указать его в сообщении об ошибке
    SELECT MIN(item) INTO incomplete
    FROM (
-- ищем наборы, в которых предложений меньше, чем условий (повтор одного условия в наборе запрещен первичным ключом)
        SELECT item FROM stimuli WHERE experiment_id = p_id
        GROUP BY item HAVING COUNT(*) < condition_count
    ) AS missing;

    IF incomplete IS NOT NULL THEN
-- указываем номер неполного набора и сколько условий в нем должно быть
        SET msg = CONCAT('Неполный набор ', incomplete, '. Ожидается условий: ', condition_count, '.');
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = msg;
    END IF;

-- считаем количество разных item, оно должно делиться на количество условий, чтобы в каждом списке было поровну стимулов каждого условия
    SELECT COUNT(DISTINCT item) INTO item_count FROM stimuli WHERE experiment_id = p_id;
    IF item_count = 0 OR MOD(item_count, condition_count) <> 0 THEN
-- если распределить стимулы поровну не получается, выводим количество наборов и условий
        SET msg = CONCAT('Число наборов (', item_count, ') должно быть положительным и кратным ', condition_count, '.');
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = msg;
    END IF;

-- заполняем таблицу lists, если в эксперименте 4 условия, то и списков будет 4
    INSERT INTO lists (experiment_id, list_no)
-- для нумерации списков используем порядковые номера условий (num)
    SELECT p_id, num FROM conditions WHERE experiment_id = p_id;

-- нумеруем наборы заново, тк в исходном csv номера item могут идти с пропусками
    WITH numbered AS (
-- группируем по item, чтобы на каждый набор была одна строка, вычитаем 1 из row_number, чтобы начать с нуля
        SELECT item, ROW_NUMBER() OVER (ORDER BY item) - 1 AS i
        FROM stimuli WHERE experiment_id = p_id GROUP BY item
    )
-- в каждом следующем списке сдвигаем условие на одну позицию, с помощью mod после последнего условия возвращаемся к первому
    SELECT l.list_no, n.item, c.code
    FROM lists AS l CROSS JOIN numbered AS n
    JOIN conditions AS c ON c.experiment_id = l.experiment_id
        AND c.num = 1 + MOD(n.i + l.list_no - 1, condition_count)
    WHERE l.experiment_id = p_id
    ORDER BY l.list_no, n.item;
END//
DELIMITER ;

-- представление для api и выгрузки списков, с помощью coalesce берем текст из stimuli или fillers в зависимости от того, что предъявляется на этой позиции
CREATE VIEW pcibex_trials AS
SELECT t.experiment_id, t.list_no, t.pos, t.item, t.code,
       t.filler_id, COALESCE(f.kind, 'target') AS kind,
       COALESCE(s.sentence, f.sentence) AS sentence
FROM trials AS t
LEFT JOIN stimuli AS s ON s.experiment_id = t.experiment_id AND s.item = t.item AND s.code = t.code
LEFT JOIN fillers AS f ON f.experiment_id = t.experiment_id AND f.filler_id = t.filler_id;

-- убираем права, которые пользователь researcher получил при создании бд, дальше выдаем только те, которые нужны приложению
REVOKE ALL PRIVILEGES, GRANT OPTION FROM 'researcher'@'%';
-- разрешаем читать данные из всех таблиц и представлений этой бд
GRANT SELECT ON latin_square.* TO 'researcher'@'%';
-- разрешаем создавать эксперименты, из всех настроек можно менять только название
GRANT INSERT, UPDATE (name) ON latin_square.experiments TO 'researcher'@'%';
-- разрешаем добавлять условия и их порядковые номера при загрузке csv
GRANT INSERT ON latin_square.conditions TO 'researcher'@'%';
-- разрешаем добавлять и удалять стимулы, при редактировании можно менять только текст предложения
GRANT INSERT, UPDATE (sentence), DELETE ON latin_square.stimuli TO 'researcher'@'%';
-- разрешаем добавлять филлеры из отдельного csv
GRANT INSERT ON latin_square.fillers TO 'researcher'@'%';
-- разрешаем записывать в trials порядок предъявления стимулов и филлеров
GRANT INSERT ON latin_square.trials TO 'researcher'@'%';
-- разрешаем записывать, какому участнику какой список назначили
GRANT INSERT ON latin_square.assignments TO 'researcher'@'%';
-- разрешаем вызывать процедуру generate_lists, тк напрямую добавлять записи в lists пользователь researcher не может
GRANT EXECUTE ON PROCEDURE latin_square.generate_lists TO 'researcher'@'%';
