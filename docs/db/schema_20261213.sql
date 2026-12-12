--
-- PostgreSQL database dump
--

\restrict LDmqwEGdJG3RNdLtJW1ca38jbd1QY66ubmVnNbVUiei3THpnvCEG6x1CTIG4MDI

-- Dumped from database version 17.7
-- Dumped by pg_dump version 17.7

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET transaction_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: api_data; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA api_data;


--
-- Name: api_generation; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA api_generation;


--
-- Name: api_generation_ewp_live; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA api_generation_ewp_live;


--
-- Name: api_generation_iwest_history; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA api_generation_iwest_history;


--
-- Name: api_generation_iwest_live; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA api_generation_iwest_live;


--
-- Name: api_generation_iwest_recovery; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA api_generation_iwest_recovery;


--
-- Name: api_generation_iwest_repair_20261127; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA api_generation_iwest_repair_20261127;


--
-- Name: api_generation_koen_history; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA api_generation_koen_history;


--
-- Name: api_generation_koen_live; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA api_generation_koen_live;


--
-- Name: api_generation_koen_repair_20261127; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA api_generation_koen_repair_20261127;


--
-- Name: api_generation_komipo_history; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA api_generation_komipo_history;


--
-- Name: api_generation_komipo_live; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA api_generation_komipo_live;


--
-- Name: api_generation_komipo_recovery; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA api_generation_komipo_recovery;


--
-- Name: api_generation_komipo_repair_20261127; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA api_generation_komipo_repair_20261127;


--
-- Name: api_generation_kospo_history; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA api_generation_kospo_history;


--
-- Name: api_generation_kospo_live; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA api_generation_kospo_live;


--
-- Name: api_generation_kospo_repair_20261127; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA api_generation_kospo_repair_20261127;


--
-- Name: api_location; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA api_location;


--
-- Name: api_market; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA api_market;


--
-- Name: api_market_smp_history; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA api_market_smp_history;


--
-- Name: api_market_smp_live; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA api_market_smp_live;


--
-- Name: api_usage; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA api_usage;


--
-- Name: api_weather; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA api_weather;


--
-- Name: forecast; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA forecast;


--
-- Name: models; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA models;


--
-- Name: ops; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA ops;


--
-- Name: settlement; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA settlement;


--
-- Name: web; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA web;


--
-- Name: sync_plant_asset(); Type: FUNCTION; Schema: api_location; Owner: -
--

CREATE FUNCTION api_location.sync_plant_asset() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
        BEGIN
          INSERT INTO api_location.assets VALUES(NEW.id,NEW.name)
          ON CONFLICT(scope_id) DO UPDATE SET name=excluded.name;
          RETURN NEW;
        END $$;


--
-- Name: sync_resource_asset(); Type: FUNCTION; Schema: api_location; Owner: -
--

CREATE FUNCTION api_location.sync_resource_asset() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
        BEGIN
          INSERT INTO api_location.assets VALUES(NEW.scope_id,coalesce(NEW.name,NEW.scope_id))
          ON CONFLICT(scope_id) DO UPDATE SET name=excluded.name;
          RETURN NEW;
        END $$;


SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: api_dataset_rows; Type: TABLE; Schema: api_data; Owner: -
--

CREATE TABLE api_data.api_dataset_rows (
    dataset text NOT NULL,
    row_number bigint NOT NULL,
    payload jsonb NOT NULL
);


--
-- Name: observations_id_seq; Type: SEQUENCE; Schema: api_data; Owner: -
--

CREATE SEQUENCE api_data.observations_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: measurements; Type: TABLE; Schema: api_generation; Owner: -
--

CREATE TABLE api_generation.measurements (
    id integer DEFAULT nextval('api_data.observations_id_seq'::regclass) NOT NULL,
    source character varying(80) NOT NULL,
    record_key character varying(200) NOT NULL,
    kind character varying(30) NOT NULL,
    scope_id character varying(80) NOT NULL,
    observed_at timestamp with time zone NOT NULL,
    issued_at timestamp with time zone,
    available_at timestamp with time zone NOT NULL,
    "values" json NOT NULL,
    is_demo boolean NOT NULL,
    collected_at timestamp with time zone NOT NULL,
    raw_value double precision GENERATED ALWAYS AS (
CASE
    WHEN (jsonb_typeof((("values")::jsonb -> 'generation_kwh'::text)) = 'number'::text) THEN (("values" ->> 'generation_kwh'::text))::double precision
    WHEN (jsonb_typeof((("values")::jsonb -> 'generation_raw'::text)) = 'number'::text) THEN (("values" ->> 'generation_raw'::text))::double precision
    WHEN (jsonb_typeof((("values")::jsonb -> 'generation_w'::text)) = 'number'::text) THEN (("values" ->> 'generation_w'::text))::double precision
    ELSE NULL::double precision
END) STORED,
    value_unit text GENERATED ALWAYS AS (
CASE
    WHEN (jsonb_typeof((("values")::jsonb -> 'generation_kwh'::text)) = 'number'::text) THEN 'kWh'::text
    WHEN (((source)::text = 'ewp_solar'::text) AND (("values" ->> 'source_dataset'::text) = '15099650'::text)) THEN 'Wh'::text
    ELSE 'unverified'::text
END) STORED,
    CONSTRAINT measurements_check CHECK ((((kind)::text = 'generation'::text) AND (NOT is_demo)))
);


--
-- Name: prices; Type: TABLE; Schema: api_market; Owner: -
--

CREATE TABLE api_market.prices (
    id integer DEFAULT nextval('api_data.observations_id_seq'::regclass) NOT NULL,
    source character varying(80) NOT NULL,
    record_key character varying(200) NOT NULL,
    kind character varying(30) NOT NULL,
    scope_id character varying(80) NOT NULL,
    observed_at timestamp with time zone NOT NULL,
    issued_at timestamp with time zone,
    available_at timestamp with time zone NOT NULL,
    "values" json NOT NULL,
    is_demo boolean NOT NULL,
    collected_at timestamp with time zone NOT NULL,
    price_krw_kwh double precision GENERATED ALWAYS AS (
CASE
    WHEN (jsonb_typeof((("values")::jsonb -> 'smp_krw_kwh'::text)) = 'number'::text) THEN (("values" ->> 'smp_krw_kwh'::text))::double precision
    ELSE NULL::double precision
END) STORED,
    CONSTRAINT prices_check CHECK ((((kind)::text = 'market'::text) AND (NOT is_demo)))
);


--
-- Name: service_forecasts; Type: TABLE; Schema: api_weather; Owner: -
--

CREATE TABLE api_weather.service_forecasts (
    id integer DEFAULT nextval('api_data.observations_id_seq'::regclass) NOT NULL,
    source character varying(80) NOT NULL,
    record_key character varying(200) NOT NULL,
    kind character varying(30) NOT NULL,
    scope_id character varying(80) NOT NULL,
    observed_at timestamp with time zone NOT NULL,
    issued_at timestamp with time zone,
    available_at timestamp with time zone NOT NULL,
    "values" json NOT NULL,
    is_demo boolean NOT NULL,
    collected_at timestamp with time zone NOT NULL,
    request_id text GENERATED ALWAYS AS (("values" ->> 'request_id'::text)) STORED,
    CONSTRAINT service_forecasts_check CHECK ((((kind)::text = 'weather_forecast'::text) AND (NOT is_demo)))
);


--
-- Name: demo_observations; Type: TABLE; Schema: ops; Owner: -
--

CREATE TABLE ops.demo_observations (
    id integer DEFAULT nextval('api_data.observations_id_seq'::regclass) NOT NULL,
    source character varying(80) NOT NULL,
    record_key character varying(200) NOT NULL,
    kind character varying(30) NOT NULL,
    scope_id character varying(80) NOT NULL,
    observed_at timestamp with time zone NOT NULL,
    issued_at timestamp with time zone,
    available_at timestamp with time zone NOT NULL,
    "values" json NOT NULL,
    is_demo boolean NOT NULL,
    collected_at timestamp with time zone NOT NULL,
    CONSTRAINT demo_observations_is_demo_check CHECK (is_demo)
);


--
-- Name: api_observations; Type: VIEW; Schema: api_data; Owner: -
--

CREATE VIEW api_data.api_observations AS
 SELECT measurements.id,
    measurements.source,
    measurements.record_key,
    measurements.kind,
    measurements.scope_id,
    measurements.observed_at,
    measurements.issued_at,
    measurements.available_at,
    measurements."values",
    measurements.is_demo,
    measurements.collected_at
   FROM api_generation.measurements
UNION ALL
 SELECT prices.id,
    prices.source,
    prices.record_key,
    prices.kind,
    prices.scope_id,
    prices.observed_at,
    prices.issued_at,
    prices.available_at,
    prices."values",
    prices.is_demo,
    prices.collected_at
   FROM api_market.prices
UNION ALL
 SELECT service_forecasts.id,
    service_forecasts.source,
    service_forecasts.record_key,
    service_forecasts.kind,
    service_forecasts.scope_id,
    service_forecasts.observed_at,
    service_forecasts.issued_at,
    service_forecasts.available_at,
    service_forecasts."values",
    service_forecasts.is_demo,
    service_forecasts.collected_at
   FROM api_weather.service_forecasts
UNION ALL
 SELECT demo_observations.id,
    demo_observations.source,
    demo_observations.record_key,
    demo_observations.kind,
    demo_observations.scope_id,
    demo_observations.observed_at,
    demo_observations.issued_at,
    demo_observations.available_at,
    demo_observations."values",
    demo_observations.is_demo,
    demo_observations.collected_at
   FROM ops.demo_observations;


--
-- Name: VIEW api_observations; Type: COMMENT; Schema: api_data; Owner: -
--

COMMENT ON VIEW api_data.api_observations IS 'Read-only compatibility view over separate typed generation, market, weather and demo facts.';


--
-- Name: calls; Type: TABLE; Schema: api_generation_ewp_live; Owner: -
--

CREATE TABLE api_generation_ewp_live.calls (
    id bigint NOT NULL,
    at text,
    day text
);


--
-- Name: calls_id_seq; Type: SEQUENCE; Schema: api_generation_ewp_live; Owner: -
--

ALTER TABLE api_generation_ewp_live.calls ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME api_generation_ewp_live.calls_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: raw_responses; Type: TABLE; Schema: api_generation_ewp_live; Owner: -
--

CREATE TABLE api_generation_ewp_live.raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL
);


--
-- Name: records; Type: TABLE; Schema: api_generation_ewp_live; Owner: -
--

CREATE TABLE api_generation_ewp_live.records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: requests; Type: TABLE; Schema: api_generation_ewp_live; Owner: -
--

CREATE TABLE api_generation_ewp_live.requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text
);


--
-- Name: revisions; Type: TABLE; Schema: api_generation_ewp_live; Owner: -
--

CREATE TABLE api_generation_ewp_live.revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: calls; Type: TABLE; Schema: api_generation_iwest_history; Owner: -
--

CREATE TABLE api_generation_iwest_history.calls (
    id bigint NOT NULL,
    at text,
    day text
);


--
-- Name: calls_id_seq; Type: SEQUENCE; Schema: api_generation_iwest_history; Owner: -
--

ALTER TABLE api_generation_iwest_history.calls ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME api_generation_iwest_history.calls_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: raw_responses; Type: TABLE; Schema: api_generation_iwest_history; Owner: -
--

CREATE TABLE api_generation_iwest_history.raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL
);


--
-- Name: records; Type: TABLE; Schema: api_generation_iwest_history; Owner: -
--

CREATE TABLE api_generation_iwest_history.records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: requests; Type: TABLE; Schema: api_generation_iwest_history; Owner: -
--

CREATE TABLE api_generation_iwest_history.requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text
);


--
-- Name: revisions; Type: TABLE; Schema: api_generation_iwest_history; Owner: -
--

CREATE TABLE api_generation_iwest_history.revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: calls; Type: TABLE; Schema: api_generation_iwest_live; Owner: -
--

CREATE TABLE api_generation_iwest_live.calls (
    id bigint NOT NULL,
    at text,
    day text
);


--
-- Name: calls_id_seq; Type: SEQUENCE; Schema: api_generation_iwest_live; Owner: -
--

ALTER TABLE api_generation_iwest_live.calls ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME api_generation_iwest_live.calls_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: raw_responses; Type: TABLE; Schema: api_generation_iwest_live; Owner: -
--

CREATE TABLE api_generation_iwest_live.raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL
);


--
-- Name: records; Type: TABLE; Schema: api_generation_iwest_live; Owner: -
--

CREATE TABLE api_generation_iwest_live.records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: requests; Type: TABLE; Schema: api_generation_iwest_live; Owner: -
--

CREATE TABLE api_generation_iwest_live.requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text
);


--
-- Name: revisions; Type: TABLE; Schema: api_generation_iwest_live; Owner: -
--

CREATE TABLE api_generation_iwest_live.revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: calls; Type: TABLE; Schema: api_generation_iwest_recovery; Owner: -
--

CREATE TABLE api_generation_iwest_recovery.calls (
    id bigint NOT NULL,
    at text,
    day text
);


--
-- Name: calls_id_seq; Type: SEQUENCE; Schema: api_generation_iwest_recovery; Owner: -
--

