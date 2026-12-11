-- Seed for the startup-guide demo: a made-up `recipes` Postgres database and
-- a read-only `recipes_ro` role. Re-run to reset:
--   psql -h localhost -U postgres -f demo/recipes.sql
\set ON_ERROR_STOP on
DROP DATABASE IF EXISTS recipes WITH (FORCE);
CREATE DATABASE recipes;
\c recipes

CREATE TABLE cuisines (
  id   int PRIMARY KEY,
  name text NOT NULL UNIQUE
);

CREATE TABLE recipes (
  id           int PRIMARY KEY,
  name         text NOT NULL,
  cuisine_id   int NOT NULL REFERENCES cuisines (id),
  course       text NOT NULL,
  prep_minutes int NOT NULL,
  cook_minutes int NOT NULL,
  servings     int NOT NULL,
  vegetarian   boolean NOT NULL,
  added_on     date NOT NULL
);

CREATE TABLE ingredients (
  id       int PRIMARY KEY,
  name     text NOT NULL UNIQUE,
  category text NOT NULL
);

CREATE TABLE recipe_ingredients (
  recipe_id     int NOT NULL REFERENCES recipes (id),
  ingredient_id int NOT NULL REFERENCES ingredients (id),
  quantity      numeric NOT NULL,
  unit          text NOT NULL,
  PRIMARY KEY (recipe_id, ingredient_id)
);

CREATE TABLE ratings (
  id        int GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  recipe_id int NOT NULL REFERENCES recipes (id),
  stars     int NOT NULL CHECK (stars BETWEEN 1 AND 5),
  rated_on  date NOT NULL
);

INSERT INTO cuisines VALUES
  (1, 'Italian'), (2, 'Mexican'), (3, 'Indian'), (4, 'Japanese'), (5, 'French'), (6, 'Middle Eastern');

INSERT INTO recipes VALUES
  (1,  'Margherita Pizza',       1, 'main',    25, 12, 4, true,  '2026-01-08'),
  (2,  'Spaghetti Carbonara',    1, 'main',    10, 15, 2, false, '2026-01-15'),
  (3,  'Tiramisu',               1, 'dessert', 30,  0, 8, true,  '2026-02-02'),
  (4,  'Chicken Tacos',          2, 'main',    20, 15, 4, false, '2026-02-11'),
  (5,  'Guacamole',              2, 'starter', 10,  0, 4, true,  '2026-02-19'),
  (6,  'Black Bean Soup',        2, 'starter', 15, 35, 6, true,  '2026-03-03'),
  (7,  'Chana Masala',           3, 'main',    15, 30, 4, true,  '2026-03-14'),
  (8,  'Butter Chicken',         3, 'main',    25, 35, 4, false, '2026-03-22'),
  (9,  'Mango Lassi',            3, 'drink',    5,  0, 2, true,  '2026-04-05'),
  (10, 'Miso Soup',              4, 'starter',  5, 10, 2, true,  '2026-04-17'),
  (11, 'Chicken Katsu Curry',    4, 'main',    20, 30, 4, false, '2026-05-01'),
  (12, 'Ratatouille',            5, 'main',    25, 50, 6, true,  '2026-05-12'),
  (13, 'French Onion Soup',      5, 'starter', 15, 60, 4, true,  '2026-05-27'),
  (14, 'Creme Brulee',           5, 'dessert', 15, 40, 4, true,  '2026-06-09'),
  (15, 'Hummus',                 6, 'starter', 10,  0, 6, true,  '2026-06-20'),
  (16, 'Shakshuka',              6, 'main',    10, 25, 3, true,  '2026-07-04'),
  (17, 'Lamb Kofta',             6, 'main',    20, 15, 4, false, '2026-07-18'),
  (18, 'Falafel Wrap',           6, 'main',    25, 10, 4, true,  '2026-08-02');

