-- Run once as a Postgres superuser / DBA, in the database the app will use:
--   psql -h <db-host> -U postgres -d <database> -v app_password="'...'" -v reporting_password="'...'" -f setup.sql
--
-- Creates:
--   visionpark            login role that owns the schema; the app connects as this role
--   visionpark_reporting  read-only login role for Excel / Power BI
--   schema visionpark     every table and view of the app (the app migrates it on start-up)

CREATE ROLE visionpark LOGIN PASSWORD :app_password;
CREATE ROLE visionpark_reporting LOGIN PASSWORD :reporting_password;

CREATE SCHEMA visionpark AUTHORIZATION visionpark;

-- Reporting: may read everything in the schema, now and in the future (views are created by the app).
GRANT USAGE ON SCHEMA visionpark TO visionpark_reporting;
ALTER DEFAULT PRIVILEGES FOR ROLE visionpark IN SCHEMA visionpark GRANT SELECT ON TABLES TO visionpark_reporting;
ALTER ROLE visionpark_reporting SET search_path = visionpark;
ALTER ROLE visionpark SET search_path = visionpark;

-- Keep other schemas private from the app roles (adjust if your server has different defaults).
REVOKE CREATE ON SCHEMA public FROM visionpark, visionpark_reporting;