ALTER TABLE api_generation_iwest_recovery.calls ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME api_generation_iwest_recovery.calls_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: raw_responses; Type: TABLE; Schema: api_generation_iwest_recovery; Owner: -
--

CREATE TABLE api_generation_iwest_recovery.raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL
);


--
-- Name: records; Type: TABLE; Schema: api_generation_iwest_recovery; Owner: -
--

CREATE TABLE api_generation_iwest_recovery.records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: requests; Type: TABLE; Schema: api_generation_iwest_recovery; Owner: -
--

CREATE TABLE api_generation_iwest_recovery.requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text
);


--
-- Name: revisions; Type: TABLE; Schema: api_generation_iwest_recovery; Owner: -
--

CREATE TABLE api_generation_iwest_recovery.revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: calls; Type: TABLE; Schema: api_generation_iwest_repair_20261127; Owner: -
--

CREATE TABLE api_generation_iwest_repair_20261127.calls (
    id bigint NOT NULL,
    at text,
    day text
);


--
-- Name: calls_id_seq; Type: SEQUENCE; Schema: api_generation_iwest_repair_20261127; Owner: -
--

ALTER TABLE api_generation_iwest_repair_20261127.calls ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME api_generation_iwest_repair_20261127.calls_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: raw_responses; Type: TABLE; Schema: api_generation_iwest_repair_20261127; Owner: -
--

CREATE TABLE api_generation_iwest_repair_20261127.raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL
);


--
-- Name: records; Type: TABLE; Schema: api_generation_iwest_repair_20261127; Owner: -
--

CREATE TABLE api_generation_iwest_repair_20261127.records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: requests; Type: TABLE; Schema: api_generation_iwest_repair_20261127; Owner: -
--

CREATE TABLE api_generation_iwest_repair_20261127.requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text
);


--
-- Name: revisions; Type: TABLE; Schema: api_generation_iwest_repair_20261127; Owner: -
--

CREATE TABLE api_generation_iwest_repair_20261127.revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: calls; Type: TABLE; Schema: api_generation_koen_history; Owner: -
--

CREATE TABLE api_generation_koen_history.calls (
    id bigint NOT NULL,
    at text,
    day text
);


--
-- Name: calls_id_seq; Type: SEQUENCE; Schema: api_generation_koen_history; Owner: -
--

ALTER TABLE api_generation_koen_history.calls ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME api_generation_koen_history.calls_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: raw_responses; Type: TABLE; Schema: api_generation_koen_history; Owner: -
--

CREATE TABLE api_generation_koen_history.raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL
);


--
-- Name: records; Type: TABLE; Schema: api_generation_koen_history; Owner: -
--

CREATE TABLE api_generation_koen_history.records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: requests; Type: TABLE; Schema: api_generation_koen_history; Owner: -
--

CREATE TABLE api_generation_koen_history.requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text
);


--
-- Name: revisions; Type: TABLE; Schema: api_generation_koen_history; Owner: -
--

CREATE TABLE api_generation_koen_history.revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: calls; Type: TABLE; Schema: api_generation_koen_live; Owner: -
--

CREATE TABLE api_generation_koen_live.calls (
    id bigint NOT NULL,
    at text,
    day text
);


--
-- Name: calls_id_seq; Type: SEQUENCE; Schema: api_generation_koen_live; Owner: -
--

ALTER TABLE api_generation_koen_live.calls ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME api_generation_koen_live.calls_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: raw_responses; Type: TABLE; Schema: api_generation_koen_live; Owner: -
--

CREATE TABLE api_generation_koen_live.raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL
);


--
-- Name: records; Type: TABLE; Schema: api_generation_koen_live; Owner: -
--

CREATE TABLE api_generation_koen_live.records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: requests; Type: TABLE; Schema: api_generation_koen_live; Owner: -
--

CREATE TABLE api_generation_koen_live.requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text
);


--
-- Name: revisions; Type: TABLE; Schema: api_generation_koen_live; Owner: -
--

CREATE TABLE api_generation_koen_live.revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: calls; Type: TABLE; Schema: api_generation_koen_repair_20261127; Owner: -
--

CREATE TABLE api_generation_koen_repair_20261127.calls (
    id bigint NOT NULL,
    at text,
    day text
);


--
-- Name: calls_id_seq; Type: SEQUENCE; Schema: api_generation_koen_repair_20261127; Owner: -
--

ALTER TABLE api_generation_koen_repair_20261127.calls ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME api_generation_koen_repair_20261127.calls_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: raw_responses; Type: TABLE; Schema: api_generation_koen_repair_20261127; Owner: -
--

CREATE TABLE api_generation_koen_repair_20261127.raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL
);


--
-- Name: records; Type: TABLE; Schema: api_generation_koen_repair_20261127; Owner: -
--

CREATE TABLE api_generation_koen_repair_20261127.records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: requests; Type: TABLE; Schema: api_generation_koen_repair_20261127; Owner: -
--

CREATE TABLE api_generation_koen_repair_20261127.requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text
);


--
-- Name: revisions; Type: TABLE; Schema: api_generation_koen_repair_20261127; Owner: -
--

CREATE TABLE api_generation_koen_repair_20261127.revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: calls; Type: TABLE; Schema: api_generation_komipo_history; Owner: -
--

CREATE TABLE api_generation_komipo_history.calls (
    id bigint NOT NULL,
    at text,
    day text
);


--
-- Name: calls_id_seq; Type: SEQUENCE; Schema: api_generation_komipo_history; Owner: -
--

ALTER TABLE api_generation_komipo_history.calls ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME api_generation_komipo_history.calls_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: raw_responses; Type: TABLE; Schema: api_generation_komipo_history; Owner: -
--

CREATE TABLE api_generation_komipo_history.raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL
);


--
-- Name: records; Type: TABLE; Schema: api_generation_komipo_history; Owner: -
--

CREATE TABLE api_generation_komipo_history.records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: requests; Type: TABLE; Schema: api_generation_komipo_history; Owner: -
--

CREATE TABLE api_generation_komipo_history.requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text
);


--
-- Name: revisions; Type: TABLE; Schema: api_generation_komipo_history; Owner: -
--

CREATE TABLE api_generation_komipo_history.revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: calls; Type: TABLE; Schema: api_generation_komipo_live; Owner: -
--

CREATE TABLE api_generation_komipo_live.calls (
    id bigint NOT NULL,
    at text,
    day text
);


--
-- Name: calls_id_seq; Type: SEQUENCE; Schema: api_generation_komipo_live; Owner: -
--

ALTER TABLE api_generation_komipo_live.calls ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME api_generation_komipo_live.calls_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: raw_responses; Type: TABLE; Schema: api_generation_komipo_live; Owner: -
--

CREATE TABLE api_generation_komipo_live.raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL
);


--
-- Name: records; Type: TABLE; Schema: api_generation_komipo_live; Owner: -
--

CREATE TABLE api_generation_komipo_live.records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: requests; Type: TABLE; Schema: api_generation_komipo_live; Owner: -
--

CREATE TABLE api_generation_komipo_live.requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text
);


--
-- Name: revisions; Type: TABLE; Schema: api_generation_komipo_live; Owner: -
--

CREATE TABLE api_generation_komipo_live.revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: calls; Type: TABLE; Schema: api_generation_komipo_recovery; Owner: -
--

CREATE TABLE api_generation_komipo_recovery.calls (
    id bigint NOT NULL,
    at text,
    day text
);


--
-- Name: calls_id_seq; Type: SEQUENCE; Schema: api_generation_komipo_recovery; Owner: -
--

ALTER TABLE api_generation_komipo_recovery.calls ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME api_generation_komipo_recovery.calls_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: raw_responses; Type: TABLE; Schema: api_generation_komipo_recovery; Owner: -
--

CREATE TABLE api_generation_komipo_recovery.raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL
);


--
-- Name: records; Type: TABLE; Schema: api_generation_komipo_recovery; Owner: -
--

CREATE TABLE api_generation_komipo_recovery.records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: requests; Type: TABLE; Schema: api_generation_komipo_recovery; Owner: -
--

CREATE TABLE api_generation_komipo_recovery.requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text
);


--
-- Name: revisions; Type: TABLE; Schema: api_generation_komipo_recovery; Owner: -
--

CREATE TABLE api_generation_komipo_recovery.revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: calls; Type: TABLE; Schema: api_generation_komipo_repair_20261127; Owner: -
--

CREATE TABLE api_generation_komipo_repair_20261127.calls (
    id bigint NOT NULL,
    at text,
    day text
);


--
-- Name: calls_id_seq; Type: SEQUENCE; Schema: api_generation_komipo_repair_20261127; Owner: -
--

ALTER TABLE api_generation_komipo_repair_20261127.calls ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME api_generation_komipo_repair_20261127.calls_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: raw_responses; Type: TABLE; Schema: api_generation_komipo_repair_20261127; Owner: -
--

CREATE TABLE api_generation_komipo_repair_20261127.raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL
);


--
-- Name: records; Type: TABLE; Schema: api_generation_komipo_repair_20261127; Owner: -
--

CREATE TABLE api_generation_komipo_repair_20261127.records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: requests; Type: TABLE; Schema: api_generation_komipo_repair_20261127; Owner: -
--

CREATE TABLE api_generation_komipo_repair_20261127.requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text
);


--
-- Name: revisions; Type: TABLE; Schema: api_generation_komipo_repair_20261127; Owner: -
--

CREATE TABLE api_generation_komipo_repair_20261127.revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: calls; Type: TABLE; Schema: api_generation_kospo_history; Owner: -
--

CREATE TABLE api_generation_kospo_history.calls (
    id bigint NOT NULL,
    at text,
    day text
);


--
-- Name: calls_id_seq; Type: SEQUENCE; Schema: api_generation_kospo_history; Owner: -
--

ALTER TABLE api_generation_kospo_history.calls ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME api_generation_kospo_history.calls_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: raw_responses; Type: TABLE; Schema: api_generation_kospo_history; Owner: -
--

CREATE TABLE api_generation_kospo_history.raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL
);


--
-- Name: records; Type: TABLE; Schema: api_generation_kospo_history; Owner: -
--

CREATE TABLE api_generation_kospo_history.records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: requests; Type: TABLE; Schema: api_generation_kospo_history; Owner: -
--

CREATE TABLE api_generation_kospo_history.requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text
);


--
-- Name: revisions; Type: TABLE; Schema: api_generation_kospo_history; Owner: -
--

CREATE TABLE api_generation_kospo_history.revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: calls; Type: TABLE; Schema: api_generation_kospo_live; Owner: -
--

CREATE TABLE api_generation_kospo_live.calls (
    id bigint NOT NULL,
    at text,
    day text
);


--
-- Name: calls_id_seq; Type: SEQUENCE; Schema: api_generation_kospo_live; Owner: -
--

ALTER TABLE api_generation_kospo_live.calls ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME api_generation_kospo_live.calls_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: raw_responses; Type: TABLE; Schema: api_generation_kospo_live; Owner: -
--

CREATE TABLE api_generation_kospo_live.raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL
);


--
-- Name: records; Type: TABLE; Schema: api_generation_kospo_live; Owner: -
--

CREATE TABLE api_generation_kospo_live.records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: requests; Type: TABLE; Schema: api_generation_kospo_live; Owner: -
--

CREATE TABLE api_generation_kospo_live.requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text
);


--
-- Name: revisions; Type: TABLE; Schema: api_generation_kospo_live; Owner: -
--

CREATE TABLE api_generation_kospo_live.revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: calls; Type: TABLE; Schema: api_generation_kospo_repair_20261127; Owner: -
--

CREATE TABLE api_generation_kospo_repair_20261127.calls (
    id bigint NOT NULL,
    at text,
    day text
);


--
-- Name: calls_id_seq; Type: SEQUENCE; Schema: api_generation_kospo_repair_20261127; Owner: -
--

ALTER TABLE api_generation_kospo_repair_20261127.calls ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME api_generation_kospo_repair_20261127.calls_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: raw_responses; Type: TABLE; Schema: api_generation_kospo_repair_20261127; Owner: -
--

CREATE TABLE api_generation_kospo_repair_20261127.raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL
);


--
-- Name: records; Type: TABLE; Schema: api_generation_kospo_repair_20261127; Owner: -
--

CREATE TABLE api_generation_kospo_repair_20261127.records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: requests; Type: TABLE; Schema: api_generation_kospo_repair_20261127; Owner: -
--

CREATE TABLE api_generation_kospo_repair_20261127.requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text
);


--
-- Name: revisions; Type: TABLE; Schema: api_generation_kospo_repair_20261127; Owner: -
--

CREATE TABLE api_generation_kospo_repair_20261127.revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: api_location_audits; Type: TABLE; Schema: api_location; Owner: -
--

CREATE TABLE api_location.api_location_audits (
    source text NOT NULL,
    resource text NOT NULL,
    document jsonb NOT NULL,
    updated_at timestamp with time zone DEFAULT now()
);


--
-- Name: api_location_points; Type: TABLE; Schema: api_location; Owner: -
--

