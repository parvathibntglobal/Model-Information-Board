CREATE TABLE IF NOT EXISTS recap_periods (
    id SERIAL PRIMARY KEY,
    name VARCHAR(50) NOT NULL,
    days_back INT,
    sort_order INT NOT NULL
);

CREATE TABLE IF NOT EXISTS podcast_duration (
    id SERIAL PRIMARY KEY,
    duration_minutes INT NOT NULL,
    sort_order INT NOT NULL
);


-- Idempotent seeds for recap_periods
INSERT INTO recap_periods (name, days_back, sort_order)
SELECT 'Latest Updates', NULL, 1
WHERE NOT EXISTS (SELECT 1 FROM recap_periods WHERE name = 'Latest Updates');

INSERT INTO recap_periods (name, days_back, sort_order)
SELECT 'Last Week', 7, 2
WHERE NOT EXISTS (SELECT 1 FROM recap_periods WHERE name = 'Last Week');

INSERT INTO recap_periods (name, days_back, sort_order)
SELECT 'Last 2 Week', 14, 3
WHERE NOT EXISTS (SELECT 1 FROM recap_periods WHERE name = 'Last 2 Week');

INSERT INTO recap_periods (name, days_back, sort_order)
SELECT 'Last Month', 30, 4
WHERE NOT EXISTS (SELECT 1 FROM recap_periods WHERE name = 'Last Month');

-- Idempotent seeds for podcast_duration
INSERT INTO podcast_duration (duration_minutes, sort_order)
SELECT 5, 1
WHERE NOT EXISTS (SELECT 1 FROM podcast_duration WHERE duration_minutes = 5);

INSERT INTO podcast_duration (duration_minutes, sort_order)
SELECT 10, 2
WHERE NOT EXISTS (SELECT 1 FROM podcast_duration WHERE duration_minutes = 10);

INSERT INTO podcast_duration (duration_minutes, sort_order)
SELECT 15, 3
WHERE NOT EXISTS (SELECT 1 FROM podcast_duration WHERE duration_minutes = 15);

INSERT INTO podcast_duration (duration_minutes, sort_order)
SELECT 20, 4
WHERE NOT EXISTS (SELECT 1 FROM podcast_duration WHERE duration_minutes = 20);
