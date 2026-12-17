-- устанавливаем кодировку, которая поддерживает весь Unicode
SET NAMES utf8mb4;

-- таблица для общей инфрмации об экспериментах и настройки генерации списков (как часто вставляются филлеры, сколько филлеров вставляется, seed, название эксперимента должно быть непустым (только пробелы тоже нельзя оставить), квота - максимальное количество участников на один список
CREATE TABLE experiments (
    id INT PRIMARY KEY AUTO_INCREMENT,
    name VARCHAR(150) NOT NULL CHECK (TRIM(name) <> ''),
    every_n INT NOT NULL CHECK (every_n > 0),
    fillers_per_block INT NOT NULL CHECK (fillers_per_block > 0),
    seed INT NOT NULL,
    quota INT NOT NULL CHECK (quota > 0)
);

-- таблица хранит экспериментальные условия и их порядковые номера для генерации латинского квадрата, используется составной первичный ключ, тк разные эксперименты могут иметь одинаковые условия, ограничения уникальности нужны, так как внутри одного эксперимента у двух условий не может быть одинакого порядкового номера
CREATE TABLE conditions (
    experiment_id INT NOT NULL,
    code VARCHAR(100) NOT NULL CHECK (TRIM(code) <> ''),
    num INT NOT NULL CHECK (num > 0),
    PRIMARY KEY (experiment_id, code),
    UNIQUE (experiment_id, num),
    FOREIGN KEY (experiment_id) REFERENCES experiments(id)
);

-- таблица хранит экспериментальные стимулы (номер набора, условие и само предложение), используется составной первичный ключ, тк в одном эксперименте у каждого набора может быть только один стимул на каждое условие, длина предложения в символах считается автоматически
CREATE TABLE stimuli (
    experiment_id INT NOT NULL,
    item INT NOT NULL CHECK (item > 0),
    code VARCHAR(100) NOT NULL,
    sentence VARCHAR(1000) NOT NULL CHECK (TRIM(sentence) <> ''),
    chars INT GENERATED ALWAYS AS (CHAR_LENGTH(sentence)) STORED,
    PRIMARY KEY (experiment_id, item, code),
    FOREIGN KEY (experiment_id, code) REFERENCES conditions(experiment_id, code)
);

-- таблица для филлеров, указываем только тип филлера (good или bad) и само предложение, в разных экспериментах могут использоваться те же филлеры - номера филлеров могут совпадать
CREATE TABLE fillers (
    experiment_id INT NOT NULL,
    filler_id INT NOT NULL,
    kind ENUM('good','bad') NOT NULL,
    sentence VARCHAR(1000) NOT NULL CHECK (TRIM(sentence) <> ''),
    PRIMARY KEY (experiment_id, filler_id),
    FOREIGN KEY (experiment_id) REFERENCES experiments(id)
);

-- таблица хранит номера сгенерированных списков для каждого эксперимента, для латинского квадрата нужно столько списков, сколько условий, поэтому для нумерации списков используеюься порядковые номера условий
CREATE TABLE lists (
    experiment_id INT NOT NULL,
    list_no INT NOT NULL,
    PRIMARY KEY (experiment_id, list_no),
    FOREIGN KEY (experiment_id, list_no) REFERENCES conditions(experiment_id, num)
);

-- таблица хранит порядок предъявления стимулов и филлеров в каждом списке, на одной позиции может быть либо стимул (item и code), либо филлер (filler_id), ограничения уникальности нужны, чтобы участник не увидел предложения из одного и того же набора или один и тот же филлер дважды
CREATE TABLE trials (
    experiment_id INT NOT NULL,
    list_no INT NOT NULL,
    pos INT NOT NULL CHECK (pos > 0),
    item INT,
    code VARCHAR(100),
    filler_id INT,
    PRIMARY KEY (experiment_id, list_no, pos),
    UNIQUE (experiment_id, list_no, item),
    UNIQUE (experiment_id, list_no, filler_id),
    CHECK ((item IS NOT NULL AND code IS NOT NULL AND filler_id IS NULL)
        OR (item IS NULL AND code IS NULL AND filler_id IS NOT NULL)),
    FOREIGN KEY (experiment_id, list_no) REFERENCES lists(experiment_id, list_no),
    FOREIGN KEY (experiment_id, item, code) REFERENCES stimuli(experiment_id, item, code),
    FOREIGN KEY (experiment_id, filler_id) REFERENCES fillers(experiment_id, filler_id)
);

-- таблица хранит информацию о том, какому участнику какой список назначили и когда, используется составной первичный ключ, потому что один и тот же человек может участвовать в разных экспериментах, но в каждом из них ему можно назначить только один список, индекс нужен, чтобы быстрее считать количество участников конкретного списка (чтобы при назначении нового участника быстро определить менее заполненный list)
CREATE TABLE assignments (
    experiment_id INT NOT NULL,
    participant VARCHAR(64) NOT NULL CHECK (TRIM(participant) <> ''),
    list_no INT NOT NULL,
    assigned_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (experiment_id, participant),
    INDEX by_list (experiment_id, list_no),
    FOREIGN KEY (experiment_id, list_no) REFERENCES lists(experiment_id, list_no)
);