CREATE TABLE api_location.api_location_points (
    source text NOT NULL,
    resource text NOT NULL,
    scope_id text NOT NULL,
    latitude double precision NOT NULL,
    longitude double precision NOT NULL,
    status text NOT NULL,
    provenance jsonb NOT NULL,
    updated_at timestamp with time zone DEFAULT now(),
    CONSTRAINT collector_resource_locations_latitude_check CHECK (((latitude >= ('-90'::integer)::double precision) AND (latitude <= (90)::double precision))),
    CONSTRAINT collector_resource_locations_longitude_check CHECK (((longitude >= ('-180'::integer)::double precision) AND (longitude <= (180)::double precision)))
);


--
-- Name: api_location_sources; Type: TABLE; Schema: api_location; Owner: -
--

CREATE TABLE api_location.api_location_sources (
    sha256 text NOT NULL,
    name text NOT NULL,
    body_gzip bytea NOT NULL,
    received_at timestamp with time zone DEFAULT now()
);


--
-- Name: api_resources; Type: TABLE; Schema: api_location; Owner: -
--

CREATE TABLE api_location.api_resources (
    source text NOT NULL,
    resource text NOT NULL,
    scope_id text NOT NULL,
    name text,
    first_delivery_date text,
    last_delivery_date text,
    metadata jsonb NOT NULL,
    service_source text GENERATED ALWAYS AS (
CASE source
    WHEN 'koen'::text THEN 'koen_solar'::text
    WHEN 'kospo'::text THEN 'kospo_solar'::text
    WHEN 'komipo'::text THEN 'komipo_solar'::text
    WHEN 'iwest'::text THEN 'iwest_generation'::text
    WHEN 'ewp'::text THEN 'ewp_solar'::text
    ELSE NULL::text
END) STORED
);


--
-- Name: api_location_training; Type: VIEW; Schema: api_location; Owner: -
--

CREATE VIEW api_location.api_location_training AS
 SELECT r.source,
    r.resource,
    r.scope_id,
    r.name,
    l.latitude,
    l.longitude,
    COALESCE(l.status, 'missing'::text) AS coordinate_status,
    COALESCE(l.provenance, '{}'::jsonb) AS coordinate_provenance,
    COALESCE((((l.provenance ->> 'coordinate_source'::text) IS NOT NULL) AND COALESCE(((l.provenance ->> 'weather_join_eligible'::text))::boolean, true) AND (l.status = ANY (ARRAY['provider_coordinates'::text, 'provider_coordinates_corrected'::text, 'site_representative'::text]))), false) AS weather_join_eligible
   FROM (api_location.api_resources r
     LEFT JOIN api_location.api_location_points l USING (source, resource))
  WHERE ((r.source = ANY (ARRAY['koen'::text, 'kospo'::text, 'komipo'::text, 'iwest'::text, 'ewp'::text])) AND ((r.source <> 'iwest'::text) OR ((r.metadata ->> 'is_solar_by_name'::text) = 'true'::text)));


--
-- Name: api_plants; Type: TABLE; Schema: api_location; Owner: -
--

CREATE TABLE api_location.api_plants (
    id character varying(100) NOT NULL,
    name character varying(150) NOT NULL,
    capacity_kw numeric(16,3) NOT NULL,
    latitude double precision,
    longitude double precision,
    smp_zone character varying(10) NOT NULL,
    generation_source character varying(80) NOT NULL,
    is_demo boolean NOT NULL,
    CONSTRAINT plants_capacity_kw_check CHECK ((capacity_kw > (0)::numeric)),
    CONSTRAINT plants_latitude_check CHECK (((latitude IS NULL) OR ((latitude >= ('-90'::integer)::double precision) AND (latitude <= (90)::double precision)))),
    CONSTRAINT plants_longitude_check CHECK (((longitude IS NULL) OR ((longitude >= ('-180'::integer)::double precision) AND (longitude <= (180)::double precision)))),
    CONSTRAINT plants_smp_zone_check CHECK (((smp_zone)::text = ANY (ARRAY[('land'::character varying)::text, ('jeju'::character varying)::text])))
);


--
-- Name: assets; Type: TABLE; Schema: api_location; Owner: -
--

CREATE TABLE api_location.assets (
    scope_id text NOT NULL,
    name text NOT NULL
);


--
-- Name: providers; Type: TABLE; Schema: api_location; Owner: -
--

CREATE TABLE api_location.providers (
    api_source text NOT NULL,
    service_source text NOT NULL,
    name text NOT NULL,
    kind text NOT NULL
);


--
-- Name: api_weather_locations; Type: TABLE; Schema: api_weather; Owner: -
--

CREATE TABLE api_weather.api_weather_locations (
    location_id text NOT NULL,
    latitude double precision NOT NULL,
    longitude double precision NOT NULL,
    members jsonb NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: weather_members; Type: VIEW; Schema: api_location; Owner: -
--

CREATE VIEW api_location.weather_members AS
 SELECT DISTINCT l.location_id,
    (m.value ->> 'scope_id'::text) AS scope_id,
    COALESCE((m.value ->> 'source'::text), ''::text) AS source,
    COALESCE((m.value ->> 'resource_id'::text), ''::text) AS resource
   FROM ((api_weather.api_weather_locations l
     CROSS JOIN LATERAL jsonb_array_elements(l.members) m(value))
     JOIN api_location.assets a ON ((a.scope_id = (m.value ->> 'scope_id'::text))));


--
-- Name: calls; Type: TABLE; Schema: api_market_smp_history; Owner: -
--

CREATE TABLE api_market_smp_history.calls (
    id bigint NOT NULL,
    at text,
    day text
);


--
-- Name: calls_id_seq; Type: SEQUENCE; Schema: api_market_smp_history; Owner: -
--

ALTER TABLE api_market_smp_history.calls ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME api_market_smp_history.calls_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: raw_responses; Type: TABLE; Schema: api_market_smp_history; Owner: -
--

CREATE TABLE api_market_smp_history.raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL
);


--
-- Name: records; Type: TABLE; Schema: api_market_smp_history; Owner: -
--

CREATE TABLE api_market_smp_history.records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: requests; Type: TABLE; Schema: api_market_smp_history; Owner: -
--

CREATE TABLE api_market_smp_history.requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text
);


--
-- Name: revisions; Type: TABLE; Schema: api_market_smp_history; Owner: -
--

CREATE TABLE api_market_smp_history.revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: calls; Type: TABLE; Schema: api_market_smp_live; Owner: -
--

CREATE TABLE api_market_smp_live.calls (
    id bigint NOT NULL,
    at text,
    day text
);


--
-- Name: calls_id_seq; Type: SEQUENCE; Schema: api_market_smp_live; Owner: -
--

ALTER TABLE api_market_smp_live.calls ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME api_market_smp_live.calls_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: raw_responses; Type: TABLE; Schema: api_market_smp_live; Owner: -
--

CREATE TABLE api_market_smp_live.raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL
);


--
-- Name: records; Type: TABLE; Schema: api_market_smp_live; Owner: -
--

CREATE TABLE api_market_smp_live.records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: requests; Type: TABLE; Schema: api_market_smp_live; Owner: -
--

CREATE TABLE api_market_smp_live.requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text
);


--
-- Name: revisions; Type: TABLE; Schema: api_market_smp_live; Owner: -
--

CREATE TABLE api_market_smp_live.revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text
);


--
-- Name: blocks; Type: TABLE; Schema: api_usage; Owner: -
--

CREATE TABLE api_usage.blocks (
    source text NOT NULL,
    day text NOT NULL,
    reason text
);


--
-- Name: calls; Type: TABLE; Schema: api_usage; Owner: -
--

CREATE TABLE api_usage.calls (
    id text NOT NULL,
    source text,
    at text,
    day text
);


--
-- Name: raw_responses; Type: TABLE; Schema: api_usage; Owner: -
--

CREATE TABLE api_usage.raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL
);


--
-- Name: api_weather_calls; Type: TABLE; Schema: api_weather; Owner: -
--

CREATE TABLE api_weather.api_weather_calls (
    id bigint NOT NULL,
    at timestamp with time zone NOT NULL,
    cost double precision NOT NULL,
    mode text NOT NULL,
    status text NOT NULL
);


--
-- Name: api_weather_hourly; Type: TABLE; Schema: api_weather; Owner: -
--

CREATE TABLE api_weather.api_weather_hourly (
    request_id text NOT NULL,
    location_id text NOT NULL,
    model text NOT NULL,
    mode text NOT NULL,
    lead_days integer,
    target_at timestamp with time zone NOT NULL,
    reference_at timestamp with time zone,
    received_at timestamp with time zone NOT NULL,
    variables jsonb NOT NULL,
    units jsonb NOT NULL,
    missing_variables jsonb NOT NULL
);


--
-- Name: api_weather_requests; Type: TABLE; Schema: api_weather; Owner: -
--

CREATE TABLE api_weather.api_weather_requests (
    request_id text NOT NULL,
    task_id text,
    location_id text NOT NULL,
    model text NOT NULL,
    mode text NOT NULL,
    lead_days integer,
    requested_at timestamp with time zone NOT NULL,
    received_at timestamp with time zone NOT NULL,
    model_initialised_at timestamp with time zone,
    provider_available_at timestamp with time zone,
    params jsonb NOT NULL,
    metadata jsonb NOT NULL,
    body_gzip bytea NOT NULL,
    sha256 text NOT NULL,
    coverage jsonb NOT NULL
);


--
-- Name: api_weather_state; Type: TABLE; Schema: api_weather; Owner: -
--