INSERT INTO ingredients VALUES
  (1, 'tomato', 'vegetable'), (2, 'onion', 'vegetable'), (3, 'garlic', 'vegetable'),
  (4, 'olive oil', 'pantry'), (5, 'flour', 'pantry'), (6, 'mozzarella', 'dairy'),
  (7, 'egg', 'dairy'), (8, 'spaghetti', 'pantry'), (9, 'chicken', 'meat'),
  (10, 'chickpeas', 'pantry'), (11, 'avocado', 'vegetable'), (12, 'lime', 'fruit'),
  (13, 'black beans', 'pantry'), (14, 'cream', 'dairy'), (15, 'butter', 'dairy'),
  (16, 'mango', 'fruit'), (17, 'yogurt', 'dairy'), (18, 'miso paste', 'pantry'),
  (19, 'tofu', 'pantry'), (20, 'eggplant', 'vegetable'), (21, 'zucchini', 'vegetable'),
  (22, 'tahini', 'pantry'), (23, 'lamb', 'meat'), (24, 'cumin', 'spice'),
  (25, 'tortilla', 'pantry'), (26, 'sugar', 'pantry'), (27, 'mascarpone', 'dairy'),
  (28, 'rice', 'pantry');

INSERT INTO recipe_ingredients VALUES
  (1, 5, 300, 'g'), (1, 1, 4, 'pc'), (1, 6, 200, 'g'), (1, 4, 2, 'tbsp'),
  (2, 8, 200, 'g'), (2, 7, 3, 'pc'), (2, 3, 1, 'clove'),
  (3, 27, 500, 'g'), (3, 7, 4, 'pc'), (3, 26, 100, 'g'),
  (4, 9, 500, 'g'), (4, 25, 8, 'pc'), (4, 12, 2, 'pc'), (4, 2, 1, 'pc'),
  (5, 11, 3, 'pc'), (5, 12, 1, 'pc'), (5, 2, 0.5, 'pc'), (5, 1, 1, 'pc'),
  (6, 13, 400, 'g'), (6, 2, 1, 'pc'), (6, 3, 3, 'clove'), (6, 24, 2, 'tsp'),
  (7, 10, 400, 'g'), (7, 1, 3, 'pc'), (7, 2, 2, 'pc'), (7, 3, 4, 'clove'), (7, 24, 2, 'tsp'),
  (8, 9, 600, 'g'), (8, 15, 60, 'g'), (8, 14, 150, 'ml'), (8, 1, 4, 'pc'), (8, 3, 3, 'clove'),
  (9, 16, 2, 'pc'), (9, 17, 300, 'g'), (9, 26, 1, 'tbsp'),
  (10, 18, 3, 'tbsp'), (10, 19, 150, 'g'),
  (11, 9, 500, 'g'), (11, 5, 80, 'g'), (11, 7, 2, 'pc'), (11, 28, 300, 'g'), (11, 2, 2, 'pc'),
  (12, 20, 1, 'pc'), (12, 21, 2, 'pc'), (12, 1, 5, 'pc'), (12, 3, 3, 'clove'), (12, 4, 3, 'tbsp'),
  (13, 2, 6, 'pc'), (13, 15, 50, 'g'), (13, 5, 20, 'g'),
  (14, 14, 500, 'ml'), (14, 7, 5, 'pc'), (14, 26, 120, 'g'),
  (15, 10, 400, 'g'), (15, 22, 4, 'tbsp'), (15, 3, 2, 'clove'), (15, 4, 2, 'tbsp'),
  (16, 1, 6, 'pc'), (16, 7, 5, 'pc'), (16, 2, 1, 'pc'), (16, 24, 1, 'tsp'),
  (17, 23, 500, 'g'), (17, 2, 1, 'pc'), (17, 24, 2, 'tsp'), (17, 3, 2, 'clove'),
  (18, 10, 300, 'g'), (18, 25, 4, 'pc'), (18, 22, 2, 'tbsp'), (18, 3, 2, 'clove');

-- A deterministic spread of 1-5 star ratings over the autumn.
INSERT INTO ratings (recipe_id, stars, rated_on)
SELECT r.id,
       3 + ((r.id * 7 + n * 5) % 3) - (CASE WHEN (r.id + n) % 11 = 0 THEN 2 ELSE 0 END),
       date '2026-09-01' + ((r.id * 13 + n * 3) % 90)
FROM recipes r, generate_series(1, 6 + r.id % 5) AS n;

ANALYZE;

DROP ROLE IF EXISTS recipes_ro;
CREATE ROLE recipes_ro LOGIN PASSWORD 'recipes';
GRANT pg_read_all_data TO recipes_ro;
