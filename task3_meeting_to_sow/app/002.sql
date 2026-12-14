ALTER TABLE projects ADD COLUMN currency TEXT NOT NULL DEFAULT 'USD' CHECK(currency IN ('USD','INR'));
ALTER TABLE projects ADD COLUMN hourly_rate REAL;