CREATE TABLE api_weather.api_weather_state (
    key text NOT NULL,
    document jsonb NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: api_weather_tasks; Type: TABLE; Schema: api_weather; Owner: -
--

CREATE TABLE api_weather.api_weather_tasks (
    task_id text NOT NULL,
    location_id text NOT NULL,
    model text NOT NULL,
    lead_days integer NOT NULL,
    start_date date NOT NULL,
    end_date date NOT NULL,
    state text DEFAULT 'pending'::text NOT NULL,
    attempts integer DEFAULT 0 NOT NULL,
    due_at timestamp with time zone DEFAULT now() NOT NULL,
    request_id text,
    error text,
    coverage jsonb
);


--
-- Name: open_meteo_calls_id_seq; Type: SEQUENCE; Schema: api_weather; Owner: -
--

CREATE SEQUENCE api_weather.open_meteo_calls_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: open_meteo_calls_id_seq; Type: SEQUENCE OWNED BY; Schema: api_weather; Owner: -
--

ALTER SEQUENCE api_weather.open_meteo_calls_id_seq OWNED BY api_weather.api_weather_calls.id;


--
-- Name: forecast_auto_outputs; Type: TABLE; Schema: forecast; Owner: -
--

CREATE TABLE forecast.forecast_auto_outputs (
    id integer NOT NULL,
    run_id character varying(36) NOT NULL,
    scope_id character varying(100) NOT NULL,
    source character varying(100) NOT NULL,
    predictions json NOT NULL
);


--
-- Name: auto_forecast_outputs_id_seq; Type: SEQUENCE; Schema: forecast; Owner: -
--

CREATE SEQUENCE forecast.auto_forecast_outputs_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: auto_forecast_outputs_id_seq; Type: SEQUENCE OWNED BY; Schema: forecast; Owner: -
--

ALTER SEQUENCE forecast.auto_forecast_outputs_id_seq OWNED BY forecast.forecast_auto_outputs.id;


--
-- Name: forecast_auto_inputs; Type: TABLE; Schema: forecast; Owner: -
--

CREATE TABLE forecast.forecast_auto_inputs (
    sha256 character varying(64) NOT NULL,
    target_date date NOT NULL,
    cutoff_at timestamp with time zone NOT NULL,
    payload json NOT NULL
);


--
-- Name: forecast_auto_runs; Type: TABLE; Schema: forecast; Owner: -
--

CREATE TABLE forecast.forecast_auto_runs (
    id character varying(36) NOT NULL,
    input_sha256 character varying(64) NOT NULL,
    model_id character varying(100) NOT NULL,
    model_sha256 character varying(64) NOT NULL,
    target_date date NOT NULL,
    status character varying(30) NOT NULL,
    created_at timestamp with time zone NOT NULL,
    finished_at timestamp with time zone,
    error character varying(1000),
    coverage json NOT NULL
);


--
-- Name: forecast_auto_workers; Type: TABLE; Schema: forecast; Owner: -
--

CREATE TABLE forecast.forecast_auto_workers (
    id character varying(30) NOT NULL,
    heartbeat_at timestamp with time zone NOT NULL,
    state json NOT NULL
);


--
-- Name: forecast_lab_models; Type: TABLE; Schema: forecast; Owner: -
--

CREATE TABLE forecast.forecast_lab_models (
    id integer NOT NULL,
    experiment_id character varying(36) NOT NULL,
    model_id character varying(100) NOT NULL,
    definition json NOT NULL,
    artifact_sha256 character varying(64),
    status character varying(30) NOT NULL,
    predictions json,
    error character varying(1000)
);


--
-- Name: forecast_experiment_models_id_seq; Type: SEQUENCE; Schema: forecast; Owner: -
--

CREATE SEQUENCE forecast.forecast_experiment_models_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: forecast_experiment_models_id_seq; Type: SEQUENCE OWNED BY; Schema: forecast; Owner: -
--

ALTER SEQUENCE forecast.forecast_experiment_models_id_seq OWNED BY forecast.forecast_lab_models.id;


--
-- Name: forecast_lab_runs; Type: TABLE; Schema: forecast; Owner: -
--

CREATE TABLE forecast.forecast_lab_runs (
    id character varying(36) NOT NULL,
    scope_id character varying(100) NOT NULL,
    plant json NOT NULL,
    target_date date NOT NULL,
    input_mode character varying(30) NOT NULL,
    status character varying(30) NOT NULL,
    configuration json NOT NULL,
    input_snapshot json,
    input_sha256 character varying(64),
    cutoff_at timestamp with time zone,
    created_at timestamp with time zone NOT NULL,
    started_at timestamp with time zone,
    finished_at timestamp with time zone,
    error character varying(1000)
);


--
-- Name: forecast_lab_workers; Type: TABLE; Schema: forecast; Owner: -
--

CREATE TABLE forecast.forecast_lab_workers (
    id character varying(100) NOT NULL,
    heartbeat_at timestamp with time zone NOT NULL,
    job_id character varying(36)
);


--
-- Name: predictions; Type: TABLE; Schema: forecast; Owner: -
--

CREATE TABLE forecast.predictions (
    id integer NOT NULL,
    model_version_id integer NOT NULL,
    scope_id character varying(80) NOT NULL,
    target_at timestamp with time zone NOT NULL,
    cutoff_at timestamp with time zone NOT NULL,
    generation_kwh numeric(20,6) NOT NULL,
    created_at timestamp with time zone NOT NULL
);


--
-- Name: predictions_id_seq; Type: SEQUENCE; Schema: forecast; Owner: -
--

CREATE SEQUENCE forecast.predictions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: predictions_id_seq; Type: SEQUENCE OWNED BY; Schema: forecast; Owner: -
--

ALTER SEQUENCE forecast.predictions_id_seq OWNED BY forecast.predictions.id;


--
-- Name: model_analysis_catalog; Type: TABLE; Schema: models; Owner: -
--

CREATE TABLE models.model_analysis_catalog (
    id character varying(100) NOT NULL,
    definition json NOT NULL,
    next_variants json NOT NULL
);


--
-- Name: model_analysis_variants; Type: TABLE; Schema: models; Owner: -
--

CREATE TABLE models.model_analysis_variants (
    id character varying(100) NOT NULL,
    family character varying(100) NOT NULL,
    definition json NOT NULL,
    revision integer NOT NULL
);


--
-- Name: model_artifact_blobs; Type: TABLE; Schema: models; Owner: -
--

CREATE TABLE models.model_artifact_blobs (
    sha256 character varying(64) NOT NULL,
    content bytea NOT NULL,
    size_bytes bigint NOT NULL,
    artifact_format character varying(40) NOT NULL,
    manifest json NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT model_artifact_blobs_check CHECK (((size_bytes > 0) AND (length(content) = size_bytes))),
    CONSTRAINT model_artifact_blobs_sha256_check CHECK ((length((sha256)::text) = 64))
);


--
-- Name: model_training_runs; Type: TABLE; Schema: models; Owner: -
--

CREATE TABLE models.model_training_runs (
    id integer NOT NULL,
    status character varying(30) NOT NULL,
    cutoff_at timestamp with time zone NOT NULL,
    data_snapshot character varying(500),
    metrics json NOT NULL,
    note character varying(500) NOT NULL,
    created_at timestamp with time zone NOT NULL
);


--
-- Name: model_versions; Type: TABLE; Schema: models; Owner: -
--

CREATE TABLE models.model_versions (
    id integer NOT NULL,
    version character varying(100) NOT NULL,
    training_run_id integer,
    artifact_path character varying(500) NOT NULL,
    sha256 character varying(64) NOT NULL,
    feature_schema json NOT NULL,
    metrics json NOT NULL,
    status character varying(30) NOT NULL,
    active boolean NOT NULL,
    approved_by character varying(100),
    approved_at timestamp with time zone,
    created_at timestamp with time zone NOT NULL,
    CONSTRAINT model_versions_check CHECK (((NOT active) OR ((status)::text = 'approved'::text))),
    CONSTRAINT model_versions_status_check CHECK (((status)::text = ANY (ARRAY[('candidate'::character varying)::text, ('validated'::character varying)::text, ('approved'::character varying)::text, ('retired'::character varying)::text])))
);


--
-- Name: model_versions_id_seq; Type: SEQUENCE; Schema: models; Owner: -
--

CREATE SEQUENCE models.model_versions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: model_versions_id_seq; Type: SEQUENCE OWNED BY; Schema: models; Owner: -
--

ALTER SEQUENCE models.model_versions_id_seq OWNED BY models.model_versions.id;


--
-- Name: training_runs_id_seq; Type: SEQUENCE; Schema: models; Owner: -
--

CREATE SEQUENCE models.training_runs_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: training_runs_id_seq; Type: SEQUENCE OWNED BY; Schema: models; Owner: -
--

ALTER SEQUENCE models.training_runs_id_seq OWNED BY models.model_training_runs.id;


--
-- Name: ops_job_runs; Type: TABLE; Schema: ops; Owner: -
--

CREATE TABLE ops.ops_job_runs (
    id integer NOT NULL,
    job_key character varying(150) NOT NULL,
    job_type character varying(30) NOT NULL,
    status character varying(30) NOT NULL,
    message character varying(500) NOT NULL,
    row_count integer NOT NULL,
    started_at timestamp with time zone NOT NULL,
    finished_at timestamp with time zone
);


--
-- Name: job_runs_id_seq; Type: SEQUENCE; Schema: ops; Owner: -
--

CREATE SEQUENCE ops.job_runs_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: job_runs_id_seq; Type: SEQUENCE OWNED BY; Schema: ops; Owner: -
--

ALTER SEQUENCE ops.job_runs_id_seq OWNED BY ops.ops_job_runs.id;


--
-- Name: ops_collector_state; Type: TABLE; Schema: ops; Owner: -
--

CREATE TABLE ops.ops_collector_state (
    name text NOT NULL,
    document jsonb NOT NULL,
    updated_at timestamp with time zone DEFAULT now()
);


--
-- Name: ops_database_catalog; Type: VIEW; Schema: ops; Owner: -
--

CREATE VIEW ops.ops_database_catalog AS
 SELECT n.nspname AS schema_name,
    c.relname AS relation_name,
    (
        CASE
            WHEN (n.nspname ~~ 'api_generation_%'::text) THEN 'api_raw_generation'::text
            WHEN (n.nspname ~~ 'api_market_%'::text) THEN 'api_raw_market'::text
            WHEN (n.nspname = 'api_usage'::name) THEN 'api_raw_usage'::text
            ELSE (n.nspname)::text
        END COLLATE "default") AS domain,
        CASE c.relkind
            WHEN 'v'::"char" THEN 'view'::text
            ELSE 'table'::text
        END AS relation_type,
    (c.reltuples)::bigint AS estimated_rows,
        CASE
            WHEN (c.relkind = 'v'::"char") THEN (0)::bigint
            ELSE pg_total_relation_size((c.oid)::regclass)
        END AS total_bytes,
    obj_description(c.oid, 'pg_class'::name) AS description
   FROM (pg_class c
     JOIN pg_namespace n ON ((n.oid = c.relnamespace)))
  WHERE ((c.relkind = ANY (ARRAY['r'::"char", 'p'::"char", 'v'::"char"])) AND ((n.nspname ~~ 'api_%'::text) OR (n.nspname = ANY (ARRAY['public'::name, 'models'::name, 'forecast'::name, 'ops'::name, 'settlement'::name, 'web'::name]))));


--
-- Name: VIEW ops_database_catalog; Type: COMMENT; Schema: ops; Owner: -
--

COMMENT ON VIEW ops.ops_database_catalog IS 'Domain inventory. Row estimates are statistics, not exact counts.';


--
-- Name: ops_ingestion_history; Type: TABLE; Schema: ops; Owner: -
--

CREATE TABLE ops.ops_ingestion_history (
    namespace text NOT NULL,
    object_name text NOT NULL,
    row_count bigint NOT NULL,
    migrated_at timestamp with time zone DEFAULT now()
);


--
-- Name: alembic_version; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.alembic_version (
    version_num character varying(32) NOT NULL
);


--
-- Name: settlements; Type: TABLE; Schema: settlement; Owner: -
--

CREATE TABLE settlement.settlements (
    id integer NOT NULL,
    prediction_id integer NOT NULL,
    rule_version character varying(100) NOT NULL,
    amount_krw numeric(20,2) NOT NULL,
    is_simulation boolean NOT NULL,
    details json NOT NULL,
    created_at timestamp with time zone NOT NULL
);


--
-- Name: settlements_id_seq; Type: SEQUENCE; Schema: settlement; Owner: -
--

CREATE SEQUENCE settlement.settlements_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: settlements_id_seq; Type: SEQUENCE OWNED BY; Schema: settlement; Owner: -
--

ALTER SEQUENCE settlement.settlements_id_seq OWNED BY settlement.settlements.id;


--
-- Name: vpp_memberships; Type: TABLE; Schema: settlement; Owner: -
--

CREATE TABLE settlement.vpp_memberships (
    id integer NOT NULL,
    portfolio_id integer NOT NULL,
    plant_id character varying(100) NOT NULL,
    valid_from timestamp with time zone NOT NULL,
    valid_to timestamp with time zone,
    CONSTRAINT vpp_memberships_check CHECK (((valid_to IS NULL) OR (valid_to > valid_from)))
);


--
-- Name: vpp_memberships_id_seq; Type: SEQUENCE; Schema: settlement; Owner: -
--

CREATE SEQUENCE settlement.vpp_memberships_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: vpp_memberships_id_seq; Type: SEQUENCE OWNED BY; Schema: settlement; Owner: -
--

ALTER SEQUENCE settlement.vpp_memberships_id_seq OWNED BY settlement.vpp_memberships.id;


--
-- Name: vpp_portfolios; Type: TABLE; Schema: settlement; Owner: -
--

CREATE TABLE settlement.vpp_portfolios (
    id integer NOT NULL,
    slug character varying(100) NOT NULL,
    name character varying(150) NOT NULL,
    version character varying(50) NOT NULL,
    target_capacity_kw numeric(16,3) NOT NULL,
    is_demo boolean NOT NULL,
    CONSTRAINT vpp_portfolios_target_capacity_kw_check CHECK ((target_capacity_kw > (0)::numeric))
);


--
-- Name: vpp_portfolios_id_seq; Type: SEQUENCE; Schema: settlement; Owner: -
--

CREATE SEQUENCE settlement.vpp_portfolios_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: vpp_portfolios_id_seq; Type: SEQUENCE OWNED BY; Schema: settlement; Owner: -
--

ALTER SEQUENCE settlement.vpp_portfolios_id_seq OWNED BY settlement.vpp_portfolios.id;


--
-- Name: vpp_settlements; Type: TABLE; Schema: settlement; Owner: -
--

CREATE TABLE settlement.vpp_settlements (
    id integer NOT NULL,
    portfolio_id integer NOT NULL,
    model_version_id integer NOT NULL,
    target_at timestamp with time zone NOT NULL,
    rule_version character varying(100) NOT NULL,
    amount_krw numeric(20,2) NOT NULL,
    loss_krw numeric(20,2),
    is_simulation boolean NOT NULL,
    details json NOT NULL
);


--
-- Name: vpp_settlements_id_seq; Type: SEQUENCE; Schema: settlement; Owner: -
--

CREATE SEQUENCE settlement.vpp_settlements_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: vpp_settlements_id_seq; Type: SEQUENCE OWNED BY; Schema: settlement; Owner: -
--

ALTER SEQUENCE settlement.vpp_settlements_id_seq OWNED BY settlement.vpp_settlements.id;


--
-- Name: web_assets; Type: TABLE; Schema: web; Owner: -
--

CREATE TABLE web.web_assets (
    path character varying(512) NOT NULL,
    content bytea NOT NULL,
    content_type character varying(100) NOT NULL,
    sha256 character varying(64) NOT NULL
);


--
-- Name: api_weather_calls id; Type: DEFAULT; Schema: api_weather; Owner: -
--

ALTER TABLE ONLY api_weather.api_weather_calls ALTER COLUMN id SET DEFAULT nextval('api_weather.open_meteo_calls_id_seq'::regclass);


--
-- Name: forecast_auto_outputs id; Type: DEFAULT; Schema: forecast; Owner: -
--

ALTER TABLE ONLY forecast.forecast_auto_outputs ALTER COLUMN id SET DEFAULT nextval('forecast.auto_forecast_outputs_id_seq'::regclass);


--
-- Name: forecast_lab_models id; Type: DEFAULT; Schema: forecast; Owner: -
--

ALTER TABLE ONLY forecast.forecast_lab_models ALTER COLUMN id SET DEFAULT nextval('forecast.forecast_experiment_models_id_seq'::regclass);


--
-- Name: predictions id; Type: DEFAULT; Schema: forecast; Owner: -
--

ALTER TABLE ONLY forecast.predictions ALTER COLUMN id SET DEFAULT nextval('forecast.predictions_id_seq'::regclass);


--
-- Name: model_training_runs id; Type: DEFAULT; Schema: models; Owner: -
--

ALTER TABLE ONLY models.model_training_runs ALTER COLUMN id SET DEFAULT nextval('models.training_runs_id_seq'::regclass);


--
-- Name: model_versions id; Type: DEFAULT; Schema: models; Owner: -
--

ALTER TABLE ONLY models.model_versions ALTER COLUMN id SET DEFAULT nextval('models.model_versions_id_seq'::regclass);


--
-- Name: ops_job_runs id; Type: DEFAULT; Schema: ops; Owner: -
--

ALTER TABLE ONLY ops.ops_job_runs ALTER COLUMN id SET DEFAULT nextval('ops.job_runs_id_seq'::regclass);


--
-- Name: settlements id; Type: DEFAULT; Schema: settlement; Owner: -
--

ALTER TABLE ONLY settlement.settlements ALTER COLUMN id SET DEFAULT nextval('settlement.settlements_id_seq'::regclass);


--
-- Name: vpp_memberships id; Type: DEFAULT; Schema: settlement; Owner: -
--

ALTER TABLE ONLY settlement.vpp_memberships ALTER COLUMN id SET DEFAULT nextval('settlement.vpp_memberships_id_seq'::regclass);


--
-- Name: vpp_portfolios id; Type: DEFAULT; Schema: settlement; Owner: -
--

ALTER TABLE ONLY settlement.vpp_portfolios ALTER COLUMN id SET DEFAULT nextval('settlement.vpp_portfolios_id_seq'::regclass);


--
-- Name: vpp_settlements id; Type: DEFAULT; Schema: settlement; Owner: -
--

ALTER TABLE ONLY settlement.vpp_settlements ALTER COLUMN id SET DEFAULT nextval('settlement.vpp_settlements_id_seq'::regclass);


--
-- Name: api_dataset_rows source_dataset_rows_pkey; Type: CONSTRAINT; Schema: api_data; Owner: -
--

ALTER TABLE ONLY api_data.api_dataset_rows
    ADD CONSTRAINT source_dataset_rows_pkey PRIMARY KEY (dataset, row_number);


--
-- Name: measurements measurements_pkey; Type: CONSTRAINT; Schema: api_generation; Owner: -
--

ALTER TABLE ONLY api_generation.measurements
    ADD CONSTRAINT measurements_pkey PRIMARY KEY (id);


--
-- Name: measurements measurements_source_record_key_key; Type: CONSTRAINT; Schema: api_generation; Owner: -
--

ALTER TABLE ONLY api_generation.measurements
    ADD CONSTRAINT measurements_source_record_key_key UNIQUE (source, record_key);


--
-- Name: calls calls_pkey; Type: CONSTRAINT; Schema: api_generation_ewp_live; Owner: -
--

ALTER TABLE ONLY api_generation_ewp_live.calls
    ADD CONSTRAINT calls_pkey PRIMARY KEY (id);


--
-- Name: raw_responses raw_responses_pkey; Type: CONSTRAINT; Schema: api_generation_ewp_live; Owner: -
--

ALTER TABLE ONLY api_generation_ewp_live.raw_responses
    ADD CONSTRAINT raw_responses_pkey PRIMARY KEY (path);


--
-- Name: records records_pkey; Type: CONSTRAINT; Schema: api_generation_ewp_live; Owner: -
--

ALTER TABLE ONLY api_generation_ewp_live.records
    ADD CONSTRAINT records_pkey PRIMARY KEY (day, resource);


--
-- Name: requests requests_pkey; Type: CONSTRAINT; Schema: api_generation_ewp_live; Owner: -
--

ALTER TABLE ONLY api_generation_ewp_live.requests
    ADD CONSTRAINT requests_pkey PRIMARY KEY (id);


--
-- Name: calls calls_pkey; Type: CONSTRAINT; Schema: api_generation_iwest_history; Owner: -
--

ALTER TABLE ONLY api_generation_iwest_history.calls
    ADD CONSTRAINT calls_pkey PRIMARY KEY (id);


--
-- Name: raw_responses raw_responses_pkey; Type: CONSTRAINT; Schema: api_generation_iwest_history; Owner: -
--

ALTER TABLE ONLY api_generation_iwest_history.raw_responses
    ADD CONSTRAINT raw_responses_pkey PRIMARY KEY (path);


--
-- Name: records records_pkey; Type: CONSTRAINT; Schema: api_generation_iwest_history; Owner: -
--

ALTER TABLE ONLY api_generation_iwest_history.records
    ADD CONSTRAINT records_pkey PRIMARY KEY (day, resource);


--
-- Name: requests requests_pkey; Type: CONSTRAINT; Schema: api_generation_iwest_history; Owner: -
--

ALTER TABLE ONLY api_generation_iwest_history.requests
    ADD CONSTRAINT requests_pkey PRIMARY KEY (id);


--
-- Name: calls calls_pkey; Type: CONSTRAINT; Schema: api_generation_iwest_live; Owner: -
--

ALTER TABLE ONLY api_generation_iwest_live.calls
    ADD CONSTRAINT calls_pkey PRIMARY KEY (id);


--
-- Name: raw_responses raw_responses_pkey; Type: CONSTRAINT; Schema: api_generation_iwest_live; Owner: -
--

ALTER TABLE ONLY api_generation_iwest_live.raw_responses
    ADD CONSTRAINT raw_responses_pkey PRIMARY KEY (path);


--
-- Name: records records_pkey; Type: CONSTRAINT; Schema: api_generation_iwest_live; Owner: -
--

ALTER TABLE ONLY api_generation_iwest_live.records
    ADD CONSTRAINT records_pkey PRIMARY KEY (day, resource);


--
-- Name: requests requests_pkey; Type: CONSTRAINT; Schema: api_generation_iwest_live; Owner: -
--

ALTER TABLE ONLY api_generation_iwest_live.requests
    ADD CONSTRAINT requests_pkey PRIMARY KEY (id);


--
-- Name: calls calls_pkey; Type: CONSTRAINT; Schema: api_generation_iwest_recovery; Owner: -
--

ALTER TABLE ONLY api_generation_iwest_recovery.calls
    ADD CONSTRAINT calls_pkey PRIMARY KEY (id);


--
-- Name: raw_responses raw_responses_pkey; Type: CONSTRAINT; Schema: api_generation_iwest_recovery; Owner: -
--

ALTER TABLE ONLY api_generation_iwest_recovery.raw_responses
    ADD CONSTRAINT raw_responses_pkey PRIMARY KEY (path);


--
-- Name: records records_pkey; Type: CONSTRAINT; Schema: api_generation_iwest_recovery; Owner: -
--

ALTER TABLE ONLY api_generation_iwest_recovery.records
    ADD CONSTRAINT records_pkey PRIMARY KEY (day, resource);


--
-- Name: requests requests_pkey; Type: CONSTRAINT; Schema: api_generation_iwest_recovery; Owner: -
--

ALTER TABLE ONLY api_generation_iwest_recovery.requests
    ADD CONSTRAINT requests_pkey PRIMARY KEY (id);


--
-- Name: calls calls_pkey; Type: CONSTRAINT; Schema: api_generation_iwest_repair_20261127; Owner: -
--

ALTER TABLE ONLY api_generation_iwest_repair_20261127.calls
    ADD CONSTRAINT calls_pkey PRIMARY KEY (id);


--
-- Name: raw_responses raw_responses_pkey; Type: CONSTRAINT; Schema: api_generation_iwest_repair_20261127; Owner: -
--

ALTER TABLE ONLY api_generation_iwest_repair_20261127.raw_responses
    ADD CONSTRAINT raw_responses_pkey PRIMARY KEY (path);


--
-- Name: records records_pkey; Type: CONSTRAINT; Schema: api_generation_iwest_repair_20261127; Owner: -
--

ALTER TABLE ONLY api_generation_iwest_repair_20261127.records
    ADD CONSTRAINT records_pkey PRIMARY KEY (day, resource);


--
-- Name: requests requests_pkey; Type: CONSTRAINT; Schema: api_generation_iwest_repair_20261127; Owner: -
--

ALTER TABLE ONLY api_generation_iwest_repair_20261127.requests
    ADD CONSTRAINT requests_pkey PRIMARY KEY (id);


--
-- Name: calls calls_pkey; Type: CONSTRAINT; Schema: api_generation_koen_history; Owner: -
--

ALTER TABLE ONLY api_generation_koen_history.calls
    ADD CONSTRAINT calls_pkey PRIMARY KEY (id);


--
-- Name: raw_responses raw_responses_pkey; Type: CONSTRAINT; Schema: api_generation_koen_history; Owner: -
--

ALTER TABLE ONLY api_generation_koen_history.raw_responses
    ADD CONSTRAINT raw_responses_pkey PRIMARY KEY (path);


--
-- Name: records records_pkey; Type: CONSTRAINT; Schema: api_generation_koen_history; Owner: -
--

ALTER TABLE ONLY api_generation_koen_history.records
    ADD CONSTRAINT records_pkey PRIMARY KEY (day, resource);


--
-- Name: requests requests_pkey; Type: CONSTRAINT; Schema: api_generation_koen_history; Owner: -
--

ALTER TABLE ONLY api_generation_koen_history.requests
    ADD CONSTRAINT requests_pkey PRIMARY KEY (id);


--
-- Name: calls calls_pkey; Type: CONSTRAINT; Schema: api_generation_koen_live; Owner: -
--

ALTER TABLE ONLY api_generation_koen_live.calls
    ADD CONSTRAINT calls_pkey PRIMARY KEY (id);


--
-- Name: raw_responses raw_responses_pkey; Type: CONSTRAINT; Schema: api_generation_koen_live; Owner: -
--

ALTER TABLE ONLY api_generation_koen_live.raw_responses
    ADD CONSTRAINT raw_responses_pkey PRIMARY KEY (path);


--
-- Name: records records_pkey; Type: CONSTRAINT; Schema: api_generation_koen_live; Owner: -
--

ALTER TABLE ONLY api_generation_koen_live.records
    ADD CONSTRAINT records_pkey PRIMARY KEY (day, resource);


--
-- Name: requests requests_pkey; Type: CONSTRAINT; Schema: api_generation_koen_live; Owner: -
--

ALTER TABLE ONLY api_generation_koen_live.requests
    ADD CONSTRAINT requests_pkey PRIMARY KEY (id);


--
-- Name: calls calls_pkey; Type: CONSTRAINT; Schema: api_generation_koen_repair_20261127; Owner: -
--

ALTER TABLE ONLY api_generation_koen_repair_20261127.calls
    ADD CONSTRAINT calls_pkey PRIMARY KEY (id);


--
-- Name: raw_responses raw_responses_pkey; Type: CONSTRAINT; Schema: api_generation_koen_repair_20261127; Owner: -
--

ALTER TABLE ONLY api_generation_koen_repair_20261127.raw_responses
    ADD CONSTRAINT raw_responses_pkey PRIMARY KEY (path);


--
-- Name: records records_pkey; Type: CONSTRAINT; Schema: api_generation_koen_repair_20261127; Owner: -
--

ALTER TABLE ONLY api_generation_koen_repair_20261127.records
    ADD CONSTRAINT records_pkey PRIMARY KEY (day, resource);


--
-- Name: requests requests_pkey; Type: CONSTRAINT; Schema: api_generation_koen_repair_20261127; Owner: -
--

ALTER TABLE ONLY api_generation_koen_repair_20261127.requests
    ADD CONSTRAINT requests_pkey PRIMARY KEY (id);


--
-- Name: calls calls_pkey; Type: CONSTRAINT; Schema: api_generation_komipo_history; Owner: -
--

ALTER TABLE ONLY api_generation_komipo_history.calls
    ADD CONSTRAINT calls_pkey PRIMARY KEY (id);


--
-- Name: raw_responses raw_responses_pkey; Type: CONSTRAINT; Schema: api_generation_komipo_history; Owner: -
--

ALTER TABLE ONLY api_generation_komipo_history.raw_responses
    ADD CONSTRAINT raw_responses_pkey PRIMARY KEY (path);


--
-- Name: records records_pkey; Type: CONSTRAINT; Schema: api_generation_komipo_history; Owner: -
--

ALTER TABLE ONLY api_generation_komipo_history.records
    ADD CONSTRAINT records_pkey PRIMARY KEY (day, resource);


--
-- Name: requests requests_pkey; Type: CONSTRAINT; Schema: api_generation_komipo_history; Owner: -
--

ALTER TABLE ONLY api_generation_komipo_history.requests
    ADD CONSTRAINT requests_pkey PRIMARY KEY (id);


--
-- Name: calls calls_pkey; Type: CONSTRAINT; Schema: api_generation_komipo_live; Owner: -
--

ALTER TABLE ONLY api_generation_komipo_live.calls
    ADD CONSTRAINT calls_pkey PRIMARY KEY (id);


--
-- Name: raw_responses raw_responses_pkey; Type: CONSTRAINT; Schema: api_generation_komipo_live; Owner: -
--

ALTER TABLE ONLY api_generation_komipo_live.raw_responses
    ADD CONSTRAINT raw_responses_pkey PRIMARY KEY (path);


--
-- Name: records records_pkey; Type: CONSTRAINT; Schema: api_generation_komipo_live; Owner: -
--

ALTER TABLE ONLY api_generation_komipo_live.records
    ADD CONSTRAINT records_pkey PRIMARY KEY (day, resource);


--
-- Name: requests requests_pkey; Type: CONSTRAINT; Schema: api_generation_komipo_live; Owner: -
--

ALTER TABLE ONLY api_generation_komipo_live.requests
    ADD CONSTRAINT requests_pkey PRIMARY KEY (id);


--
-- Name: calls calls_pkey; Type: CONSTRAINT; Schema: api_generation_komipo_recovery; Owner: -
--

ALTER TABLE ONLY api_generation_komipo_recovery.calls
    ADD CONSTRAINT calls_pkey PRIMARY KEY (id);


--
-- Name: raw_responses raw_responses_pkey; Type: CONSTRAINT; Schema: api_generation_komipo_recovery; Owner: -
--

ALTER TABLE ONLY api_generation_komipo_recovery.raw_responses
    ADD CONSTRAINT raw_responses_pkey PRIMARY KEY (path);


--
-- Name: records records_pkey; Type: CONSTRAINT; Schema: api_generation_komipo_recovery; Owner: -
--

ALTER TABLE ONLY api_generation_komipo_recovery.records
    ADD CONSTRAINT records_pkey PRIMARY KEY (day, resource);


--
-- Name: requests requests_pkey; Type: CONSTRAINT; Schema: api_generation_komipo_recovery; Owner: -
--

ALTER TABLE ONLY api_generation_komipo_recovery.requests
    ADD CONSTRAINT requests_pkey PRIMARY KEY (id);


--
-- Name: calls calls_pkey; Type: CONSTRAINT; Schema: api_generation_komipo_repair_20261127; Owner: -
--

ALTER TABLE ONLY api_generation_komipo_repair_20261127.calls
    ADD CONSTRAINT calls_pkey PRIMARY KEY (id);


--
-- Name: raw_responses raw_responses_pkey; Type: CONSTRAINT; Schema: api_generation_komipo_repair_20261127; Owner: -
--

ALTER TABLE ONLY api_generation_komipo_repair_20261127.raw_responses
    ADD CONSTRAINT raw_responses_pkey PRIMARY KEY (path);


--
-- Name: records records_pkey; Type: CONSTRAINT; Schema: api_generation_komipo_repair_20261127; Owner: -
--

ALTER TABLE ONLY api_generation_komipo_repair_20261127.records
    ADD CONSTRAINT records_pkey PRIMARY KEY (day, resource);


--
-- Name: requests requests_pkey; Type: CONSTRAINT; Schema: api_generation_komipo_repair_20261127; Owner: -
--

ALTER TABLE ONLY api_generation_komipo_repair_20261127.requests
    ADD CONSTRAINT requests_pkey PRIMARY KEY (id);


--
-- Name: calls calls_pkey; Type: CONSTRAINT; Schema: api_generation_kospo_history; Owner: -
--

ALTER TABLE ONLY api_generation_kospo_history.calls
    ADD CONSTRAINT calls_pkey PRIMARY KEY (id);


--
-- Name: raw_responses raw_responses_pkey; Type: CONSTRAINT; Schema: api_generation_kospo_history; Owner: -
--

ALTER TABLE ONLY api_generation_kospo_history.raw_responses
    ADD CONSTRAINT raw_responses_pkey PRIMARY KEY (path);


--
-- Name: records records_pkey; Type: CONSTRAINT; Schema: api_generation_kospo_history; Owner: -
--

ALTER TABLE ONLY api_generation_kospo_history.records
    ADD CONSTRAINT records_pkey PRIMARY KEY (day, resource);


--
-- Name: requests requests_pkey; Type: CONSTRAINT; Schema: api_generation_kospo_history; Owner: -
--

ALTER TABLE ONLY api_generation_kospo_history.requests
    ADD CONSTRAINT requests_pkey PRIMARY KEY (id);


--
-- Name: calls calls_pkey; Type: CONSTRAINT; Schema: api_generation_kospo_live; Owner: -
--

ALTER TABLE ONLY api_generation_kospo_live.calls
    ADD CONSTRAINT calls_pkey PRIMARY KEY (id);


--
-- Name: raw_responses raw_responses_pkey; Type: CONSTRAINT; Schema: api_generation_kospo_live; Owner: -
--

ALTER TABLE ONLY api_generation_kospo_live.raw_responses
    ADD CONSTRAINT raw_responses_pkey PRIMARY KEY (path);


--
-- Name: records records_pkey; Type: CONSTRAINT; Schema: api_generation_kospo_live; Owner: -
--

ALTER TABLE ONLY api_generation_kospo_live.records
    ADD CONSTRAINT records_pkey PRIMARY KEY (day, resource);


--
-- Name: requests requests_pkey; Type: CONSTRAINT; Schema: api_generation_kospo_live; Owner: -
--

ALTER TABLE ONLY api_generation_kospo_live.requests
    ADD CONSTRAINT requests_pkey PRIMARY KEY (id);


--
-- Name: calls calls_pkey; Type: CONSTRAINT; Schema: api_generation_kospo_repair_20261127; Owner: -
--

ALTER TABLE ONLY api_generation_kospo_repair_20261127.calls
    ADD CONSTRAINT calls_pkey PRIMARY KEY (id);


--
-- Name: raw_responses raw_responses_pkey; Type: CONSTRAINT; Schema: api_generation_kospo_repair_20261127; Owner: -
--

ALTER TABLE ONLY api_generation_kospo_repair_20261127.raw_responses
    ADD CONSTRAINT raw_responses_pkey PRIMARY KEY (path);


--
-- Name: records records_pkey; Type: CONSTRAINT; Schema: api_generation_kospo_repair_20261127; Owner: -
--

ALTER TABLE ONLY api_generation_kospo_repair_20261127.records
    ADD CONSTRAINT records_pkey PRIMARY KEY (day, resource);


--
-- Name: requests requests_pkey; Type: CONSTRAINT; Schema: api_generation_kospo_repair_20261127; Owner: -
--

ALTER TABLE ONLY api_generation_kospo_repair_20261127.requests
    ADD CONSTRAINT requests_pkey PRIMARY KEY (id);


--
-- Name: assets assets_pkey; Type: CONSTRAINT; Schema: api_location; Owner: -
--

ALTER TABLE ONLY api_location.assets
    ADD CONSTRAINT assets_pkey PRIMARY KEY (scope_id);


--
-- Name: api_location_sources collector_location_sources_pkey; Type: CONSTRAINT; Schema: api_location; Owner: -
--

ALTER TABLE ONLY api_location.api_location_sources
    ADD CONSTRAINT collector_location_sources_pkey PRIMARY KEY (sha256);


--
-- Name: api_location_audits collector_resource_location_audits_pkey; Type: CONSTRAINT; Schema: api_location; Owner: -
--

ALTER TABLE ONLY api_location.api_location_audits
    ADD CONSTRAINT collector_resource_location_audits_pkey PRIMARY KEY (source, resource);


--
-- Name: api_location_points collector_resource_locations_pkey; Type: CONSTRAINT; Schema: api_location; Owner: -
--

ALTER TABLE ONLY api_location.api_location_points
    ADD CONSTRAINT collector_resource_locations_pkey PRIMARY KEY (source, resource);


--
-- Name: api_resources collector_resource_registry_pkey; Type: CONSTRAINT; Schema: api_location; Owner: -
--

ALTER TABLE ONLY api_location.api_resources
    ADD CONSTRAINT collector_resource_registry_pkey PRIMARY KEY (source, resource);


--
-- Name: api_plants plants_pkey; Type: CONSTRAINT; Schema: api_location; Owner: -
--

ALTER TABLE ONLY api_location.api_plants
    ADD CONSTRAINT plants_pkey PRIMARY KEY (id);


--
-- Name: providers providers_pkey; Type: CONSTRAINT; Schema: api_location; Owner: -
--

ALTER TABLE ONLY api_location.providers
    ADD CONSTRAINT providers_pkey PRIMARY KEY (api_source);


--
-- Name: providers providers_service_source_key; Type: CONSTRAINT; Schema: api_location; Owner: -
--

ALTER TABLE ONLY api_location.providers
    ADD CONSTRAINT providers_service_source_key UNIQUE (service_source);


--
-- Name: providers providers_service_source_kind_key; Type: CONSTRAINT; Schema: api_location; Owner: -
--

ALTER TABLE ONLY api_location.providers
    ADD CONSTRAINT providers_service_source_kind_key UNIQUE (service_source, kind);


--
-- Name: api_resources resource_provider_asset_identity; Type: CONSTRAINT; Schema: api_location; Owner: -
--

ALTER TABLE ONLY api_location.api_resources
    ADD CONSTRAINT resource_provider_asset_identity UNIQUE (service_source, scope_id);


--
-- Name: prices prices_pkey; Type: CONSTRAINT; Schema: api_market; Owner: -
--

ALTER TABLE ONLY api_market.prices
    ADD CONSTRAINT prices_pkey PRIMARY KEY (id);


--
-- Name: prices prices_source_record_key_key; Type: CONSTRAINT; Schema: api_market; Owner: -
--

ALTER TABLE ONLY api_market.prices
    ADD CONSTRAINT prices_source_record_key_key UNIQUE (source, record_key);


--
-- Name: calls calls_pkey; Type: CONSTRAINT; Schema: api_market_smp_history; Owner: -
--

ALTER TABLE ONLY api_market_smp_history.calls
    ADD CONSTRAINT calls_pkey PRIMARY KEY (id);


--
-- Name: raw_responses raw_responses_pkey; Type: CONSTRAINT; Schema: api_market_smp_history; Owner: -
--

ALTER TABLE ONLY api_market_smp_history.raw_responses
    ADD CONSTRAINT raw_responses_pkey PRIMARY KEY (path);


--
-- Name: records records_pkey; Type: CONSTRAINT; Schema: api_market_smp_history; Owner: -
--

ALTER TABLE ONLY api_market_smp_history.records
    ADD CONSTRAINT records_pkey PRIMARY KEY (day, resource);


--
-- Name: requests requests_pkey; Type: CONSTRAINT; Schema: api_market_smp_history; Owner: -
--

ALTER TABLE ONLY api_market_smp_history.requests
    ADD CONSTRAINT requests_pkey PRIMARY KEY (id);


--
-- Name: calls calls_pkey; Type: CONSTRAINT; Schema: api_market_smp_live; Owner: -
--

ALTER TABLE ONLY api_market_smp_live.calls
    ADD CONSTRAINT calls_pkey PRIMARY KEY (id);


--
-- Name: raw_responses raw_responses_pkey; Type: CONSTRAINT; Schema: api_market_smp_live; Owner: -
--

ALTER TABLE ONLY api_market_smp_live.raw_responses
    ADD CONSTRAINT raw_responses_pkey PRIMARY KEY (path);


--
-- Name: records records_pkey; Type: CONSTRAINT; Schema: api_market_smp_live; Owner: -
--

ALTER TABLE ONLY api_market_smp_live.records
    ADD CONSTRAINT records_pkey PRIMARY KEY (day, resource);


--
-- Name: requests requests_pkey; Type: CONSTRAINT; Schema: api_market_smp_live; Owner: -
--

ALTER TABLE ONLY api_market_smp_live.requests
    ADD CONSTRAINT requests_pkey PRIMARY KEY (id);


--
-- Name: blocks blocks_pkey; Type: CONSTRAINT; Schema: api_usage; Owner: -
--

ALTER TABLE ONLY api_usage.blocks
    ADD CONSTRAINT blocks_pkey PRIMARY KEY (source, day);


--
-- Name: calls calls_pkey; Type: CONSTRAINT; Schema: api_usage; Owner: -
--

ALTER TABLE ONLY api_usage.calls
    ADD CONSTRAINT calls_pkey PRIMARY KEY (id);


--
-- Name: raw_responses raw_responses_pkey; Type: CONSTRAINT; Schema: api_usage; Owner: -
--

ALTER TABLE ONLY api_usage.raw_responses
    ADD CONSTRAINT raw_responses_pkey PRIMARY KEY (path);


--
-- Name: api_weather_calls open_meteo_calls_pkey; Type: CONSTRAINT; Schema: api_weather; Owner: -
--

ALTER TABLE ONLY api_weather.api_weather_calls
    ADD CONSTRAINT open_meteo_calls_pkey PRIMARY KEY (id);


--
-- Name: api_weather_hourly open_meteo_hourly_pkey; Type: CONSTRAINT; Schema: api_weather; Owner: -
--

ALTER TABLE ONLY api_weather.api_weather_hourly
    ADD CONSTRAINT open_meteo_hourly_pkey PRIMARY KEY (request_id, target_at);


--
-- Name: api_weather_locations open_meteo_locations_pkey; Type: CONSTRAINT; Schema: api_weather; Owner: -
--

ALTER TABLE ONLY api_weather.api_weather_locations
    ADD CONSTRAINT open_meteo_locations_pkey PRIMARY KEY (location_id);


--
-- Name: api_weather_requests open_meteo_requests_pkey; Type: CONSTRAINT; Schema: api_weather; Owner: -
--

ALTER TABLE ONLY api_weather.api_weather_requests
    ADD CONSTRAINT open_meteo_requests_pkey PRIMARY KEY (request_id);


--
-- Name: api_weather_state open_meteo_state_pkey; Type: CONSTRAINT; Schema: api_weather; Owner: -
--

ALTER TABLE ONLY api_weather.api_weather_state
    ADD CONSTRAINT open_meteo_state_pkey PRIMARY KEY (key);


--
-- Name: api_weather_tasks open_meteo_tasks_pkey; Type: CONSTRAINT; Schema: api_weather; Owner: -
--

ALTER TABLE ONLY api_weather.api_weather_tasks
    ADD CONSTRAINT open_meteo_tasks_pkey PRIMARY KEY (task_id);


--
-- Name: service_forecasts service_forecasts_pkey; Type: CONSTRAINT; Schema: api_weather; Owner: -
--

ALTER TABLE ONLY api_weather.service_forecasts
    ADD CONSTRAINT service_forecasts_pkey PRIMARY KEY (id);


--
-- Name: service_forecasts service_forecasts_source_record_key_key; Type: CONSTRAINT; Schema: api_weather; Owner: -
--

ALTER TABLE ONLY api_weather.service_forecasts
    ADD CONSTRAINT service_forecasts_source_record_key_key UNIQUE (source, record_key);


--
-- Name: forecast_auto_inputs auto_forecast_inputs_pkey; Type: CONSTRAINT; Schema: forecast; Owner: -
--

ALTER TABLE ONLY forecast.forecast_auto_inputs
    ADD CONSTRAINT auto_forecast_inputs_pkey PRIMARY KEY (sha256);


--
-- Name: forecast_auto_outputs auto_forecast_outputs_pkey; Type: CONSTRAINT; Schema: forecast; Owner: -
--

ALTER TABLE ONLY forecast.forecast_auto_outputs
    ADD CONSTRAINT auto_forecast_outputs_pkey PRIMARY KEY (id);


--
-- Name: forecast_auto_outputs auto_forecast_outputs_run_id_scope_id_key; Type: CONSTRAINT; Schema: forecast; Owner: -
--

ALTER TABLE ONLY forecast.forecast_auto_outputs
    ADD CONSTRAINT auto_forecast_outputs_run_id_scope_id_key UNIQUE (run_id, scope_id);


--
-- Name: forecast_auto_runs auto_forecast_runs_input_sha256_model_sha256_model_id_key; Type: CONSTRAINT; Schema: forecast; Owner: -
--

ALTER TABLE ONLY forecast.forecast_auto_runs
    ADD CONSTRAINT auto_forecast_runs_input_sha256_model_sha256_model_id_key UNIQUE (input_sha256, model_sha256, model_id);


--
-- Name: forecast_auto_runs auto_forecast_runs_pkey; Type: CONSTRAINT; Schema: forecast; Owner: -
--

ALTER TABLE ONLY forecast.forecast_auto_runs
    ADD CONSTRAINT auto_forecast_runs_pkey PRIMARY KEY (id);


--
-- Name: forecast_auto_workers auto_forecast_workers_pkey; Type: CONSTRAINT; Schema: forecast; Owner: -
--

ALTER TABLE ONLY forecast.forecast_auto_workers
    ADD CONSTRAINT auto_forecast_workers_pkey PRIMARY KEY (id);


--
-- Name: forecast_lab_models forecast_experiment_models_experiment_id_model_id_key; Type: CONSTRAINT; Schema: forecast; Owner: -
--

ALTER TABLE ONLY forecast.forecast_lab_models
    ADD CONSTRAINT forecast_experiment_models_experiment_id_model_id_key UNIQUE (experiment_id, model_id);


--
-- Name: forecast_lab_models forecast_experiment_models_pkey; Type: CONSTRAINT; Schema: forecast; Owner: -
--

ALTER TABLE ONLY forecast.forecast_lab_models
    ADD CONSTRAINT forecast_experiment_models_pkey PRIMARY KEY (id);


--
-- Name: forecast_lab_runs forecast_experiments_pkey; Type: CONSTRAINT; Schema: forecast; Owner: -
--

ALTER TABLE ONLY forecast.forecast_lab_runs
    ADD CONSTRAINT forecast_experiments_pkey PRIMARY KEY (id);


--
-- Name: forecast_lab_workers prediction_lab_workers_pkey; Type: CONSTRAINT; Schema: forecast; Owner: -
--

ALTER TABLE ONLY forecast.forecast_lab_workers
    ADD CONSTRAINT prediction_lab_workers_pkey PRIMARY KEY (id);


--
-- Name: predictions predictions_model_version_id_scope_id_target_at_cutoff_at_key; Type: CONSTRAINT; Schema: forecast; Owner: -
--

ALTER TABLE ONLY forecast.predictions
    ADD CONSTRAINT predictions_model_version_id_scope_id_target_at_cutoff_at_key UNIQUE (model_version_id, scope_id, target_at, cutoff_at);


--
-- Name: predictions predictions_pkey; Type: CONSTRAINT; Schema: forecast; Owner: -
--

ALTER TABLE ONLY forecast.predictions
    ADD CONSTRAINT predictions_pkey PRIMARY KEY (id);


--
-- Name: model_analysis_catalog model_analysis_catalog_pkey; Type: CONSTRAINT; Schema: models; Owner: -
--

ALTER TABLE ONLY models.model_analysis_catalog
    ADD CONSTRAINT model_analysis_catalog_pkey PRIMARY KEY (id);


--
-- Name: model_analysis_variants model_analysis_variants_pkey; Type: CONSTRAINT; Schema: models; Owner: -
--

ALTER TABLE ONLY models.model_analysis_variants
    ADD CONSTRAINT model_analysis_variants_pkey PRIMARY KEY (id);


--
-- Name: model_artifact_blobs model_artifact_blobs_pkey; Type: CONSTRAINT; Schema: models; Owner: -
--

ALTER TABLE ONLY models.model_artifact_blobs
    ADD CONSTRAINT model_artifact_blobs_pkey PRIMARY KEY (sha256);


--
-- Name: model_versions model_identity; Type: CONSTRAINT; Schema: models; Owner: -
--

ALTER TABLE ONLY models.model_versions
    ADD CONSTRAINT model_identity UNIQUE (version, sha256);


--
-- Name: model_versions model_versions_pkey; Type: CONSTRAINT; Schema: models; Owner: -
--

ALTER TABLE ONLY models.model_versions
    ADD CONSTRAINT model_versions_pkey PRIMARY KEY (id);


--
-- Name: model_versions model_versions_version_key; Type: CONSTRAINT; Schema: models; Owner: -
--

ALTER TABLE ONLY models.model_versions
    ADD CONSTRAINT model_versions_version_key UNIQUE (version);


--
-- Name: model_training_runs training_runs_pkey; Type: CONSTRAINT; Schema: models; Owner: -
--

ALTER TABLE ONLY models.model_training_runs
    ADD CONSTRAINT training_runs_pkey PRIMARY KEY (id);


--
-- Name: ops_ingestion_history collector_migrations_pkey; Type: CONSTRAINT; Schema: ops; Owner: -
--

ALTER TABLE ONLY ops.ops_ingestion_history
    ADD CONSTRAINT collector_migrations_pkey PRIMARY KEY (namespace, object_name);


--
-- Name: ops_collector_state collector_runtime_state_pkey; Type: CONSTRAINT; Schema: ops; Owner: -
--

ALTER TABLE ONLY ops.ops_collector_state
    ADD CONSTRAINT collector_runtime_state_pkey PRIMARY KEY (name);


--
-- Name: demo_observations demo_observations_pkey; Type: CONSTRAINT; Schema: ops; Owner: -
--

ALTER TABLE ONLY ops.demo_observations
    ADD CONSTRAINT demo_observations_pkey PRIMARY KEY (id);


--
-- Name: demo_observations demo_observations_source_record_key_key; Type: CONSTRAINT; Schema: ops; Owner: -
--

ALTER TABLE ONLY ops.demo_observations
    ADD CONSTRAINT demo_observations_source_record_key_key UNIQUE (source, record_key);


--
-- Name: ops_job_runs job_runs_job_key_key; Type: CONSTRAINT; Schema: ops; Owner: -
--

ALTER TABLE ONLY ops.ops_job_runs
    ADD CONSTRAINT job_runs_job_key_key UNIQUE (job_key);


--
-- Name: ops_job_runs job_runs_pkey; Type: CONSTRAINT; Schema: ops; Owner: -
--

ALTER TABLE ONLY ops.ops_job_runs
    ADD CONSTRAINT job_runs_pkey PRIMARY KEY (id);


--
-- Name: alembic_version alembic_version_pkc; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.alembic_version
    ADD CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num);


