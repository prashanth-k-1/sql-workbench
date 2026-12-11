DROP DATABASE IF EXISTS zz_feat; CREATE DATABASE zz_feat; USE zz_feat;
CREATE TABLE customers(id INT PRIMARY KEY AUTO_INCREMENT, name VARCHAR(50), city VARCHAR(30));
CREATE TABLE orders(id INT PRIMARY KEY AUTO_INCREMENT, customer_id INT, amount DECIMAL(8,2), FOREIGN KEY (customer_id) REFERENCES customers(id));
CREATE TABLE notes(txt VARCHAR(20));
INSERT INTO customers(name,city) VALUES ('Ravi','Hyd'),('Anu','Blr'),('Sam','Chn'),('Lee','Hyd');
INSERT INTO orders(customer_id,amount) VALUES (1,100),(1,250),(2,80);
INSERT INTO notes VALUES ('a'),('b');
CREATE VIEW big_orders AS SELECT * FROM orders WHERE amount > 90;
CREATE PROCEDURE p_count() SELECT COUNT(*) FROM customers;
CREATE TRIGGER trg_city BEFORE INSERT ON customers FOR EACH ROW SET NEW.city = UPPER(NEW.city);

-- test-only: JSON / spatial / BLOB values for the value viewer
USE zz_feat;
CREATE TABLE docs (id INT PRIMARY KEY, info JSON, place POINT, area POLYGON, raw BLOB);
INSERT INTO docs VALUES (1, '{"x": 1, "tags": ["a","b"], "inner": {"ok": true}}', ST_GeomFromText('POINT(78.4 17.4)'),
  ST_GeomFromText('POLYGON((0 0,10 0,10 5,0 5,0 0))'), X'010203'), (2, NULL, NULL, NULL, NULL);