--
-- Name: settlements settlements_pkey; Type: CONSTRAINT; Schema: settlement; Owner: -
--

ALTER TABLE ONLY settlement.settlements
    ADD CONSTRAINT settlements_pkey PRIMARY KEY (id);


--
-- Name: settlements settlements_prediction_id_rule_version_key; Type: CONSTRAINT; Schema: settlement; Owner: -
--

ALTER TABLE ONLY settlement.settlements
    ADD CONSTRAINT settlements_prediction_id_rule_version_key UNIQUE (prediction_id, rule_version);


--
-- Name: vpp_memberships vpp_memberships_pkey; Type: CONSTRAINT; Schema: settlement; Owner: -
--

ALTER TABLE ONLY settlement.vpp_memberships
    ADD CONSTRAINT vpp_memberships_pkey PRIMARY KEY (id);


--
-- Name: vpp_memberships vpp_memberships_portfolio_id_plant_id_valid_from_key; Type: CONSTRAINT; Schema: settlement; Owner: -
--

ALTER TABLE ONLY settlement.vpp_memberships
    ADD CONSTRAINT vpp_memberships_portfolio_id_plant_id_valid_from_key UNIQUE (portfolio_id, plant_id, valid_from);


--
-- Name: vpp_portfolios vpp_portfolios_pkey; Type: CONSTRAINT; Schema: settlement; Owner: -
--

ALTER TABLE ONLY settlement.vpp_portfolios
    ADD CONSTRAINT vpp_portfolios_pkey PRIMARY KEY (id);


--
-- Name: vpp_portfolios vpp_portfolios_slug_version_key; Type: CONSTRAINT; Schema: settlement; Owner: -
--

ALTER TABLE ONLY settlement.vpp_portfolios
    ADD CONSTRAINT vpp_portfolios_slug_version_key UNIQUE (slug, version);


--
-- Name: vpp_settlements vpp_settlements_pkey; Type: CONSTRAINT; Schema: settlement; Owner: -
--

ALTER TABLE ONLY settlement.vpp_settlements
    ADD CONSTRAINT vpp_settlements_pkey PRIMARY KEY (id);


--
-- Name: vpp_settlements vpp_settlements_portfolio_id_model_version_id_target_at_rul_key; Type: CONSTRAINT; Schema: settlement; Owner: -
--

ALTER TABLE ONLY settlement.vpp_settlements
    ADD CONSTRAINT vpp_settlements_portfolio_id_model_version_id_target_at_rul_key UNIQUE (portfolio_id, model_version_id, target_at, rule_version);


--
-- Name: web_assets web_assets_pkey; Type: CONSTRAINT; Schema: web; Owner: -
--

ALTER TABLE ONLY web.web_assets
    ADD CONSTRAINT web_assets_pkey PRIMARY KEY (path);


--
-- Name: measurements_scope_time; Type: INDEX; Schema: api_generation; Owner: -
--

CREATE INDEX measurements_scope_time ON api_generation.measurements USING btree (scope_id, source, observed_at) INCLUDE (available_at, collected_at);


--
-- Name: measurements_source_time; Type: INDEX; Schema: api_generation; Owner: -
--

CREATE INDEX measurements_source_time ON api_generation.measurements USING btree (source, observed_at);


--
-- Name: prices_scope_time; Type: INDEX; Schema: api_market; Owner: -
--

CREATE INDEX prices_scope_time ON api_market.prices USING btree (scope_id, source, observed_at) INCLUDE (available_at, collected_at);


--
-- Name: prices_source_time; Type: INDEX; Schema: api_market; Owner: -
--

CREATE INDEX prices_source_time ON api_market.prices USING btree (source, observed_at);


--
-- Name: source_call_time; Type: INDEX; Schema: api_usage; Owner: -
--

CREATE UNIQUE INDEX source_call_time ON api_usage.calls USING btree (source, at);


--
-- Name: source_day; Type: INDEX; Schema: api_usage; Owner: -
--

CREATE INDEX source_day ON api_usage.calls USING btree (source, day);


--
-- Name: ix_open_meteo_web_summary; Type: INDEX; Schema: api_weather; Owner: -
--

CREATE INDEX ix_open_meteo_web_summary ON api_weather.api_weather_hourly USING btree (model, mode) INCLUDE (target_at, received_at);


--
-- Name: open_meteo_calls_at; Type: INDEX; Schema: api_weather; Owner: -
--

CREATE INDEX open_meteo_calls_at ON api_weather.api_weather_calls USING btree (at);


--
-- Name: open_meteo_hourly_target; Type: INDEX; Schema: api_weather; Owner: -
--

CREATE INDEX open_meteo_hourly_target ON api_weather.api_weather_hourly USING btree (location_id, model, target_at);


--
-- Name: open_meteo_requests_live; Type: INDEX; Schema: api_weather; Owner: -
--

CREATE INDEX open_meteo_requests_live ON api_weather.api_weather_requests USING btree (mode, model, received_at);


--
-- Name: open_meteo_tasks_due; Type: INDEX; Schema: api_weather; Owner: -
--

CREATE INDEX open_meteo_tasks_due ON api_weather.api_weather_tasks USING btree (state, due_at, start_date);


--
-- Name: service_forecasts_scope_time; Type: INDEX; Schema: api_weather; Owner: -
--

CREATE INDEX service_forecasts_scope_time ON api_weather.service_forecasts USING btree (scope_id, source, observed_at) INCLUDE (available_at, collected_at);


--
-- Name: service_forecasts_source_time; Type: INDEX; Schema: api_weather; Owner: -
--

CREATE INDEX service_forecasts_source_time ON api_weather.service_forecasts USING btree (source, observed_at);


--
-- Name: ix_auto_forecast_inputs_target_date; Type: INDEX; Schema: forecast; Owner: -
--

CREATE INDEX ix_auto_forecast_inputs_target_date ON forecast.forecast_auto_inputs USING btree (target_date);


--
-- Name: ix_auto_forecast_outputs_run_id; Type: INDEX; Schema: forecast; Owner: -
--

CREATE INDEX ix_auto_forecast_outputs_run_id ON forecast.forecast_auto_outputs USING btree (run_id);


--
-- Name: ix_auto_forecast_outputs_scope_id; Type: INDEX; Schema: forecast; Owner: -
--

CREATE INDEX ix_auto_forecast_outputs_scope_id ON forecast.forecast_auto_outputs USING btree (scope_id);


--
-- Name: ix_auto_forecast_runs_target_date; Type: INDEX; Schema: forecast; Owner: -
--

CREATE INDEX ix_auto_forecast_runs_target_date ON forecast.forecast_auto_runs USING btree (target_date);


--
-- Name: ix_forecast_experiment_models_experiment_id; Type: INDEX; Schema: forecast; Owner: -
--

CREATE INDEX ix_forecast_experiment_models_experiment_id ON forecast.forecast_lab_models USING btree (experiment_id);


--
-- Name: ix_forecast_experiments_scope_id; Type: INDEX; Schema: forecast; Owner: -
--

CREATE INDEX ix_forecast_experiments_scope_id ON forecast.forecast_lab_runs USING btree (scope_id);


--
-- Name: ix_predictions_scope_id; Type: INDEX; Schema: forecast; Owner: -
--

CREATE INDEX ix_predictions_scope_id ON forecast.predictions USING btree (scope_id);


--
-- Name: ix_predictions_target_at; Type: INDEX; Schema: forecast; Owner: -
--

CREATE INDEX ix_predictions_target_at ON forecast.predictions USING btree (target_at);


--
-- Name: ix_model_analysis_variants_family; Type: INDEX; Schema: models; Owner: -
--

CREATE INDEX ix_model_analysis_variants_family ON models.model_analysis_variants USING btree (family);


--
-- Name: uq_single_active_model; Type: INDEX; Schema: models; Owner: -
--

CREATE UNIQUE INDEX uq_single_active_model ON models.model_versions USING btree (active) WHERE active;


--
-- Name: demo_observations_scope_time; Type: INDEX; Schema: ops; Owner: -
--

CREATE INDEX demo_observations_scope_time ON ops.demo_observations USING btree (scope_id, source, observed_at) INCLUDE (available_at, collected_at);


--
-- Name: demo_observations_source_time; Type: INDEX; Schema: ops; Owner: -
--

CREATE INDEX demo_observations_source_time ON ops.demo_observations USING btree (source, observed_at);


--
-- Name: ix_vpp_memberships_plant_id; Type: INDEX; Schema: settlement; Owner: -
--

CREATE INDEX ix_vpp_memberships_plant_id ON settlement.vpp_memberships USING btree (plant_id);


--
-- Name: ix_vpp_memberships_portfolio_id; Type: INDEX; Schema: settlement; Owner: -
--

CREATE INDEX ix_vpp_memberships_portfolio_id ON settlement.vpp_memberships USING btree (portfolio_id);


--
-- Name: ix_vpp_settlements_portfolio_id; Type: INDEX; Schema: settlement; Owner: -
--

CREATE INDEX ix_vpp_settlements_portfolio_id ON settlement.vpp_settlements USING btree (portfolio_id);


--
-- Name: ix_vpp_settlements_target_at; Type: INDEX; Schema: settlement; Owner: -
--

CREATE INDEX ix_vpp_settlements_target_at ON settlement.vpp_settlements USING btree (target_at);


--
-- Name: api_plants plant_asset; Type: TRIGGER; Schema: api_location; Owner: -
--

CREATE TRIGGER plant_asset BEFORE INSERT OR UPDATE OF id, name ON api_location.api_plants FOR EACH ROW EXECUTE FUNCTION api_location.sync_plant_asset();


--
-- Name: api_resources resource_asset; Type: TRIGGER; Schema: api_location; Owner: -
--

CREATE TRIGGER resource_asset BEFORE INSERT OR UPDATE OF scope_id, name ON api_location.api_resources FOR EACH ROW EXECUTE FUNCTION api_location.sync_resource_asset();


--
-- Name: measurements measurements_asset_fk; Type: FK CONSTRAINT; Schema: api_generation; Owner: -
--

ALTER TABLE ONLY api_generation.measurements
    ADD CONSTRAINT measurements_asset_fk FOREIGN KEY (source, scope_id) REFERENCES api_location.api_resources(service_source, scope_id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: measurements measurements_provider_fk; Type: FK CONSTRAINT; Schema: api_generation; Owner: -
--

ALTER TABLE ONLY api_generation.measurements
    ADD CONSTRAINT measurements_provider_fk FOREIGN KEY (source, kind) REFERENCES api_location.providers(service_source, kind) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: api_plants plants_asset_fk; Type: FK CONSTRAINT; Schema: api_location; Owner: -
--

ALTER TABLE ONLY api_location.api_plants
    ADD CONSTRAINT plants_asset_fk FOREIGN KEY (id) REFERENCES api_location.assets(scope_id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: api_location_points points_resource_fk; Type: FK CONSTRAINT; Schema: api_location; Owner: -
--

ALTER TABLE ONLY api_location.api_location_points
    ADD CONSTRAINT points_resource_fk FOREIGN KEY (source, resource) REFERENCES api_location.api_resources(source, resource) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: api_resources resources_asset_fk; Type: FK CONSTRAINT; Schema: api_location; Owner: -
--

ALTER TABLE ONLY api_location.api_resources
    ADD CONSTRAINT resources_asset_fk FOREIGN KEY (scope_id) REFERENCES api_location.assets(scope_id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: api_resources resources_provider_fk; Type: FK CONSTRAINT; Schema: api_location; Owner: -
--

ALTER TABLE ONLY api_location.api_resources
    ADD CONSTRAINT resources_provider_fk FOREIGN KEY (source) REFERENCES api_location.providers(api_source) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: prices prices_provider_fk; Type: FK CONSTRAINT; Schema: api_market; Owner: -
--

ALTER TABLE ONLY api_market.prices
    ADD CONSTRAINT prices_provider_fk FOREIGN KEY (source, kind) REFERENCES api_location.providers(service_source, kind) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: api_weather_hourly open_meteo_hourly_request_id_fkey; Type: FK CONSTRAINT; Schema: api_weather; Owner: -
--

ALTER TABLE ONLY api_weather.api_weather_hourly
    ADD CONSTRAINT open_meteo_hourly_request_id_fkey FOREIGN KEY (request_id) REFERENCES api_weather.api_weather_requests(request_id);


--
-- Name: service_forecasts service_forecasts_provider_fk; Type: FK CONSTRAINT; Schema: api_weather; Owner: -
--

ALTER TABLE ONLY api_weather.service_forecasts
    ADD CONSTRAINT service_forecasts_provider_fk FOREIGN KEY (source, kind) REFERENCES api_location.providers(service_source, kind) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: service_forecasts service_forecasts_request_fk; Type: FK CONSTRAINT; Schema: api_weather; Owner: -
--

ALTER TABLE ONLY api_weather.service_forecasts
    ADD CONSTRAINT service_forecasts_request_fk FOREIGN KEY (request_id) REFERENCES api_weather.api_weather_requests(request_id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: forecast_auto_outputs auto_forecast_outputs_run_id_fkey; Type: FK CONSTRAINT; Schema: forecast; Owner: -
--

ALTER TABLE ONLY forecast.forecast_auto_outputs
    ADD CONSTRAINT auto_forecast_outputs_run_id_fkey FOREIGN KEY (run_id) REFERENCES forecast.forecast_auto_runs(id);


--
-- Name: forecast_auto_runs auto_forecast_runs_input_sha256_fkey; Type: FK CONSTRAINT; Schema: forecast; Owner: -
--

ALTER TABLE ONLY forecast.forecast_auto_runs
    ADD CONSTRAINT auto_forecast_runs_input_sha256_fkey FOREIGN KEY (input_sha256) REFERENCES forecast.forecast_auto_inputs(sha256);


--
-- Name: forecast_auto_runs auto_model_identity_fk; Type: FK CONSTRAINT; Schema: forecast; Owner: -
--

ALTER TABLE ONLY forecast.forecast_auto_runs
    ADD CONSTRAINT auto_model_identity_fk FOREIGN KEY (model_id, model_sha256) REFERENCES models.model_versions(version, sha256) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: forecast_lab_models forecast_experiment_models_experiment_id_fkey; Type: FK CONSTRAINT; Schema: forecast; Owner: -
--

ALTER TABLE ONLY forecast.forecast_lab_models
    ADD CONSTRAINT forecast_experiment_models_experiment_id_fkey FOREIGN KEY (experiment_id) REFERENCES forecast.forecast_lab_runs(id);


--
-- Name: forecast_auto_outputs outputs_asset_fk; Type: FK CONSTRAINT; Schema: forecast; Owner: -
--

ALTER TABLE ONLY forecast.forecast_auto_outputs
    ADD CONSTRAINT outputs_asset_fk FOREIGN KEY (source, scope_id) REFERENCES api_location.api_resources(service_source, scope_id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: forecast_auto_outputs outputs_provider_fk; Type: FK CONSTRAINT; Schema: forecast; Owner: -
--

ALTER TABLE ONLY forecast.forecast_auto_outputs
    ADD CONSTRAINT outputs_provider_fk FOREIGN KEY (source) REFERENCES api_location.providers(service_source) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: predictions predictions_model_version_id_fkey; Type: FK CONSTRAINT; Schema: forecast; Owner: -
--

ALTER TABLE ONLY forecast.predictions
    ADD CONSTRAINT predictions_model_version_id_fkey FOREIGN KEY (model_version_id) REFERENCES models.model_versions(id);


--
-- Name: model_versions model_versions_training_run_id_fkey; Type: FK CONSTRAINT; Schema: models; Owner: -
--

ALTER TABLE ONLY models.model_versions
    ADD CONSTRAINT model_versions_training_run_id_fkey FOREIGN KEY (training_run_id) REFERENCES models.model_training_runs(id);


--
-- Name: settlements settlements_prediction_id_fkey; Type: FK CONSTRAINT; Schema: settlement; Owner: -
--

ALTER TABLE ONLY settlement.settlements
    ADD CONSTRAINT settlements_prediction_id_fkey FOREIGN KEY (prediction_id) REFERENCES forecast.predictions(id);


--
-- Name: vpp_memberships vpp_memberships_plant_id_fkey; Type: FK CONSTRAINT; Schema: settlement; Owner: -
--

ALTER TABLE ONLY settlement.vpp_memberships
    ADD CONSTRAINT vpp_memberships_plant_id_fkey FOREIGN KEY (plant_id) REFERENCES api_location.api_plants(id);


--
-- Name: vpp_memberships vpp_memberships_portfolio_id_fkey; Type: FK CONSTRAINT; Schema: settlement; Owner: -
--

ALTER TABLE ONLY settlement.vpp_memberships
    ADD CONSTRAINT vpp_memberships_portfolio_id_fkey FOREIGN KEY (portfolio_id) REFERENCES settlement.vpp_portfolios(id);


--
-- Name: vpp_settlements vpp_settlements_model_version_id_fkey; Type: FK CONSTRAINT; Schema: settlement; Owner: -
--

ALTER TABLE ONLY settlement.vpp_settlements
    ADD CONSTRAINT vpp_settlements_model_version_id_fkey FOREIGN KEY (model_version_id) REFERENCES models.model_versions(id);


--
-- Name: vpp_settlements vpp_settlements_portfolio_id_fkey; Type: FK CONSTRAINT; Schema: settlement; Owner: -
--

ALTER TABLE ONLY settlement.vpp_settlements
    ADD CONSTRAINT vpp_settlements_portfolio_id_fkey FOREIGN KEY (portfolio_id) REFERENCES settlement.vpp_portfolios(id);


--
-- PostgreSQL database dump complete
--

\unrestrict LDmqwEGdJG3RNdLtJW1ca38jbd1QY66ubmVnNbVUiei3THpnvCEG6x1CTIG4MDI
