--
-- PostgreSQL database dump
--

\restrict mnoyXR8IAIsZjLJPw4zINmyxES3BTu9Dxgc9vk6Tt9ieiW0eNNlnkNJ6JbcxAl3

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
-- Name: api; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA api;


--
-- Name: ess; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA ess;


--
-- Name: model; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA model;


--
-- Name: prediction; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA prediction;


--
-- Name: settlement; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA settlement;


--
-- Name: system; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA system;


--
-- Name: web; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA web;


--
-- Name: sync_plant_asset(); Type: FUNCTION; Schema: api; Owner: -
--

CREATE FUNCTION api.sync_plant_asset() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
          BEGIN INSERT INTO api.assets VALUES(NEW.id,coalesce(NEW.name,NEW.id))
          ON CONFLICT(scope_id) DO UPDATE SET name=excluded.name; RETURN NEW; END $$;


--
-- Name: sync_resource_asset(); Type: FUNCTION; Schema: api; Owner: -
--

CREATE FUNCTION api.sync_resource_asset() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
          BEGIN INSERT INTO api.assets VALUES(NEW.scope_id,coalesce(NEW.name,NEW.scope_id))
          ON CONFLICT(scope_id) DO UPDATE SET name=excluded.name; RETURN NEW; END $$;


SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: api_dataset_rows; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.api_dataset_rows (
    dataset text NOT NULL,
    row_number bigint NOT NULL,
    payload jsonb NOT NULL
);


--
-- Name: api_location_audits; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.api_location_audits (
    source text NOT NULL,
    resource text NOT NULL,
    document jsonb NOT NULL,
    updated_at timestamp with time zone DEFAULT now()
);


--
-- Name: api_location_points; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.api_location_points (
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
-- Name: api_location_sources; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.api_location_sources (
    sha256 text NOT NULL,
    name text NOT NULL,
    body_gzip bytea NOT NULL,
    received_at timestamp with time zone DEFAULT now()
);


--
-- Name: api_resources; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.api_resources (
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
-- Name: api_location_training; Type: VIEW; Schema: api; Owner: -
--

CREATE VIEW api.api_location_training AS
 SELECT r.source,
    r.resource,
    r.scope_id,
    r.name,
    l.latitude,
    l.longitude,
    COALESCE(l.status, 'missing'::text) AS coordinate_status,
    COALESCE(l.provenance, '{}'::jsonb) AS coordinate_provenance,
    COALESCE((((l.provenance ->> 'coordinate_source'::text) IS NOT NULL) AND COALESCE(((l.provenance ->> 'weather_join_eligible'::text))::boolean, true) AND (l.status = ANY (ARRAY['provider_coordinates'::text, 'provider_coordinates_corrected'::text, 'site_representative'::text]))), false) AS weather_join_eligible
   FROM (api.api_resources r
     LEFT JOIN api.api_location_points l USING (source, resource))
  WHERE ((r.source = ANY (ARRAY['koen'::text, 'kospo'::text, 'komipo'::text, 'iwest'::text, 'ewp'::text])) AND ((r.source <> 'iwest'::text) OR ((r.metadata ->> 'is_solar_by_name'::text) = 'true'::text)));


--
-- Name: observations_id_seq; Type: SEQUENCE; Schema: api; Owner: -
--

CREATE SEQUENCE api.observations_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: measurements; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.measurements (
    id integer DEFAULT nextval('api.observations_id_seq'::regclass) NOT NULL,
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
-- Name: prices; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.prices (
    id integer DEFAULT nextval('api.observations_id_seq'::regclass) NOT NULL,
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
-- Name: service_forecasts; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.service_forecasts (
    id integer DEFAULT nextval('api.observations_id_seq'::regclass) NOT NULL,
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
-- Name: demo_observations; Type: TABLE; Schema: system; Owner: -
--

CREATE TABLE system.demo_observations (
    id integer DEFAULT nextval('api.observations_id_seq'::regclass) NOT NULL,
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
-- Name: api_observations; Type: VIEW; Schema: api; Owner: -
--

CREATE VIEW api.api_observations AS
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
   FROM api.measurements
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
   FROM api.prices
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
   FROM api.service_forecasts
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
   FROM system.demo_observations;


--
-- Name: VIEW api_observations; Type: COMMENT; Schema: api; Owner: -
--

COMMENT ON VIEW api.api_observations IS 'Read-only compatibility view over separate typed generation, market, weather and demo facts.';


--
-- Name: api_plants; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.api_plants (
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
-- Name: api_weather_calls; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.api_weather_calls (
    id bigint NOT NULL,
    at timestamp with time zone NOT NULL,
    cost double precision NOT NULL,
    mode text NOT NULL,
    status text NOT NULL
);


--
-- Name: api_weather_hourly; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.api_weather_hourly (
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
-- Name: api_weather_locations; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.api_weather_locations (
    location_id text NOT NULL,
    latitude double precision NOT NULL,
    longitude double precision NOT NULL,
    members jsonb NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: api_weather_requests; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.api_weather_requests (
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
-- Name: api_weather_state; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.api_weather_state (
    key text NOT NULL,
    document jsonb NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: api_weather_tasks; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.api_weather_tasks (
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
-- Name: assets; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.assets (
    scope_id text NOT NULL,
    name text NOT NULL
);


--
-- Name: collection_streams; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.collection_streams (
    stream_id text NOT NULL,
    source text NOT NULL,
    collection_mode text NOT NULL,
    directory text NOT NULL,
    kind text NOT NULL,
    CONSTRAINT collection_streams_kind_check CHECK ((kind = ANY (ARRAY['public'::text, 'usage'::text])))
);


--
-- Name: TABLE collection_streams; Type: COMMENT; Schema: api; Owner: -
--

COMMENT ON TABLE api.collection_streams IS 'Source and collection mode; not separate database schemas.';


--
-- Name: open_meteo_calls_id_seq; Type: SEQUENCE; Schema: api; Owner: -
--

CREATE SEQUENCE api.open_meteo_calls_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: open_meteo_calls_id_seq; Type: SEQUENCE OWNED BY; Schema: api; Owner: -
--

ALTER SEQUENCE api.open_meteo_calls_id_seq OWNED BY api.api_weather_calls.id;


--
-- Name: providers; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.providers (
    api_source text NOT NULL,
    service_source text NOT NULL,
    name text NOT NULL,
    kind text NOT NULL
);


--
-- Name: raw_calls; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_calls (
    id bigint,
    at text,
    day text,
    stream_id text NOT NULL
)
PARTITION BY LIST (stream_id);


--
-- Name: raw_ewp_live_calls; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_ewp_live_calls (
    id bigint NOT NULL,
    at text,
    day text,
    stream_id text DEFAULT 'api_generation_ewp_live'::text NOT NULL,
    CONSTRAINT raw_ewp_live_calls_stream_ck CHECK ((stream_id = 'api_generation_ewp_live'::text))
);


--
-- Name: raw_ewp_live_calls_seq; Type: SEQUENCE; Schema: api; Owner: -
--

CREATE SEQUENCE api.raw_ewp_live_calls_seq
    START WITH 2
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: raw_ewp_live_calls_seq; Type: SEQUENCE OWNED BY; Schema: api; Owner: -
--

ALTER SEQUENCE api.raw_ewp_live_calls_seq OWNED BY api.raw_ewp_live_calls.id;


--
-- Name: raw_raw_responses; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_raw_responses (
    path text,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL,
    stream_id text NOT NULL
)
PARTITION BY LIST (stream_id);


--
-- Name: raw_ewp_live_raw_responses; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_ewp_live_raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL,
    stream_id text DEFAULT 'api_generation_ewp_live'::text NOT NULL,
    CONSTRAINT raw_ewp_live_raw_responses_stream_ck CHECK ((stream_id = 'api_generation_ewp_live'::text))
);


--
-- Name: raw_records; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_records (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text,
    stream_id text NOT NULL
)
PARTITION BY LIST (stream_id);


--
-- Name: raw_ewp_live_records; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_ewp_live_records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_generation_ewp_live'::text NOT NULL,
    CONSTRAINT raw_ewp_live_records_stream_ck CHECK ((stream_id = 'api_generation_ewp_live'::text))
);


--
-- Name: raw_requests; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_requests (
    id text,
    status text,
    path text,
    metadata text,
    stream_id text NOT NULL
)
PARTITION BY LIST (stream_id);


--
-- Name: raw_ewp_live_requests; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_ewp_live_requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text,
    stream_id text DEFAULT 'api_generation_ewp_live'::text NOT NULL,
    CONSTRAINT raw_ewp_live_requests_stream_ck CHECK ((stream_id = 'api_generation_ewp_live'::text))
);


--
-- Name: raw_revisions; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text,
    stream_id text NOT NULL
)
PARTITION BY LIST (stream_id);


--
-- Name: raw_ewp_live_revisions; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_ewp_live_revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_generation_ewp_live'::text NOT NULL,
    CONSTRAINT raw_ewp_live_revisions_stream_ck CHECK ((stream_id = 'api_generation_ewp_live'::text))
);


--
-- Name: raw_iwest_history_calls; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_iwest_history_calls (
    id bigint NOT NULL,
    at text,
    day text,
    stream_id text DEFAULT 'api_generation_iwest_history'::text NOT NULL,
    CONSTRAINT raw_iwest_history_calls_stream_ck CHECK ((stream_id = 'api_generation_iwest_history'::text))
);


--
-- Name: raw_iwest_history_calls_seq; Type: SEQUENCE; Schema: api; Owner: -
--

CREATE SEQUENCE api.raw_iwest_history_calls_seq
    START WITH 837
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: raw_iwest_history_calls_seq; Type: SEQUENCE OWNED BY; Schema: api; Owner: -
--

ALTER SEQUENCE api.raw_iwest_history_calls_seq OWNED BY api.raw_iwest_history_calls.id;


--
-- Name: raw_iwest_history_raw_responses; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_iwest_history_raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL,
    stream_id text DEFAULT 'api_generation_iwest_history'::text NOT NULL,
    CONSTRAINT raw_iwest_history_raw_responses_stream_ck CHECK ((stream_id = 'api_generation_iwest_history'::text))
);


--
-- Name: raw_iwest_history_records; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_iwest_history_records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_generation_iwest_history'::text NOT NULL,
    CONSTRAINT raw_iwest_history_records_stream_ck CHECK ((stream_id = 'api_generation_iwest_history'::text))
);


--
-- Name: raw_iwest_history_requests; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_iwest_history_requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text,
    stream_id text DEFAULT 'api_generation_iwest_history'::text NOT NULL,
    CONSTRAINT raw_iwest_history_requests_stream_ck CHECK ((stream_id = 'api_generation_iwest_history'::text))
);


--
-- Name: raw_iwest_history_revisions; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_iwest_history_revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_generation_iwest_history'::text NOT NULL,
    CONSTRAINT raw_iwest_history_revisions_stream_ck CHECK ((stream_id = 'api_generation_iwest_history'::text))
);


--
-- Name: raw_iwest_live_calls; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_iwest_live_calls (
    id bigint NOT NULL,
    at text,
    day text,
    stream_id text DEFAULT 'api_generation_iwest_live'::text NOT NULL,
    CONSTRAINT raw_iwest_live_calls_stream_ck CHECK ((stream_id = 'api_generation_iwest_live'::text))
);


--
-- Name: raw_iwest_live_calls_seq; Type: SEQUENCE; Schema: api; Owner: -
--

CREATE SEQUENCE api.raw_iwest_live_calls_seq
    START WITH 249
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: raw_iwest_live_calls_seq; Type: SEQUENCE OWNED BY; Schema: api; Owner: -
--

ALTER SEQUENCE api.raw_iwest_live_calls_seq OWNED BY api.raw_iwest_live_calls.id;


--
-- Name: raw_iwest_live_raw_responses; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_iwest_live_raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL,
    stream_id text DEFAULT 'api_generation_iwest_live'::text NOT NULL,
    CONSTRAINT raw_iwest_live_raw_responses_stream_ck CHECK ((stream_id = 'api_generation_iwest_live'::text))
);


--
-- Name: raw_iwest_live_records; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_iwest_live_records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_generation_iwest_live'::text NOT NULL,
    CONSTRAINT raw_iwest_live_records_stream_ck CHECK ((stream_id = 'api_generation_iwest_live'::text))
);


--
-- Name: raw_iwest_live_requests; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_iwest_live_requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text,
    stream_id text DEFAULT 'api_generation_iwest_live'::text NOT NULL,
    CONSTRAINT raw_iwest_live_requests_stream_ck CHECK ((stream_id = 'api_generation_iwest_live'::text))
);


--
-- Name: raw_iwest_live_revisions; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_iwest_live_revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_generation_iwest_live'::text NOT NULL,
    CONSTRAINT raw_iwest_live_revisions_stream_ck CHECK ((stream_id = 'api_generation_iwest_live'::text))
);


--
-- Name: raw_iwest_recovery_calls; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_iwest_recovery_calls (
    id bigint NOT NULL,
    at text,
    day text,
    stream_id text DEFAULT 'api_generation_iwest_recovery'::text NOT NULL,
    CONSTRAINT raw_iwest_recovery_calls_stream_ck CHECK ((stream_id = 'api_generation_iwest_recovery'::text))
);


--
-- Name: raw_iwest_recovery_calls_seq; Type: SEQUENCE; Schema: api; Owner: -
--

CREATE SEQUENCE api.raw_iwest_recovery_calls_seq
    START WITH 137
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: raw_iwest_recovery_calls_seq; Type: SEQUENCE OWNED BY; Schema: api; Owner: -
--

ALTER SEQUENCE api.raw_iwest_recovery_calls_seq OWNED BY api.raw_iwest_recovery_calls.id;


--
-- Name: raw_iwest_recovery_raw_responses; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_iwest_recovery_raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL,
    stream_id text DEFAULT 'api_generation_iwest_recovery'::text NOT NULL,
    CONSTRAINT raw_iwest_recovery_raw_responses_stream_ck CHECK ((stream_id = 'api_generation_iwest_recovery'::text))
);


--
-- Name: raw_iwest_recovery_records; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_iwest_recovery_records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_generation_iwest_recovery'::text NOT NULL,
    CONSTRAINT raw_iwest_recovery_records_stream_ck CHECK ((stream_id = 'api_generation_iwest_recovery'::text))
);


--
-- Name: raw_iwest_recovery_requests; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_iwest_recovery_requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text,
    stream_id text DEFAULT 'api_generation_iwest_recovery'::text NOT NULL,
    CONSTRAINT raw_iwest_recovery_requests_stream_ck CHECK ((stream_id = 'api_generation_iwest_recovery'::text))
);


--
-- Name: raw_iwest_recovery_revisions; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_iwest_recovery_revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_generation_iwest_recovery'::text NOT NULL,
    CONSTRAINT raw_iwest_recovery_revisions_stream_ck CHECK ((stream_id = 'api_generation_iwest_recovery'::text))
);


--
-- Name: raw_iwest_repair_20261127_calls; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_iwest_repair_20261127_calls (
    id bigint NOT NULL,
    at text,
    day text,
    stream_id text DEFAULT 'api_generation_iwest_repair_20261127'::text NOT NULL,
    CONSTRAINT raw_iwest_repair_20261127_calls_stream_ck CHECK ((stream_id = 'api_generation_iwest_repair_20261127'::text))
);


--
-- Name: raw_iwest_repair_20261127_calls_seq; Type: SEQUENCE; Schema: api; Owner: -
--

CREATE SEQUENCE api.raw_iwest_repair_20261127_calls_seq
    START WITH 267
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: raw_iwest_repair_20261127_calls_seq; Type: SEQUENCE OWNED BY; Schema: api; Owner: -
--

ALTER SEQUENCE api.raw_iwest_repair_20261127_calls_seq OWNED BY api.raw_iwest_repair_20261127_calls.id;


--
-- Name: raw_iwest_repair_20261127_raw_responses; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_iwest_repair_20261127_raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL,
    stream_id text DEFAULT 'api_generation_iwest_repair_20261127'::text NOT NULL,
    CONSTRAINT raw_iwest_repair_20261127_raw_responses_stream_ck CHECK ((stream_id = 'api_generation_iwest_repair_20261127'::text))
);


--
-- Name: raw_iwest_repair_20261127_records; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_iwest_repair_20261127_records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_generation_iwest_repair_20261127'::text NOT NULL,
    CONSTRAINT raw_iwest_repair_20261127_records_stream_ck CHECK ((stream_id = 'api_generation_iwest_repair_20261127'::text))
);


--
-- Name: raw_iwest_repair_20261127_requests; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_iwest_repair_20261127_requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text,
    stream_id text DEFAULT 'api_generation_iwest_repair_20261127'::text NOT NULL,
    CONSTRAINT raw_iwest_repair_20261127_requests_stream_ck CHECK ((stream_id = 'api_generation_iwest_repair_20261127'::text))
);


--
-- Name: raw_iwest_repair_20261127_revisions; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_iwest_repair_20261127_revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_generation_iwest_repair_20261127'::text NOT NULL,
    CONSTRAINT raw_iwest_repair_20261127_revisions_stream_ck CHECK ((stream_id = 'api_generation_iwest_repair_20261127'::text))
);


--
-- Name: raw_koen_history_calls; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_koen_history_calls (
    id bigint NOT NULL,
    at text,
    day text,
    stream_id text DEFAULT 'api_generation_koen_history'::text NOT NULL,
    CONSTRAINT raw_koen_history_calls_stream_ck CHECK ((stream_id = 'api_generation_koen_history'::text))
);


--
-- Name: raw_koen_history_calls_seq; Type: SEQUENCE; Schema: api; Owner: -
--

CREATE SEQUENCE api.raw_koen_history_calls_seq
    START WITH 447
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: raw_koen_history_calls_seq; Type: SEQUENCE OWNED BY; Schema: api; Owner: -
--

ALTER SEQUENCE api.raw_koen_history_calls_seq OWNED BY api.raw_koen_history_calls.id;


--
-- Name: raw_koen_history_raw_responses; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_koen_history_raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL,
    stream_id text DEFAULT 'api_generation_koen_history'::text NOT NULL,
    CONSTRAINT raw_koen_history_raw_responses_stream_ck CHECK ((stream_id = 'api_generation_koen_history'::text))
);


--
-- Name: raw_koen_history_records; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_koen_history_records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_generation_koen_history'::text NOT NULL,
    CONSTRAINT raw_koen_history_records_stream_ck CHECK ((stream_id = 'api_generation_koen_history'::text))
);


--
-- Name: raw_koen_history_requests; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_koen_history_requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text,
    stream_id text DEFAULT 'api_generation_koen_history'::text NOT NULL,
    CONSTRAINT raw_koen_history_requests_stream_ck CHECK ((stream_id = 'api_generation_koen_history'::text))
);


--
-- Name: raw_koen_history_revisions; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_koen_history_revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_generation_koen_history'::text NOT NULL,
    CONSTRAINT raw_koen_history_revisions_stream_ck CHECK ((stream_id = 'api_generation_koen_history'::text))
);


--
-- Name: raw_koen_live_calls; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_koen_live_calls (
    id bigint NOT NULL,
    at text,
    day text,
    stream_id text DEFAULT 'api_generation_koen_live'::text NOT NULL,
    CONSTRAINT raw_koen_live_calls_stream_ck CHECK ((stream_id = 'api_generation_koen_live'::text))
);


--
-- Name: raw_koen_live_calls_seq; Type: SEQUENCE; Schema: api; Owner: -
--

CREATE SEQUENCE api.raw_koen_live_calls_seq
    START WITH 4378
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: raw_koen_live_calls_seq; Type: SEQUENCE OWNED BY; Schema: api; Owner: -
--

ALTER SEQUENCE api.raw_koen_live_calls_seq OWNED BY api.raw_koen_live_calls.id;


--
-- Name: raw_koen_live_raw_responses; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_koen_live_raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL,
    stream_id text DEFAULT 'api_generation_koen_live'::text NOT NULL,
    CONSTRAINT raw_koen_live_raw_responses_stream_ck CHECK ((stream_id = 'api_generation_koen_live'::text))
);


--
-- Name: raw_koen_live_records; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_koen_live_records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_generation_koen_live'::text NOT NULL,
    CONSTRAINT raw_koen_live_records_stream_ck CHECK ((stream_id = 'api_generation_koen_live'::text))
);


--
-- Name: raw_koen_live_requests; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_koen_live_requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text,
    stream_id text DEFAULT 'api_generation_koen_live'::text NOT NULL,
    CONSTRAINT raw_koen_live_requests_stream_ck CHECK ((stream_id = 'api_generation_koen_live'::text))
);


--
-- Name: raw_koen_live_revisions; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_koen_live_revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_generation_koen_live'::text NOT NULL,
    CONSTRAINT raw_koen_live_revisions_stream_ck CHECK ((stream_id = 'api_generation_koen_live'::text))
);


--
-- Name: raw_koen_repair_20261127_calls; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_koen_repair_20261127_calls (
    id bigint NOT NULL,
    at text,
    day text,
    stream_id text DEFAULT 'api_generation_koen_repair_20261127'::text NOT NULL,
    CONSTRAINT raw_koen_repair_20261127_calls_stream_ck CHECK ((stream_id = 'api_generation_koen_repair_20261127'::text))
);


--
-- Name: raw_koen_repair_20261127_calls_seq; Type: SEQUENCE; Schema: api; Owner: -
--

CREATE SEQUENCE api.raw_koen_repair_20261127_calls_seq
    START WITH 39
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: raw_koen_repair_20261127_calls_seq; Type: SEQUENCE OWNED BY; Schema: api; Owner: -
--

ALTER SEQUENCE api.raw_koen_repair_20261127_calls_seq OWNED BY api.raw_koen_repair_20261127_calls.id;


--
-- Name: raw_koen_repair_20261127_raw_responses; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_koen_repair_20261127_raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL,
    stream_id text DEFAULT 'api_generation_koen_repair_20261127'::text NOT NULL,
    CONSTRAINT raw_koen_repair_20261127_raw_responses_stream_ck CHECK ((stream_id = 'api_generation_koen_repair_20261127'::text))
);


--
-- Name: raw_koen_repair_20261127_records; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_koen_repair_20261127_records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_generation_koen_repair_20261127'::text NOT NULL,
    CONSTRAINT raw_koen_repair_20261127_records_stream_ck CHECK ((stream_id = 'api_generation_koen_repair_20261127'::text))
);


--
-- Name: raw_koen_repair_20261127_requests; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_koen_repair_20261127_requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text,
    stream_id text DEFAULT 'api_generation_koen_repair_20261127'::text NOT NULL,
    CONSTRAINT raw_koen_repair_20261127_requests_stream_ck CHECK ((stream_id = 'api_generation_koen_repair_20261127'::text))
);


--
-- Name: raw_koen_repair_20261127_revisions; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_koen_repair_20261127_revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_generation_koen_repair_20261127'::text NOT NULL,
    CONSTRAINT raw_koen_repair_20261127_revisions_stream_ck CHECK ((stream_id = 'api_generation_koen_repair_20261127'::text))
);


--
-- Name: raw_komipo_history_calls; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_komipo_history_calls (
    id bigint NOT NULL,
    at text,
    day text,
    stream_id text DEFAULT 'api_generation_komipo_history'::text NOT NULL,
    CONSTRAINT raw_komipo_history_calls_stream_ck CHECK ((stream_id = 'api_generation_komipo_history'::text))
);


--
-- Name: raw_komipo_history_calls_seq; Type: SEQUENCE; Schema: api; Owner: -
--

CREATE SEQUENCE api.raw_komipo_history_calls_seq
    START WITH 187
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: raw_komipo_history_calls_seq; Type: SEQUENCE OWNED BY; Schema: api; Owner: -
--

ALTER SEQUENCE api.raw_komipo_history_calls_seq OWNED BY api.raw_komipo_history_calls.id;


--
-- Name: raw_komipo_history_raw_responses; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_komipo_history_raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL,
    stream_id text DEFAULT 'api_generation_komipo_history'::text NOT NULL,
    CONSTRAINT raw_komipo_history_raw_responses_stream_ck CHECK ((stream_id = 'api_generation_komipo_history'::text))
);


--
-- Name: raw_komipo_history_records; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_komipo_history_records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_generation_komipo_history'::text NOT NULL,
    CONSTRAINT raw_komipo_history_records_stream_ck CHECK ((stream_id = 'api_generation_komipo_history'::text))
);


--
-- Name: raw_komipo_history_requests; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_komipo_history_requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text,
    stream_id text DEFAULT 'api_generation_komipo_history'::text NOT NULL,
    CONSTRAINT raw_komipo_history_requests_stream_ck CHECK ((stream_id = 'api_generation_komipo_history'::text))
);


--
-- Name: raw_komipo_history_revisions; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_komipo_history_revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_generation_komipo_history'::text NOT NULL,
    CONSTRAINT raw_komipo_history_revisions_stream_ck CHECK ((stream_id = 'api_generation_komipo_history'::text))
);


--
-- Name: raw_komipo_live_calls; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_komipo_live_calls (
    id bigint NOT NULL,
    at text,
    day text,
    stream_id text DEFAULT 'api_generation_komipo_live'::text NOT NULL,
    CONSTRAINT raw_komipo_live_calls_stream_ck CHECK ((stream_id = 'api_generation_komipo_live'::text))
);


--
-- Name: raw_komipo_live_calls_seq; Type: SEQUENCE; Schema: api; Owner: -
--

CREATE SEQUENCE api.raw_komipo_live_calls_seq
    START WITH 9084
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: raw_komipo_live_calls_seq; Type: SEQUENCE OWNED BY; Schema: api; Owner: -
--

ALTER SEQUENCE api.raw_komipo_live_calls_seq OWNED BY api.raw_komipo_live_calls.id;


--
-- Name: raw_komipo_live_raw_responses; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_komipo_live_raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL,
    stream_id text DEFAULT 'api_generation_komipo_live'::text NOT NULL,
    CONSTRAINT raw_komipo_live_raw_responses_stream_ck CHECK ((stream_id = 'api_generation_komipo_live'::text))
);


--
-- Name: raw_komipo_live_records; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_komipo_live_records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_generation_komipo_live'::text NOT NULL,
    CONSTRAINT raw_komipo_live_records_stream_ck CHECK ((stream_id = 'api_generation_komipo_live'::text))
);


--
-- Name: raw_komipo_live_requests; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_komipo_live_requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text,
    stream_id text DEFAULT 'api_generation_komipo_live'::text NOT NULL,
    CONSTRAINT raw_komipo_live_requests_stream_ck CHECK ((stream_id = 'api_generation_komipo_live'::text))
);


--
-- Name: raw_komipo_live_revisions; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_komipo_live_revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_generation_komipo_live'::text NOT NULL,
    CONSTRAINT raw_komipo_live_revisions_stream_ck CHECK ((stream_id = 'api_generation_komipo_live'::text))
);


--
-- Name: raw_komipo_recovery_calls; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_komipo_recovery_calls (
    id bigint NOT NULL,
    at text,
    day text,
    stream_id text DEFAULT 'api_generation_komipo_recovery'::text NOT NULL,
    CONSTRAINT raw_komipo_recovery_calls_stream_ck CHECK ((stream_id = 'api_generation_komipo_recovery'::text))
);


--
-- Name: raw_komipo_recovery_calls_seq; Type: SEQUENCE; Schema: api; Owner: -
--

CREATE SEQUENCE api.raw_komipo_recovery_calls_seq
    START WITH 238
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: raw_komipo_recovery_calls_seq; Type: SEQUENCE OWNED BY; Schema: api; Owner: -
--

ALTER SEQUENCE api.raw_komipo_recovery_calls_seq OWNED BY api.raw_komipo_recovery_calls.id;


--
-- Name: raw_komipo_recovery_raw_responses; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_komipo_recovery_raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL,
    stream_id text DEFAULT 'api_generation_komipo_recovery'::text NOT NULL,
    CONSTRAINT raw_komipo_recovery_raw_responses_stream_ck CHECK ((stream_id = 'api_generation_komipo_recovery'::text))
);


--
-- Name: raw_komipo_recovery_records; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_komipo_recovery_records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_generation_komipo_recovery'::text NOT NULL,
    CONSTRAINT raw_komipo_recovery_records_stream_ck CHECK ((stream_id = 'api_generation_komipo_recovery'::text))
);


--
-- Name: raw_komipo_recovery_requests; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_komipo_recovery_requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text,
    stream_id text DEFAULT 'api_generation_komipo_recovery'::text NOT NULL,
    CONSTRAINT raw_komipo_recovery_requests_stream_ck CHECK ((stream_id = 'api_generation_komipo_recovery'::text))
);


--
-- Name: raw_komipo_recovery_revisions; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_komipo_recovery_revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_generation_komipo_recovery'::text NOT NULL,
    CONSTRAINT raw_komipo_recovery_revisions_stream_ck CHECK ((stream_id = 'api_generation_komipo_recovery'::text))
);


--
-- Name: raw_komipo_repair_20261127_calls; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_komipo_repair_20261127_calls (
    id bigint NOT NULL,
    at text,
    day text,
    stream_id text DEFAULT 'api_generation_komipo_repair_20261127'::text NOT NULL,
    CONSTRAINT raw_komipo_repair_20261127_calls_stream_ck CHECK ((stream_id = 'api_generation_komipo_repair_20261127'::text))
);


--
-- Name: raw_komipo_repair_20261127_calls_seq; Type: SEQUENCE; Schema: api; Owner: -
--

CREATE SEQUENCE api.raw_komipo_repair_20261127_calls_seq
    START WITH 133
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: raw_komipo_repair_20261127_calls_seq; Type: SEQUENCE OWNED BY; Schema: api; Owner: -
--

ALTER SEQUENCE api.raw_komipo_repair_20261127_calls_seq OWNED BY api.raw_komipo_repair_20261127_calls.id;


--
-- Name: raw_komipo_repair_20261127_raw_responses; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_komipo_repair_20261127_raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL,
    stream_id text DEFAULT 'api_generation_komipo_repair_20261127'::text NOT NULL,
    CONSTRAINT raw_komipo_repair_20261127_raw_responses_stream_ck CHECK ((stream_id = 'api_generation_komipo_repair_20261127'::text))
);


--
-- Name: raw_komipo_repair_20261127_records; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_komipo_repair_20261127_records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_generation_komipo_repair_20261127'::text NOT NULL,
    CONSTRAINT raw_komipo_repair_20261127_records_stream_ck CHECK ((stream_id = 'api_generation_komipo_repair_20261127'::text))
);


--
-- Name: raw_komipo_repair_20261127_requests; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_komipo_repair_20261127_requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text,
    stream_id text DEFAULT 'api_generation_komipo_repair_20261127'::text NOT NULL,
    CONSTRAINT raw_komipo_repair_20261127_requests_stream_ck CHECK ((stream_id = 'api_generation_komipo_repair_20261127'::text))
);


--
-- Name: raw_komipo_repair_20261127_revisions; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_komipo_repair_20261127_revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_generation_komipo_repair_20261127'::text NOT NULL,
    CONSTRAINT raw_komipo_repair_20261127_revisions_stream_ck CHECK ((stream_id = 'api_generation_komipo_repair_20261127'::text))
);


--
-- Name: raw_kospo_history_calls; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_kospo_history_calls (
    id bigint NOT NULL,
    at text,
    day text,
    stream_id text DEFAULT 'api_generation_kospo_history'::text NOT NULL,
    CONSTRAINT raw_kospo_history_calls_stream_ck CHECK ((stream_id = 'api_generation_kospo_history'::text))
);


--
-- Name: raw_kospo_history_calls_seq; Type: SEQUENCE; Schema: api; Owner: -
--

CREATE SEQUENCE api.raw_kospo_history_calls_seq
    START WITH 79
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: raw_kospo_history_calls_seq; Type: SEQUENCE OWNED BY; Schema: api; Owner: -
--

ALTER SEQUENCE api.raw_kospo_history_calls_seq OWNED BY api.raw_kospo_history_calls.id;


--
-- Name: raw_kospo_history_raw_responses; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_kospo_history_raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL,
    stream_id text DEFAULT 'api_generation_kospo_history'::text NOT NULL,
    CONSTRAINT raw_kospo_history_raw_responses_stream_ck CHECK ((stream_id = 'api_generation_kospo_history'::text))
);


--
-- Name: raw_kospo_history_records; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_kospo_history_records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_generation_kospo_history'::text NOT NULL,
    CONSTRAINT raw_kospo_history_records_stream_ck CHECK ((stream_id = 'api_generation_kospo_history'::text))
);


--
-- Name: raw_kospo_history_requests; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_kospo_history_requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text,
    stream_id text DEFAULT 'api_generation_kospo_history'::text NOT NULL,
    CONSTRAINT raw_kospo_history_requests_stream_ck CHECK ((stream_id = 'api_generation_kospo_history'::text))
);


--
-- Name: raw_kospo_history_revisions; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_kospo_history_revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_generation_kospo_history'::text NOT NULL,
    CONSTRAINT raw_kospo_history_revisions_stream_ck CHECK ((stream_id = 'api_generation_kospo_history'::text))
);


--
-- Name: raw_kospo_live_calls; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_kospo_live_calls (
    id bigint NOT NULL,
    at text,
    day text,
    stream_id text DEFAULT 'api_generation_kospo_live'::text NOT NULL,
    CONSTRAINT raw_kospo_live_calls_stream_ck CHECK ((stream_id = 'api_generation_kospo_live'::text))
);


--
-- Name: raw_kospo_live_calls_seq; Type: SEQUENCE; Schema: api; Owner: -
--

CREATE SEQUENCE api.raw_kospo_live_calls_seq
    START WITH 2303
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: raw_kospo_live_calls_seq; Type: SEQUENCE OWNED BY; Schema: api; Owner: -
--

ALTER SEQUENCE api.raw_kospo_live_calls_seq OWNED BY api.raw_kospo_live_calls.id;


--
-- Name: raw_kospo_live_raw_responses; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_kospo_live_raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL,
    stream_id text DEFAULT 'api_generation_kospo_live'::text NOT NULL,
    CONSTRAINT raw_kospo_live_raw_responses_stream_ck CHECK ((stream_id = 'api_generation_kospo_live'::text))
);


--
-- Name: raw_kospo_live_records; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_kospo_live_records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_generation_kospo_live'::text NOT NULL,
    CONSTRAINT raw_kospo_live_records_stream_ck CHECK ((stream_id = 'api_generation_kospo_live'::text))
);


--
-- Name: raw_kospo_live_requests; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_kospo_live_requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text,
    stream_id text DEFAULT 'api_generation_kospo_live'::text NOT NULL,
    CONSTRAINT raw_kospo_live_requests_stream_ck CHECK ((stream_id = 'api_generation_kospo_live'::text))
);


--
-- Name: raw_kospo_live_revisions; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_kospo_live_revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_generation_kospo_live'::text NOT NULL,
    CONSTRAINT raw_kospo_live_revisions_stream_ck CHECK ((stream_id = 'api_generation_kospo_live'::text))
);


--
-- Name: raw_kospo_repair_20261127_calls; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_kospo_repair_20261127_calls (
    id bigint NOT NULL,
    at text,
    day text,
    stream_id text DEFAULT 'api_generation_kospo_repair_20261127'::text NOT NULL,
    CONSTRAINT raw_kospo_repair_20261127_calls_stream_ck CHECK ((stream_id = 'api_generation_kospo_repair_20261127'::text))
);


--
-- Name: raw_kospo_repair_20261127_calls_seq; Type: SEQUENCE; Schema: api; Owner: -
--

CREATE SEQUENCE api.raw_kospo_repair_20261127_calls_seq
    START WITH 60
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: raw_kospo_repair_20261127_calls_seq; Type: SEQUENCE OWNED BY; Schema: api; Owner: -
--

ALTER SEQUENCE api.raw_kospo_repair_20261127_calls_seq OWNED BY api.raw_kospo_repair_20261127_calls.id;


--
-- Name: raw_kospo_repair_20261127_raw_responses; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_kospo_repair_20261127_raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL,
    stream_id text DEFAULT 'api_generation_kospo_repair_20261127'::text NOT NULL,
    CONSTRAINT raw_kospo_repair_20261127_raw_responses_stream_ck CHECK ((stream_id = 'api_generation_kospo_repair_20261127'::text))
);


--
-- Name: raw_kospo_repair_20261127_records; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_kospo_repair_20261127_records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_generation_kospo_repair_20261127'::text NOT NULL,
    CONSTRAINT raw_kospo_repair_20261127_records_stream_ck CHECK ((stream_id = 'api_generation_kospo_repair_20261127'::text))
);


--
-- Name: raw_kospo_repair_20261127_requests; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_kospo_repair_20261127_requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text,
    stream_id text DEFAULT 'api_generation_kospo_repair_20261127'::text NOT NULL,
    CONSTRAINT raw_kospo_repair_20261127_requests_stream_ck CHECK ((stream_id = 'api_generation_kospo_repair_20261127'::text))
);


--
-- Name: raw_kospo_repair_20261127_revisions; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_kospo_repair_20261127_revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_generation_kospo_repair_20261127'::text NOT NULL,
    CONSTRAINT raw_kospo_repair_20261127_revisions_stream_ck CHECK ((stream_id = 'api_generation_kospo_repair_20261127'::text))
);


--
-- Name: raw_smp_history_calls; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_smp_history_calls (
    id bigint NOT NULL,
    at text,
    day text,
    stream_id text DEFAULT 'api_market_smp_history'::text NOT NULL,
    CONSTRAINT raw_smp_history_calls_stream_ck CHECK ((stream_id = 'api_market_smp_history'::text))
);


--
-- Name: raw_smp_history_calls_seq; Type: SEQUENCE; Schema: api; Owner: -
--

CREATE SEQUENCE api.raw_smp_history_calls_seq
    START WITH 14
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: raw_smp_history_calls_seq; Type: SEQUENCE OWNED BY; Schema: api; Owner: -
--

ALTER SEQUENCE api.raw_smp_history_calls_seq OWNED BY api.raw_smp_history_calls.id;


--
-- Name: raw_smp_history_raw_responses; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_smp_history_raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL,
    stream_id text DEFAULT 'api_market_smp_history'::text NOT NULL,
    CONSTRAINT raw_smp_history_raw_responses_stream_ck CHECK ((stream_id = 'api_market_smp_history'::text))
);


--
-- Name: raw_smp_history_records; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_smp_history_records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_market_smp_history'::text NOT NULL,
    CONSTRAINT raw_smp_history_records_stream_ck CHECK ((stream_id = 'api_market_smp_history'::text))
);


--
-- Name: raw_smp_history_requests; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_smp_history_requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text,
    stream_id text DEFAULT 'api_market_smp_history'::text NOT NULL,
    CONSTRAINT raw_smp_history_requests_stream_ck CHECK ((stream_id = 'api_market_smp_history'::text))
);


--
-- Name: raw_smp_history_revisions; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_smp_history_revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_market_smp_history'::text NOT NULL,
    CONSTRAINT raw_smp_history_revisions_stream_ck CHECK ((stream_id = 'api_market_smp_history'::text))
);


--
-- Name: raw_smp_live_calls; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_smp_live_calls (
    id bigint NOT NULL,
    at text,
    day text,
    stream_id text DEFAULT 'api_market_smp_live'::text NOT NULL,
    CONSTRAINT raw_smp_live_calls_stream_ck CHECK ((stream_id = 'api_market_smp_live'::text))
);


--
-- Name: raw_smp_live_calls_seq; Type: SEQUENCE; Schema: api; Owner: -
--

CREATE SEQUENCE api.raw_smp_live_calls_seq
    START WITH 617
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: raw_smp_live_calls_seq; Type: SEQUENCE OWNED BY; Schema: api; Owner: -
--

ALTER SEQUENCE api.raw_smp_live_calls_seq OWNED BY api.raw_smp_live_calls.id;


--
-- Name: raw_smp_live_raw_responses; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_smp_live_raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL,
    stream_id text DEFAULT 'api_market_smp_live'::text NOT NULL,
    CONSTRAINT raw_smp_live_raw_responses_stream_ck CHECK ((stream_id = 'api_market_smp_live'::text))
);


--
-- Name: raw_smp_live_records; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_smp_live_records (
    day text NOT NULL,
    resource text NOT NULL,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_market_smp_live'::text NOT NULL,
    CONSTRAINT raw_smp_live_records_stream_ck CHECK ((stream_id = 'api_market_smp_live'::text))
);


--
-- Name: raw_smp_live_requests; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_smp_live_requests (
    id text NOT NULL,
    status text,
    path text,
    metadata text,
    stream_id text DEFAULT 'api_market_smp_live'::text NOT NULL,
    CONSTRAINT raw_smp_live_requests_stream_ck CHECK ((stream_id = 'api_market_smp_live'::text))
);


--
-- Name: raw_smp_live_revisions; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_smp_live_revisions (
    day text,
    resource text,
    payload text,
    fetched text,
    request_id text,
    stream_id text DEFAULT 'api_market_smp_live'::text NOT NULL,
    CONSTRAINT raw_smp_live_revisions_stream_ck CHECK ((stream_id = 'api_market_smp_live'::text))
);


--
-- Name: raw_usage_blocks; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_usage_blocks (
    source text NOT NULL,
    day text NOT NULL,
    reason text,
    stream_id text DEFAULT 'api_usage'::text NOT NULL,
    CONSTRAINT raw_usage_blocks_stream_ck CHECK ((stream_id = 'api_usage'::text))
);


--
-- Name: raw_usage_calls; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_usage_calls (
    id text NOT NULL,
    source text,
    at text,
    day text,
    stream_id text DEFAULT 'api_usage'::text NOT NULL,
    CONSTRAINT raw_usage_calls_stream_ck CHECK ((stream_id = 'api_usage'::text))
);


--
-- Name: raw_usage_raw_responses; Type: TABLE; Schema: api; Owner: -
--

CREATE TABLE api.raw_usage_raw_responses (
    path text NOT NULL,
    body_gzip bytea NOT NULL,
    metadata jsonb NOT NULL,
    stream_id text DEFAULT 'api_usage'::text NOT NULL,
    CONSTRAINT raw_usage_raw_responses_stream_ck CHECK ((stream_id = 'api_usage'::text))
);


--
-- Name: weather_members; Type: VIEW; Schema: api; Owner: -
--

CREATE VIEW api.weather_members AS
 SELECT DISTINCT l.location_id,
    (m.value ->> 'scope_id'::text) AS scope_id,
    COALESCE((m.value ->> 'source'::text), ''::text) AS source,
    COALESCE((m.value ->> 'resource_id'::text), ''::text) AS resource
   FROM ((api.api_weather_locations l
     CROSS JOIN LATERAL jsonb_array_elements(l.members) m(value))
     JOIN api.assets a ON ((a.scope_id = (m.value ->> 'scope_id'::text))));


--
-- Name: dispatch_steps; Type: TABLE; Schema: ess; Owner: -
--

CREATE TABLE ess.dispatch_steps (
    run_id character varying(36) NOT NULL,
    path character varying(10) NOT NULL,
    hour_index integer NOT NULL,
    generation_kwh double precision NOT NULL,
    price_krw_kwh double precision NOT NULL,
    charge_kwh double precision NOT NULL,
    discharge_kwh double precision NOT NULL,
    soc_pct double precision NOT NULL,
    detail json NOT NULL,
    CONSTRAINT dispatch_steps_charge_kwh_check CHECK ((charge_kwh >= (0)::double precision)),
    CONSTRAINT dispatch_steps_discharge_kwh_check CHECK ((discharge_kwh >= (0)::double precision)),
    CONSTRAINT dispatch_steps_path_check CHECK (((path)::text = ANY ((ARRAY['forecast'::character varying, 'actual'::character varying])::text[]))),
    CONSTRAINT dispatch_steps_soc_pct_check CHECK (((soc_pct >= (0)::double precision) AND (soc_pct <= (100)::double precision)))
);


--
-- Name: optimization_runs; Type: TABLE; Schema: ess; Owner: -
--

CREATE TABLE ess.optimization_runs (
    id character varying(36) NOT NULL,
    forecast_id integer,
    status character varying(20) NOT NULL,
    created_at timestamp with time zone NOT NULL,
    finished_at timestamp with time zone,
    error text,
    request json NOT NULL,
    forecast_source json,
    price_source json,
    algorithm character varying(100),
    expected_ess_net_krw double precision,
    CONSTRAINT optimization_runs_check CHECK (((((status)::text = 'running'::text) AND (finished_at IS NULL)) OR (((status)::text = ANY ((ARRAY['completed'::character varying, 'failed'::character varying])::text[])) AND (finished_at IS NOT NULL)))),
    CONSTRAINT optimization_runs_status_check CHECK (((status)::text = ANY ((ARRAY['running'::character varying, 'completed'::character varying, 'failed'::character varying])::text[])))
);


--
-- Name: forecast_lab_models; Type: TABLE; Schema: model; Owner: -
--

CREATE TABLE model.forecast_lab_models (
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
-- Name: forecast_experiment_models_id_seq; Type: SEQUENCE; Schema: model; Owner: -
--

CREATE SEQUENCE model.forecast_experiment_models_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: forecast_experiment_models_id_seq; Type: SEQUENCE OWNED BY; Schema: model; Owner: -
--

ALTER SEQUENCE model.forecast_experiment_models_id_seq OWNED BY model.forecast_lab_models.id;


--
-- Name: forecast_lab_runs; Type: TABLE; Schema: model; Owner: -
--

CREATE TABLE model.forecast_lab_runs (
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
-- Name: forecast_lab_workers; Type: TABLE; Schema: model; Owner: -
--

CREATE TABLE model.forecast_lab_workers (
    id character varying(100) NOT NULL,
    heartbeat_at timestamp with time zone NOT NULL,
    job_id character varying(36)
);


--
-- Name: model_analysis_catalog; Type: TABLE; Schema: model; Owner: -
--

CREATE TABLE model.model_analysis_catalog (
    id character varying(100) NOT NULL,
    definition json NOT NULL,
    next_variants json NOT NULL
);


--
-- Name: model_analysis_variants; Type: TABLE; Schema: model; Owner: -
--

CREATE TABLE model.model_analysis_variants (
    id character varying(100) NOT NULL,
    family character varying(100) NOT NULL,
    definition json NOT NULL,
    revision integer NOT NULL
);


--
-- Name: model_artifact_blobs; Type: TABLE; Schema: model; Owner: -
--

CREATE TABLE model.model_artifact_blobs (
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
-- Name: model_training_runs; Type: TABLE; Schema: model; Owner: -
--

CREATE TABLE model.model_training_runs (
    id integer NOT NULL,
    status character varying(30) NOT NULL,
    cutoff_at timestamp with time zone NOT NULL,
    data_snapshot character varying(500),
    metrics json NOT NULL,
    note character varying(500) NOT NULL,
    created_at timestamp with time zone NOT NULL
);


--
-- Name: model_versions; Type: TABLE; Schema: model; Owner: -
--

CREATE TABLE model.model_versions (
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
-- Name: model_versions_id_seq; Type: SEQUENCE; Schema: model; Owner: -
--

CREATE SEQUENCE model.model_versions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: model_versions_id_seq; Type: SEQUENCE OWNED BY; Schema: model; Owner: -
--

ALTER SEQUENCE model.model_versions_id_seq OWNED BY model.model_versions.id;


--
-- Name: training_runs_id_seq; Type: SEQUENCE; Schema: model; Owner: -
--

CREATE SEQUENCE model.training_runs_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: training_runs_id_seq; Type: SEQUENCE OWNED BY; Schema: model; Owner: -
--

ALTER SEQUENCE model.training_runs_id_seq OWNED BY model.model_training_runs.id;


--
-- Name: actual_comparisons; Type: TABLE; Schema: prediction; Owner: -
--

CREATE TABLE prediction.actual_comparisons (
    id character varying(36) NOT NULL,
    ess_run_id character varying(36) NOT NULL,
    forecast_id integer,
    evaluated_at timestamp with time zone NOT NULL,
    document json NOT NULL
);


--
-- Name: forecast_auto_outputs; Type: TABLE; Schema: prediction; Owner: -
--

CREATE TABLE prediction.forecast_auto_outputs (
    id integer NOT NULL,
    run_id character varying(36) NOT NULL,
    scope_id character varying(100) NOT NULL,
    source character varying(100) NOT NULL,
    predictions json NOT NULL
);


--
-- Name: auto_forecast_outputs_id_seq; Type: SEQUENCE; Schema: prediction; Owner: -
--

CREATE SEQUENCE prediction.auto_forecast_outputs_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: auto_forecast_outputs_id_seq; Type: SEQUENCE OWNED BY; Schema: prediction; Owner: -
--

ALTER SEQUENCE prediction.auto_forecast_outputs_id_seq OWNED BY prediction.forecast_auto_outputs.id;


--
-- Name: distributions; Type: TABLE; Schema: prediction; Owner: -
--

CREATE TABLE prediction.distributions (
    id character varying(36) NOT NULL,
    ess_run_id character varying(36) NOT NULL,
    forecast_id integer,
    created_at timestamp with time zone NOT NULL,
    document json NOT NULL
);


--
-- Name: forecast_auto_inputs; Type: TABLE; Schema: prediction; Owner: -
--

CREATE TABLE prediction.forecast_auto_inputs (
    sha256 character varying(64) NOT NULL,
    target_date date NOT NULL,
    cutoff_at timestamp with time zone NOT NULL,
    payload json NOT NULL
);


--
-- Name: forecast_auto_runs; Type: TABLE; Schema: prediction; Owner: -
--

CREATE TABLE prediction.forecast_auto_runs (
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
-- Name: forecast_auto_workers; Type: TABLE; Schema: prediction; Owner: -
--

CREATE TABLE prediction.forecast_auto_workers (
    id character varying(30) NOT NULL,
    heartbeat_at timestamp with time zone NOT NULL,
    state json NOT NULL
);


--
-- Name: predictions; Type: TABLE; Schema: prediction; Owner: -
--

CREATE TABLE prediction.predictions (
    id integer NOT NULL,
    model_version_id integer NOT NULL,
    scope_id character varying(80) NOT NULL,
    target_at timestamp with time zone NOT NULL,
    cutoff_at timestamp with time zone NOT NULL,
    generation_kwh numeric(20,6) NOT NULL,
    created_at timestamp with time zone NOT NULL
);


--
-- Name: predictions_id_seq; Type: SEQUENCE; Schema: prediction; Owner: -
--

CREATE SEQUENCE prediction.predictions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: predictions_id_seq; Type: SEQUENCE OWNED BY; Schema: prediction; Owner: -
--

ALTER SEQUENCE prediction.predictions_id_seq OWNED BY prediction.predictions.id;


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
-- Name: ops_job_runs; Type: TABLE; Schema: system; Owner: -
--

CREATE TABLE system.ops_job_runs (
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
-- Name: job_runs_id_seq; Type: SEQUENCE; Schema: system; Owner: -
--

CREATE SEQUENCE system.job_runs_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: job_runs_id_seq; Type: SEQUENCE OWNED BY; Schema: system; Owner: -
--

ALTER SEQUENCE system.job_runs_id_seq OWNED BY system.ops_job_runs.id;


--
-- Name: ops_collector_state; Type: TABLE; Schema: system; Owner: -
--

CREATE TABLE system.ops_collector_state (
    name text NOT NULL,
    document jsonb NOT NULL,
    updated_at timestamp with time zone DEFAULT now()
);


--
-- Name: ops_database_catalog; Type: VIEW; Schema: system; Owner: -
--

CREATE VIEW system.ops_database_catalog AS
 SELECT n.nspname AS schema_name,
    c.relname AS relation_name,
    ((n.nspname)::text COLLATE "default") AS domain,
        CASE c.relkind
            WHEN 'v'::"char" THEN 'view'::text
            WHEN 'p'::"char" THEN 'partitioned table'::text
            ELSE 'table'::text
        END AS relation_type,
    (c.reltuples)::bigint AS estimated_rows,
        CASE
            WHEN (c.relkind = ANY (ARRAY['v'::"char", 'p'::"char"])) THEN (0)::bigint
            ELSE pg_total_relation_size((c.oid)::regclass)
        END AS total_bytes,
    obj_description(c.oid, 'pg_class'::name) AS description
   FROM (pg_class c
     JOIN pg_namespace n ON ((n.oid = c.relnamespace)))
  WHERE ((n.nspname = ANY (ARRAY['api'::name, 'model'::name, 'prediction'::name, 'ess'::name, 'settlement'::name, 'system'::name, 'web'::name, 'public'::name])) AND (c.relkind = ANY (ARRAY['r'::"char", 'p'::"char", 'v'::"char"])));


--
-- Name: VIEW ops_database_catalog; Type: COMMENT; Schema: system; Owner: -
--

COMMENT ON VIEW system.ops_database_catalog IS 'Domain inventory. Row estimates are statistics, not exact counts.';


--
-- Name: ops_ingestion_history; Type: TABLE; Schema: system; Owner: -
--

CREATE TABLE system.ops_ingestion_history (
    namespace text NOT NULL,
    object_name text NOT NULL,
    row_count bigint NOT NULL,
    migrated_at timestamp with time zone DEFAULT now()
);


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
-- Name: raw_ewp_live_calls; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_calls ATTACH PARTITION api.raw_ewp_live_calls FOR VALUES IN ('api_generation_ewp_live');


--
-- Name: raw_ewp_live_raw_responses; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_raw_responses ATTACH PARTITION api.raw_ewp_live_raw_responses FOR VALUES IN ('api_generation_ewp_live');


--
-- Name: raw_ewp_live_records; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_records ATTACH PARTITION api.raw_ewp_live_records FOR VALUES IN ('api_generation_ewp_live');


--
-- Name: raw_ewp_live_requests; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_requests ATTACH PARTITION api.raw_ewp_live_requests FOR VALUES IN ('api_generation_ewp_live');


--
-- Name: raw_ewp_live_revisions; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_revisions ATTACH PARTITION api.raw_ewp_live_revisions FOR VALUES IN ('api_generation_ewp_live');


--
-- Name: raw_iwest_history_calls; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_calls ATTACH PARTITION api.raw_iwest_history_calls FOR VALUES IN ('api_generation_iwest_history');


--
-- Name: raw_iwest_history_raw_responses; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_raw_responses ATTACH PARTITION api.raw_iwest_history_raw_responses FOR VALUES IN ('api_generation_iwest_history');


--
-- Name: raw_iwest_history_records; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_records ATTACH PARTITION api.raw_iwest_history_records FOR VALUES IN ('api_generation_iwest_history');


--
-- Name: raw_iwest_history_requests; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_requests ATTACH PARTITION api.raw_iwest_history_requests FOR VALUES IN ('api_generation_iwest_history');


--
-- Name: raw_iwest_history_revisions; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_revisions ATTACH PARTITION api.raw_iwest_history_revisions FOR VALUES IN ('api_generation_iwest_history');


--
-- Name: raw_iwest_live_calls; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_calls ATTACH PARTITION api.raw_iwest_live_calls FOR VALUES IN ('api_generation_iwest_live');


--
-- Name: raw_iwest_live_raw_responses; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_raw_responses ATTACH PARTITION api.raw_iwest_live_raw_responses FOR VALUES IN ('api_generation_iwest_live');


--
-- Name: raw_iwest_live_records; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_records ATTACH PARTITION api.raw_iwest_live_records FOR VALUES IN ('api_generation_iwest_live');


--
-- Name: raw_iwest_live_requests; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_requests ATTACH PARTITION api.raw_iwest_live_requests FOR VALUES IN ('api_generation_iwest_live');


--
-- Name: raw_iwest_live_revisions; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_revisions ATTACH PARTITION api.raw_iwest_live_revisions FOR VALUES IN ('api_generation_iwest_live');


--
-- Name: raw_iwest_recovery_calls; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_calls ATTACH PARTITION api.raw_iwest_recovery_calls FOR VALUES IN ('api_generation_iwest_recovery');


--
-- Name: raw_iwest_recovery_raw_responses; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_raw_responses ATTACH PARTITION api.raw_iwest_recovery_raw_responses FOR VALUES IN ('api_generation_iwest_recovery');


--
-- Name: raw_iwest_recovery_records; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_records ATTACH PARTITION api.raw_iwest_recovery_records FOR VALUES IN ('api_generation_iwest_recovery');


--
-- Name: raw_iwest_recovery_requests; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_requests ATTACH PARTITION api.raw_iwest_recovery_requests FOR VALUES IN ('api_generation_iwest_recovery');


--
-- Name: raw_iwest_recovery_revisions; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_revisions ATTACH PARTITION api.raw_iwest_recovery_revisions FOR VALUES IN ('api_generation_iwest_recovery');


--
-- Name: raw_iwest_repair_20261127_calls; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_calls ATTACH PARTITION api.raw_iwest_repair_20261127_calls FOR VALUES IN ('api_generation_iwest_repair_20261127');


--
-- Name: raw_iwest_repair_20261127_raw_responses; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_raw_responses ATTACH PARTITION api.raw_iwest_repair_20261127_raw_responses FOR VALUES IN ('api_generation_iwest_repair_20261127');


--
-- Name: raw_iwest_repair_20261127_records; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_records ATTACH PARTITION api.raw_iwest_repair_20261127_records FOR VALUES IN ('api_generation_iwest_repair_20261127');


--
-- Name: raw_iwest_repair_20261127_requests; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_requests ATTACH PARTITION api.raw_iwest_repair_20261127_requests FOR VALUES IN ('api_generation_iwest_repair_20261127');


--
-- Name: raw_iwest_repair_20261127_revisions; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_revisions ATTACH PARTITION api.raw_iwest_repair_20261127_revisions FOR VALUES IN ('api_generation_iwest_repair_20261127');


--
-- Name: raw_koen_history_calls; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_calls ATTACH PARTITION api.raw_koen_history_calls FOR VALUES IN ('api_generation_koen_history');


--
-- Name: raw_koen_history_raw_responses; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_raw_responses ATTACH PARTITION api.raw_koen_history_raw_responses FOR VALUES IN ('api_generation_koen_history');


--
-- Name: raw_koen_history_records; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_records ATTACH PARTITION api.raw_koen_history_records FOR VALUES IN ('api_generation_koen_history');


--
-- Name: raw_koen_history_requests; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_requests ATTACH PARTITION api.raw_koen_history_requests FOR VALUES IN ('api_generation_koen_history');


--
-- Name: raw_koen_history_revisions; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_revisions ATTACH PARTITION api.raw_koen_history_revisions FOR VALUES IN ('api_generation_koen_history');


--
-- Name: raw_koen_live_calls; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_calls ATTACH PARTITION api.raw_koen_live_calls FOR VALUES IN ('api_generation_koen_live');


--
-- Name: raw_koen_live_raw_responses; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_raw_responses ATTACH PARTITION api.raw_koen_live_raw_responses FOR VALUES IN ('api_generation_koen_live');


--
-- Name: raw_koen_live_records; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_records ATTACH PARTITION api.raw_koen_live_records FOR VALUES IN ('api_generation_koen_live');


--
-- Name: raw_koen_live_requests; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_requests ATTACH PARTITION api.raw_koen_live_requests FOR VALUES IN ('api_generation_koen_live');


--
-- Name: raw_koen_live_revisions; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_revisions ATTACH PARTITION api.raw_koen_live_revisions FOR VALUES IN ('api_generation_koen_live');


--
-- Name: raw_koen_repair_20261127_calls; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_calls ATTACH PARTITION api.raw_koen_repair_20261127_calls FOR VALUES IN ('api_generation_koen_repair_20261127');


--
-- Name: raw_koen_repair_20261127_raw_responses; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_raw_responses ATTACH PARTITION api.raw_koen_repair_20261127_raw_responses FOR VALUES IN ('api_generation_koen_repair_20261127');


--
-- Name: raw_koen_repair_20261127_records; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_records ATTACH PARTITION api.raw_koen_repair_20261127_records FOR VALUES IN ('api_generation_koen_repair_20261127');


--
-- Name: raw_koen_repair_20261127_requests; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_requests ATTACH PARTITION api.raw_koen_repair_20261127_requests FOR VALUES IN ('api_generation_koen_repair_20261127');


--
-- Name: raw_koen_repair_20261127_revisions; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_revisions ATTACH PARTITION api.raw_koen_repair_20261127_revisions FOR VALUES IN ('api_generation_koen_repair_20261127');


--
-- Name: raw_komipo_history_calls; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_calls ATTACH PARTITION api.raw_komipo_history_calls FOR VALUES IN ('api_generation_komipo_history');


--
-- Name: raw_komipo_history_raw_responses; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_raw_responses ATTACH PARTITION api.raw_komipo_history_raw_responses FOR VALUES IN ('api_generation_komipo_history');


--
-- Name: raw_komipo_history_records; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_records ATTACH PARTITION api.raw_komipo_history_records FOR VALUES IN ('api_generation_komipo_history');


--
-- Name: raw_komipo_history_requests; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_requests ATTACH PARTITION api.raw_komipo_history_requests FOR VALUES IN ('api_generation_komipo_history');


--
-- Name: raw_komipo_history_revisions; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_revisions ATTACH PARTITION api.raw_komipo_history_revisions FOR VALUES IN ('api_generation_komipo_history');


--
-- Name: raw_komipo_live_calls; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_calls ATTACH PARTITION api.raw_komipo_live_calls FOR VALUES IN ('api_generation_komipo_live');


--
-- Name: raw_komipo_live_raw_responses; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_raw_responses ATTACH PARTITION api.raw_komipo_live_raw_responses FOR VALUES IN ('api_generation_komipo_live');


--
-- Name: raw_komipo_live_records; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_records ATTACH PARTITION api.raw_komipo_live_records FOR VALUES IN ('api_generation_komipo_live');


--
-- Name: raw_komipo_live_requests; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_requests ATTACH PARTITION api.raw_komipo_live_requests FOR VALUES IN ('api_generation_komipo_live');


--
-- Name: raw_komipo_live_revisions; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_revisions ATTACH PARTITION api.raw_komipo_live_revisions FOR VALUES IN ('api_generation_komipo_live');


--
-- Name: raw_komipo_recovery_calls; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_calls ATTACH PARTITION api.raw_komipo_recovery_calls FOR VALUES IN ('api_generation_komipo_recovery');


--
-- Name: raw_komipo_recovery_raw_responses; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_raw_responses ATTACH PARTITION api.raw_komipo_recovery_raw_responses FOR VALUES IN ('api_generation_komipo_recovery');


--
-- Name: raw_komipo_recovery_records; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_records ATTACH PARTITION api.raw_komipo_recovery_records FOR VALUES IN ('api_generation_komipo_recovery');


--
-- Name: raw_komipo_recovery_requests; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_requests ATTACH PARTITION api.raw_komipo_recovery_requests FOR VALUES IN ('api_generation_komipo_recovery');


--
-- Name: raw_komipo_recovery_revisions; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_revisions ATTACH PARTITION api.raw_komipo_recovery_revisions FOR VALUES IN ('api_generation_komipo_recovery');


--
-- Name: raw_komipo_repair_20261127_calls; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_calls ATTACH PARTITION api.raw_komipo_repair_20261127_calls FOR VALUES IN ('api_generation_komipo_repair_20261127');


--
-- Name: raw_komipo_repair_20261127_raw_responses; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_raw_responses ATTACH PARTITION api.raw_komipo_repair_20261127_raw_responses FOR VALUES IN ('api_generation_komipo_repair_20261127');


--
-- Name: raw_komipo_repair_20261127_records; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_records ATTACH PARTITION api.raw_komipo_repair_20261127_records FOR VALUES IN ('api_generation_komipo_repair_20261127');


--
-- Name: raw_komipo_repair_20261127_requests; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_requests ATTACH PARTITION api.raw_komipo_repair_20261127_requests FOR VALUES IN ('api_generation_komipo_repair_20261127');


--
-- Name: raw_komipo_repair_20261127_revisions; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_revisions ATTACH PARTITION api.raw_komipo_repair_20261127_revisions FOR VALUES IN ('api_generation_komipo_repair_20261127');


--
-- Name: raw_kospo_history_calls; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_calls ATTACH PARTITION api.raw_kospo_history_calls FOR VALUES IN ('api_generation_kospo_history');


--
-- Name: raw_kospo_history_raw_responses; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_raw_responses ATTACH PARTITION api.raw_kospo_history_raw_responses FOR VALUES IN ('api_generation_kospo_history');


--
-- Name: raw_kospo_history_records; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_records ATTACH PARTITION api.raw_kospo_history_records FOR VALUES IN ('api_generation_kospo_history');


--
-- Name: raw_kospo_history_requests; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_requests ATTACH PARTITION api.raw_kospo_history_requests FOR VALUES IN ('api_generation_kospo_history');


--
-- Name: raw_kospo_history_revisions; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_revisions ATTACH PARTITION api.raw_kospo_history_revisions FOR VALUES IN ('api_generation_kospo_history');


--
-- Name: raw_kospo_live_calls; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_calls ATTACH PARTITION api.raw_kospo_live_calls FOR VALUES IN ('api_generation_kospo_live');


--
-- Name: raw_kospo_live_raw_responses; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_raw_responses ATTACH PARTITION api.raw_kospo_live_raw_responses FOR VALUES IN ('api_generation_kospo_live');


--
-- Name: raw_kospo_live_records; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_records ATTACH PARTITION api.raw_kospo_live_records FOR VALUES IN ('api_generation_kospo_live');


--
-- Name: raw_kospo_live_requests; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_requests ATTACH PARTITION api.raw_kospo_live_requests FOR VALUES IN ('api_generation_kospo_live');


--
-- Name: raw_kospo_live_revisions; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_revisions ATTACH PARTITION api.raw_kospo_live_revisions FOR VALUES IN ('api_generation_kospo_live');


--
-- Name: raw_kospo_repair_20261127_calls; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_calls ATTACH PARTITION api.raw_kospo_repair_20261127_calls FOR VALUES IN ('api_generation_kospo_repair_20261127');


--
-- Name: raw_kospo_repair_20261127_raw_responses; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_raw_responses ATTACH PARTITION api.raw_kospo_repair_20261127_raw_responses FOR VALUES IN ('api_generation_kospo_repair_20261127');


--
-- Name: raw_kospo_repair_20261127_records; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_records ATTACH PARTITION api.raw_kospo_repair_20261127_records FOR VALUES IN ('api_generation_kospo_repair_20261127');


--
-- Name: raw_kospo_repair_20261127_requests; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_requests ATTACH PARTITION api.raw_kospo_repair_20261127_requests FOR VALUES IN ('api_generation_kospo_repair_20261127');


--
-- Name: raw_kospo_repair_20261127_revisions; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_revisions ATTACH PARTITION api.raw_kospo_repair_20261127_revisions FOR VALUES IN ('api_generation_kospo_repair_20261127');


--
-- Name: raw_smp_history_calls; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_calls ATTACH PARTITION api.raw_smp_history_calls FOR VALUES IN ('api_market_smp_history');


--
-- Name: raw_smp_history_raw_responses; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_raw_responses ATTACH PARTITION api.raw_smp_history_raw_responses FOR VALUES IN ('api_market_smp_history');


--
-- Name: raw_smp_history_records; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_records ATTACH PARTITION api.raw_smp_history_records FOR VALUES IN ('api_market_smp_history');


--
-- Name: raw_smp_history_requests; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_requests ATTACH PARTITION api.raw_smp_history_requests FOR VALUES IN ('api_market_smp_history');


--
-- Name: raw_smp_history_revisions; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_revisions ATTACH PARTITION api.raw_smp_history_revisions FOR VALUES IN ('api_market_smp_history');


--
-- Name: raw_smp_live_calls; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_calls ATTACH PARTITION api.raw_smp_live_calls FOR VALUES IN ('api_market_smp_live');


--
-- Name: raw_smp_live_raw_responses; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_raw_responses ATTACH PARTITION api.raw_smp_live_raw_responses FOR VALUES IN ('api_market_smp_live');


--
-- Name: raw_smp_live_records; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_records ATTACH PARTITION api.raw_smp_live_records FOR VALUES IN ('api_market_smp_live');


--
-- Name: raw_smp_live_requests; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_requests ATTACH PARTITION api.raw_smp_live_requests FOR VALUES IN ('api_market_smp_live');


--
-- Name: raw_smp_live_revisions; Type: TABLE ATTACH; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_revisions ATTACH PARTITION api.raw_smp_live_revisions FOR VALUES IN ('api_market_smp_live');


--
-- Name: api_weather_calls id; Type: DEFAULT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.api_weather_calls ALTER COLUMN id SET DEFAULT nextval('api.open_meteo_calls_id_seq'::regclass);


--
-- Name: raw_ewp_live_calls id; Type: DEFAULT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_ewp_live_calls ALTER COLUMN id SET DEFAULT nextval('api.raw_ewp_live_calls_seq'::regclass);


--
-- Name: raw_iwest_history_calls id; Type: DEFAULT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_iwest_history_calls ALTER COLUMN id SET DEFAULT nextval('api.raw_iwest_history_calls_seq'::regclass);


--
-- Name: raw_iwest_live_calls id; Type: DEFAULT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_iwest_live_calls ALTER COLUMN id SET DEFAULT nextval('api.raw_iwest_live_calls_seq'::regclass);


--
-- Name: raw_iwest_recovery_calls id; Type: DEFAULT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_iwest_recovery_calls ALTER COLUMN id SET DEFAULT nextval('api.raw_iwest_recovery_calls_seq'::regclass);


--
-- Name: raw_iwest_repair_20261127_calls id; Type: DEFAULT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_iwest_repair_20261127_calls ALTER COLUMN id SET DEFAULT nextval('api.raw_iwest_repair_20261127_calls_seq'::regclass);


--
-- Name: raw_koen_history_calls id; Type: DEFAULT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_koen_history_calls ALTER COLUMN id SET DEFAULT nextval('api.raw_koen_history_calls_seq'::regclass);


--
-- Name: raw_koen_live_calls id; Type: DEFAULT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_koen_live_calls ALTER COLUMN id SET DEFAULT nextval('api.raw_koen_live_calls_seq'::regclass);


--
-- Name: raw_koen_repair_20261127_calls id; Type: DEFAULT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_koen_repair_20261127_calls ALTER COLUMN id SET DEFAULT nextval('api.raw_koen_repair_20261127_calls_seq'::regclass);


--
-- Name: raw_komipo_history_calls id; Type: DEFAULT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_komipo_history_calls ALTER COLUMN id SET DEFAULT nextval('api.raw_komipo_history_calls_seq'::regclass);


--
-- Name: raw_komipo_live_calls id; Type: DEFAULT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_komipo_live_calls ALTER COLUMN id SET DEFAULT nextval('api.raw_komipo_live_calls_seq'::regclass);


--
-- Name: raw_komipo_recovery_calls id; Type: DEFAULT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_komipo_recovery_calls ALTER COLUMN id SET DEFAULT nextval('api.raw_komipo_recovery_calls_seq'::regclass);


--
-- Name: raw_komipo_repair_20261127_calls id; Type: DEFAULT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_komipo_repair_20261127_calls ALTER COLUMN id SET DEFAULT nextval('api.raw_komipo_repair_20261127_calls_seq'::regclass);


--
-- Name: raw_kospo_history_calls id; Type: DEFAULT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_kospo_history_calls ALTER COLUMN id SET DEFAULT nextval('api.raw_kospo_history_calls_seq'::regclass);


--
-- Name: raw_kospo_live_calls id; Type: DEFAULT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_kospo_live_calls ALTER COLUMN id SET DEFAULT nextval('api.raw_kospo_live_calls_seq'::regclass);


--
-- Name: raw_kospo_repair_20261127_calls id; Type: DEFAULT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_kospo_repair_20261127_calls ALTER COLUMN id SET DEFAULT nextval('api.raw_kospo_repair_20261127_calls_seq'::regclass);


--
-- Name: raw_smp_history_calls id; Type: DEFAULT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_smp_history_calls ALTER COLUMN id SET DEFAULT nextval('api.raw_smp_history_calls_seq'::regclass);


--
-- Name: raw_smp_live_calls id; Type: DEFAULT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_smp_live_calls ALTER COLUMN id SET DEFAULT nextval('api.raw_smp_live_calls_seq'::regclass);


--
-- Name: forecast_lab_models id; Type: DEFAULT; Schema: model; Owner: -
--

ALTER TABLE ONLY model.forecast_lab_models ALTER COLUMN id SET DEFAULT nextval('model.forecast_experiment_models_id_seq'::regclass);


--
-- Name: model_training_runs id; Type: DEFAULT; Schema: model; Owner: -
--

ALTER TABLE ONLY model.model_training_runs ALTER COLUMN id SET DEFAULT nextval('model.training_runs_id_seq'::regclass);


--
-- Name: model_versions id; Type: DEFAULT; Schema: model; Owner: -
--

ALTER TABLE ONLY model.model_versions ALTER COLUMN id SET DEFAULT nextval('model.model_versions_id_seq'::regclass);


--
-- Name: forecast_auto_outputs id; Type: DEFAULT; Schema: prediction; Owner: -
--

ALTER TABLE ONLY prediction.forecast_auto_outputs ALTER COLUMN id SET DEFAULT nextval('prediction.auto_forecast_outputs_id_seq'::regclass);


--
-- Name: predictions id; Type: DEFAULT; Schema: prediction; Owner: -
--

ALTER TABLE ONLY prediction.predictions ALTER COLUMN id SET DEFAULT nextval('prediction.predictions_id_seq'::regclass);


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
-- Name: ops_job_runs id; Type: DEFAULT; Schema: system; Owner: -
--

ALTER TABLE ONLY system.ops_job_runs ALTER COLUMN id SET DEFAULT nextval('system.job_runs_id_seq'::regclass);


--
-- Name: assets assets_pkey; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.assets
    ADD CONSTRAINT assets_pkey PRIMARY KEY (scope_id);


--
-- Name: collection_streams collection_streams_directory_key; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.collection_streams
    ADD CONSTRAINT collection_streams_directory_key UNIQUE (directory);


--
-- Name: collection_streams collection_streams_pkey; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.collection_streams
    ADD CONSTRAINT collection_streams_pkey PRIMARY KEY (stream_id);


--
-- Name: api_location_sources collector_location_sources_pkey; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.api_location_sources
    ADD CONSTRAINT collector_location_sources_pkey PRIMARY KEY (sha256);


--
-- Name: api_location_audits collector_resource_location_audits_pkey; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.api_location_audits
    ADD CONSTRAINT collector_resource_location_audits_pkey PRIMARY KEY (source, resource);


--
-- Name: api_location_points collector_resource_locations_pkey; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.api_location_points
    ADD CONSTRAINT collector_resource_locations_pkey PRIMARY KEY (source, resource);


--
-- Name: api_resources collector_resource_registry_pkey; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.api_resources
    ADD CONSTRAINT collector_resource_registry_pkey PRIMARY KEY (source, resource);


--
-- Name: measurements measurements_pkey; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.measurements
    ADD CONSTRAINT measurements_pkey PRIMARY KEY (id);


--
-- Name: measurements measurements_source_record_key_key; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.measurements
    ADD CONSTRAINT measurements_source_record_key_key UNIQUE (source, record_key);


--
-- Name: api_weather_calls open_meteo_calls_pkey; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.api_weather_calls
    ADD CONSTRAINT open_meteo_calls_pkey PRIMARY KEY (id);


--
-- Name: api_weather_hourly open_meteo_hourly_pkey; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.api_weather_hourly
    ADD CONSTRAINT open_meteo_hourly_pkey PRIMARY KEY (request_id, target_at);


--
-- Name: api_weather_locations open_meteo_locations_pkey; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.api_weather_locations
    ADD CONSTRAINT open_meteo_locations_pkey PRIMARY KEY (location_id);


--
-- Name: api_weather_requests open_meteo_requests_pkey; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.api_weather_requests
    ADD CONSTRAINT open_meteo_requests_pkey PRIMARY KEY (request_id);


--
-- Name: api_weather_state open_meteo_state_pkey; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.api_weather_state
    ADD CONSTRAINT open_meteo_state_pkey PRIMARY KEY (key);


--
-- Name: api_weather_tasks open_meteo_tasks_pkey; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.api_weather_tasks
    ADD CONSTRAINT open_meteo_tasks_pkey PRIMARY KEY (task_id);


--
-- Name: api_plants plants_pkey; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.api_plants
    ADD CONSTRAINT plants_pkey PRIMARY KEY (id);


--
-- Name: prices prices_pkey; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.prices
    ADD CONSTRAINT prices_pkey PRIMARY KEY (id);


--
-- Name: prices prices_source_record_key_key; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.prices
    ADD CONSTRAINT prices_source_record_key_key UNIQUE (source, record_key);


--
-- Name: providers providers_pkey; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.providers
    ADD CONSTRAINT providers_pkey PRIMARY KEY (api_source);


--
-- Name: providers providers_service_source_key; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.providers
    ADD CONSTRAINT providers_service_source_key UNIQUE (service_source);


--
-- Name: providers providers_service_source_kind_key; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.providers
    ADD CONSTRAINT providers_service_source_kind_key UNIQUE (service_source, kind);


--
-- Name: raw_ewp_live_calls raw_ewp_live_calls_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_ewp_live_calls
    ADD CONSTRAINT raw_ewp_live_calls_idx0 PRIMARY KEY (id);


--
-- Name: raw_ewp_live_raw_responses raw_ewp_live_raw_responses_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_ewp_live_raw_responses
    ADD CONSTRAINT raw_ewp_live_raw_responses_idx0 PRIMARY KEY (path);


--
-- Name: raw_ewp_live_records raw_ewp_live_records_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_ewp_live_records
    ADD CONSTRAINT raw_ewp_live_records_idx0 PRIMARY KEY (day, resource);


--
-- Name: raw_ewp_live_requests raw_ewp_live_requests_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_ewp_live_requests
    ADD CONSTRAINT raw_ewp_live_requests_idx0 PRIMARY KEY (id);


--
-- Name: raw_iwest_history_calls raw_iwest_history_calls_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_iwest_history_calls
    ADD CONSTRAINT raw_iwest_history_calls_idx0 PRIMARY KEY (id);


--
-- Name: raw_iwest_history_raw_responses raw_iwest_history_raw_responses_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_iwest_history_raw_responses
    ADD CONSTRAINT raw_iwest_history_raw_responses_idx0 PRIMARY KEY (path);


--
-- Name: raw_iwest_history_records raw_iwest_history_records_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_iwest_history_records
    ADD CONSTRAINT raw_iwest_history_records_idx0 PRIMARY KEY (day, resource);


--
-- Name: raw_iwest_history_requests raw_iwest_history_requests_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_iwest_history_requests
    ADD CONSTRAINT raw_iwest_history_requests_idx0 PRIMARY KEY (id);


--
-- Name: raw_iwest_live_calls raw_iwest_live_calls_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_iwest_live_calls
    ADD CONSTRAINT raw_iwest_live_calls_idx0 PRIMARY KEY (id);


--
-- Name: raw_iwest_live_raw_responses raw_iwest_live_raw_responses_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_iwest_live_raw_responses
    ADD CONSTRAINT raw_iwest_live_raw_responses_idx0 PRIMARY KEY (path);


--
-- Name: raw_iwest_live_records raw_iwest_live_records_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_iwest_live_records
    ADD CONSTRAINT raw_iwest_live_records_idx0 PRIMARY KEY (day, resource);


--
-- Name: raw_iwest_live_requests raw_iwest_live_requests_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_iwest_live_requests
    ADD CONSTRAINT raw_iwest_live_requests_idx0 PRIMARY KEY (id);


--
-- Name: raw_iwest_recovery_calls raw_iwest_recovery_calls_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_iwest_recovery_calls
    ADD CONSTRAINT raw_iwest_recovery_calls_idx0 PRIMARY KEY (id);


--
-- Name: raw_iwest_recovery_raw_responses raw_iwest_recovery_raw_responses_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_iwest_recovery_raw_responses
    ADD CONSTRAINT raw_iwest_recovery_raw_responses_idx0 PRIMARY KEY (path);


--
-- Name: raw_iwest_recovery_records raw_iwest_recovery_records_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_iwest_recovery_records
    ADD CONSTRAINT raw_iwest_recovery_records_idx0 PRIMARY KEY (day, resource);


--
-- Name: raw_iwest_recovery_requests raw_iwest_recovery_requests_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_iwest_recovery_requests
    ADD CONSTRAINT raw_iwest_recovery_requests_idx0 PRIMARY KEY (id);


--
-- Name: raw_iwest_repair_20261127_calls raw_iwest_repair_20261127_calls_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_iwest_repair_20261127_calls
    ADD CONSTRAINT raw_iwest_repair_20261127_calls_idx0 PRIMARY KEY (id);


--
-- Name: raw_iwest_repair_20261127_raw_responses raw_iwest_repair_20261127_raw_responses_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_iwest_repair_20261127_raw_responses
    ADD CONSTRAINT raw_iwest_repair_20261127_raw_responses_idx0 PRIMARY KEY (path);


--
-- Name: raw_iwest_repair_20261127_records raw_iwest_repair_20261127_records_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_iwest_repair_20261127_records
    ADD CONSTRAINT raw_iwest_repair_20261127_records_idx0 PRIMARY KEY (day, resource);


--
-- Name: raw_iwest_repair_20261127_requests raw_iwest_repair_20261127_requests_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_iwest_repair_20261127_requests
    ADD CONSTRAINT raw_iwest_repair_20261127_requests_idx0 PRIMARY KEY (id);


--
-- Name: raw_koen_history_calls raw_koen_history_calls_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_koen_history_calls
    ADD CONSTRAINT raw_koen_history_calls_idx0 PRIMARY KEY (id);


--
-- Name: raw_koen_history_raw_responses raw_koen_history_raw_responses_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_koen_history_raw_responses
    ADD CONSTRAINT raw_koen_history_raw_responses_idx0 PRIMARY KEY (path);


--
-- Name: raw_koen_history_records raw_koen_history_records_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_koen_history_records
    ADD CONSTRAINT raw_koen_history_records_idx0 PRIMARY KEY (day, resource);


--
-- Name: raw_koen_history_requests raw_koen_history_requests_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_koen_history_requests
    ADD CONSTRAINT raw_koen_history_requests_idx0 PRIMARY KEY (id);


--
-- Name: raw_koen_live_calls raw_koen_live_calls_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_koen_live_calls
    ADD CONSTRAINT raw_koen_live_calls_idx0 PRIMARY KEY (id);


--
-- Name: raw_koen_live_raw_responses raw_koen_live_raw_responses_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_koen_live_raw_responses
    ADD CONSTRAINT raw_koen_live_raw_responses_idx0 PRIMARY KEY (path);


--
-- Name: raw_koen_live_records raw_koen_live_records_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_koen_live_records
    ADD CONSTRAINT raw_koen_live_records_idx0 PRIMARY KEY (day, resource);


--
-- Name: raw_koen_live_requests raw_koen_live_requests_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_koen_live_requests
    ADD CONSTRAINT raw_koen_live_requests_idx0 PRIMARY KEY (id);


--
-- Name: raw_koen_repair_20261127_calls raw_koen_repair_20261127_calls_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_koen_repair_20261127_calls
    ADD CONSTRAINT raw_koen_repair_20261127_calls_idx0 PRIMARY KEY (id);


--
-- Name: raw_koen_repair_20261127_raw_responses raw_koen_repair_20261127_raw_responses_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_koen_repair_20261127_raw_responses
    ADD CONSTRAINT raw_koen_repair_20261127_raw_responses_idx0 PRIMARY KEY (path);


--
-- Name: raw_koen_repair_20261127_records raw_koen_repair_20261127_records_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_koen_repair_20261127_records
    ADD CONSTRAINT raw_koen_repair_20261127_records_idx0 PRIMARY KEY (day, resource);


--
-- Name: raw_koen_repair_20261127_requests raw_koen_repair_20261127_requests_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_koen_repair_20261127_requests
    ADD CONSTRAINT raw_koen_repair_20261127_requests_idx0 PRIMARY KEY (id);


--
-- Name: raw_komipo_history_calls raw_komipo_history_calls_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_komipo_history_calls
    ADD CONSTRAINT raw_komipo_history_calls_idx0 PRIMARY KEY (id);


--
-- Name: raw_komipo_history_raw_responses raw_komipo_history_raw_responses_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_komipo_history_raw_responses
    ADD CONSTRAINT raw_komipo_history_raw_responses_idx0 PRIMARY KEY (path);


--
-- Name: raw_komipo_history_records raw_komipo_history_records_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_komipo_history_records
    ADD CONSTRAINT raw_komipo_history_records_idx0 PRIMARY KEY (day, resource);


--
-- Name: raw_komipo_history_requests raw_komipo_history_requests_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_komipo_history_requests
    ADD CONSTRAINT raw_komipo_history_requests_idx0 PRIMARY KEY (id);


--
-- Name: raw_komipo_live_calls raw_komipo_live_calls_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_komipo_live_calls
    ADD CONSTRAINT raw_komipo_live_calls_idx0 PRIMARY KEY (id);


--
-- Name: raw_komipo_live_raw_responses raw_komipo_live_raw_responses_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_komipo_live_raw_responses
    ADD CONSTRAINT raw_komipo_live_raw_responses_idx0 PRIMARY KEY (path);


--
-- Name: raw_komipo_live_records raw_komipo_live_records_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_komipo_live_records
    ADD CONSTRAINT raw_komipo_live_records_idx0 PRIMARY KEY (day, resource);


--
-- Name: raw_komipo_live_requests raw_komipo_live_requests_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_komipo_live_requests
    ADD CONSTRAINT raw_komipo_live_requests_idx0 PRIMARY KEY (id);


--
-- Name: raw_komipo_recovery_calls raw_komipo_recovery_calls_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_komipo_recovery_calls
    ADD CONSTRAINT raw_komipo_recovery_calls_idx0 PRIMARY KEY (id);


--
-- Name: raw_komipo_recovery_raw_responses raw_komipo_recovery_raw_responses_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_komipo_recovery_raw_responses
    ADD CONSTRAINT raw_komipo_recovery_raw_responses_idx0 PRIMARY KEY (path);


--
-- Name: raw_komipo_recovery_records raw_komipo_recovery_records_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_komipo_recovery_records
    ADD CONSTRAINT raw_komipo_recovery_records_idx0 PRIMARY KEY (day, resource);


--
-- Name: raw_komipo_recovery_requests raw_komipo_recovery_requests_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_komipo_recovery_requests
    ADD CONSTRAINT raw_komipo_recovery_requests_idx0 PRIMARY KEY (id);


--
-- Name: raw_komipo_repair_20261127_calls raw_komipo_repair_20261127_calls_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_komipo_repair_20261127_calls
    ADD CONSTRAINT raw_komipo_repair_20261127_calls_idx0 PRIMARY KEY (id);


--
-- Name: raw_komipo_repair_20261127_raw_responses raw_komipo_repair_20261127_raw_responses_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_komipo_repair_20261127_raw_responses
    ADD CONSTRAINT raw_komipo_repair_20261127_raw_responses_idx0 PRIMARY KEY (path);


--
-- Name: raw_komipo_repair_20261127_records raw_komipo_repair_20261127_records_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_komipo_repair_20261127_records
    ADD CONSTRAINT raw_komipo_repair_20261127_records_idx0 PRIMARY KEY (day, resource);


--
-- Name: raw_komipo_repair_20261127_requests raw_komipo_repair_20261127_requests_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_komipo_repair_20261127_requests
    ADD CONSTRAINT raw_komipo_repair_20261127_requests_idx0 PRIMARY KEY (id);


--
-- Name: raw_kospo_history_calls raw_kospo_history_calls_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_kospo_history_calls
    ADD CONSTRAINT raw_kospo_history_calls_idx0 PRIMARY KEY (id);


--
-- Name: raw_kospo_history_raw_responses raw_kospo_history_raw_responses_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_kospo_history_raw_responses
    ADD CONSTRAINT raw_kospo_history_raw_responses_idx0 PRIMARY KEY (path);


--
-- Name: raw_kospo_history_records raw_kospo_history_records_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_kospo_history_records
    ADD CONSTRAINT raw_kospo_history_records_idx0 PRIMARY KEY (day, resource);


--
-- Name: raw_kospo_history_requests raw_kospo_history_requests_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_kospo_history_requests
    ADD CONSTRAINT raw_kospo_history_requests_idx0 PRIMARY KEY (id);


--
-- Name: raw_kospo_live_calls raw_kospo_live_calls_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_kospo_live_calls
    ADD CONSTRAINT raw_kospo_live_calls_idx0 PRIMARY KEY (id);


--
-- Name: raw_kospo_live_raw_responses raw_kospo_live_raw_responses_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_kospo_live_raw_responses
    ADD CONSTRAINT raw_kospo_live_raw_responses_idx0 PRIMARY KEY (path);


--
-- Name: raw_kospo_live_records raw_kospo_live_records_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_kospo_live_records
    ADD CONSTRAINT raw_kospo_live_records_idx0 PRIMARY KEY (day, resource);


--
-- Name: raw_kospo_live_requests raw_kospo_live_requests_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_kospo_live_requests
    ADD CONSTRAINT raw_kospo_live_requests_idx0 PRIMARY KEY (id);


--
-- Name: raw_kospo_repair_20261127_calls raw_kospo_repair_20261127_calls_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_kospo_repair_20261127_calls
    ADD CONSTRAINT raw_kospo_repair_20261127_calls_idx0 PRIMARY KEY (id);


--
-- Name: raw_kospo_repair_20261127_raw_responses raw_kospo_repair_20261127_raw_responses_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_kospo_repair_20261127_raw_responses
    ADD CONSTRAINT raw_kospo_repair_20261127_raw_responses_idx0 PRIMARY KEY (path);


--
-- Name: raw_kospo_repair_20261127_records raw_kospo_repair_20261127_records_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_kospo_repair_20261127_records
    ADD CONSTRAINT raw_kospo_repair_20261127_records_idx0 PRIMARY KEY (day, resource);


--
-- Name: raw_kospo_repair_20261127_requests raw_kospo_repair_20261127_requests_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_kospo_repair_20261127_requests
    ADD CONSTRAINT raw_kospo_repair_20261127_requests_idx0 PRIMARY KEY (id);


--
-- Name: raw_smp_history_calls raw_smp_history_calls_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_smp_history_calls
    ADD CONSTRAINT raw_smp_history_calls_idx0 PRIMARY KEY (id);


--
-- Name: raw_smp_history_raw_responses raw_smp_history_raw_responses_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_smp_history_raw_responses
    ADD CONSTRAINT raw_smp_history_raw_responses_idx0 PRIMARY KEY (path);


--
-- Name: raw_smp_history_records raw_smp_history_records_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_smp_history_records
    ADD CONSTRAINT raw_smp_history_records_idx0 PRIMARY KEY (day, resource);


--
-- Name: raw_smp_history_requests raw_smp_history_requests_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_smp_history_requests
    ADD CONSTRAINT raw_smp_history_requests_idx0 PRIMARY KEY (id);


--
-- Name: raw_smp_live_calls raw_smp_live_calls_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_smp_live_calls
    ADD CONSTRAINT raw_smp_live_calls_idx0 PRIMARY KEY (id);


--
-- Name: raw_smp_live_raw_responses raw_smp_live_raw_responses_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_smp_live_raw_responses
    ADD CONSTRAINT raw_smp_live_raw_responses_idx0 PRIMARY KEY (path);


--
-- Name: raw_smp_live_records raw_smp_live_records_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_smp_live_records
    ADD CONSTRAINT raw_smp_live_records_idx0 PRIMARY KEY (day, resource);


--
-- Name: raw_smp_live_requests raw_smp_live_requests_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_smp_live_requests
    ADD CONSTRAINT raw_smp_live_requests_idx0 PRIMARY KEY (id);


--
-- Name: raw_usage_blocks raw_usage_blocks_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_usage_blocks
    ADD CONSTRAINT raw_usage_blocks_idx0 PRIMARY KEY (source, day);


--
-- Name: raw_usage_calls raw_usage_calls_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_usage_calls
    ADD CONSTRAINT raw_usage_calls_idx0 PRIMARY KEY (id);


--
-- Name: raw_usage_raw_responses raw_usage_raw_responses_idx0; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_usage_raw_responses
    ADD CONSTRAINT raw_usage_raw_responses_idx0 PRIMARY KEY (path);


--
-- Name: api_resources resource_provider_asset_identity; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.api_resources
    ADD CONSTRAINT resource_provider_asset_identity UNIQUE (service_source, scope_id);


--
-- Name: service_forecasts service_forecasts_pkey; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.service_forecasts
    ADD CONSTRAINT service_forecasts_pkey PRIMARY KEY (id);


--
-- Name: service_forecasts service_forecasts_source_record_key_key; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.service_forecasts
    ADD CONSTRAINT service_forecasts_source_record_key_key UNIQUE (source, record_key);


--
-- Name: api_dataset_rows source_dataset_rows_pkey; Type: CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.api_dataset_rows
    ADD CONSTRAINT source_dataset_rows_pkey PRIMARY KEY (dataset, row_number);


--
-- Name: dispatch_steps dispatch_steps_pkey; Type: CONSTRAINT; Schema: ess; Owner: -
--

ALTER TABLE ONLY ess.dispatch_steps
    ADD CONSTRAINT dispatch_steps_pkey PRIMARY KEY (run_id, path, hour_index);


--
-- Name: optimization_runs optimization_runs_pkey; Type: CONSTRAINT; Schema: ess; Owner: -
--

ALTER TABLE ONLY ess.optimization_runs
    ADD CONSTRAINT optimization_runs_pkey PRIMARY KEY (id);


--
-- Name: forecast_lab_models forecast_experiment_models_experiment_id_model_id_key; Type: CONSTRAINT; Schema: model; Owner: -
--

ALTER TABLE ONLY model.forecast_lab_models
    ADD CONSTRAINT forecast_experiment_models_experiment_id_model_id_key UNIQUE (experiment_id, model_id);


--
-- Name: forecast_lab_models forecast_experiment_models_pkey; Type: CONSTRAINT; Schema: model; Owner: -
--

ALTER TABLE ONLY model.forecast_lab_models
    ADD CONSTRAINT forecast_experiment_models_pkey PRIMARY KEY (id);


--
-- Name: forecast_lab_runs forecast_experiments_pkey; Type: CONSTRAINT; Schema: model; Owner: -
--

ALTER TABLE ONLY model.forecast_lab_runs
    ADD CONSTRAINT forecast_experiments_pkey PRIMARY KEY (id);


--
-- Name: model_analysis_catalog model_analysis_catalog_pkey; Type: CONSTRAINT; Schema: model; Owner: -
--

ALTER TABLE ONLY model.model_analysis_catalog
    ADD CONSTRAINT model_analysis_catalog_pkey PRIMARY KEY (id);


--
-- Name: model_analysis_variants model_analysis_variants_pkey; Type: CONSTRAINT; Schema: model; Owner: -
--

ALTER TABLE ONLY model.model_analysis_variants
    ADD CONSTRAINT model_analysis_variants_pkey PRIMARY KEY (id);


--
-- Name: model_artifact_blobs model_artifact_blobs_pkey; Type: CONSTRAINT; Schema: model; Owner: -
--

ALTER TABLE ONLY model.model_artifact_blobs
    ADD CONSTRAINT model_artifact_blobs_pkey PRIMARY KEY (sha256);


--
-- Name: model_versions model_identity; Type: CONSTRAINT; Schema: model; Owner: -
--

ALTER TABLE ONLY model.model_versions
    ADD CONSTRAINT model_identity UNIQUE (version, sha256);


--
-- Name: model_versions model_versions_pkey; Type: CONSTRAINT; Schema: model; Owner: -
--

ALTER TABLE ONLY model.model_versions
    ADD CONSTRAINT model_versions_pkey PRIMARY KEY (id);


--
-- Name: model_versions model_versions_version_key; Type: CONSTRAINT; Schema: model; Owner: -
--

ALTER TABLE ONLY model.model_versions
    ADD CONSTRAINT model_versions_version_key UNIQUE (version);


--
-- Name: forecast_lab_workers prediction_lab_workers_pkey; Type: CONSTRAINT; Schema: model; Owner: -
--

ALTER TABLE ONLY model.forecast_lab_workers
    ADD CONSTRAINT prediction_lab_workers_pkey PRIMARY KEY (id);


--
-- Name: model_training_runs training_runs_pkey; Type: CONSTRAINT; Schema: model; Owner: -
--

ALTER TABLE ONLY model.model_training_runs
    ADD CONSTRAINT training_runs_pkey PRIMARY KEY (id);


--
-- Name: actual_comparisons actual_comparisons_ess_run_id_key; Type: CONSTRAINT; Schema: prediction; Owner: -
--

ALTER TABLE ONLY prediction.actual_comparisons
    ADD CONSTRAINT actual_comparisons_ess_run_id_key UNIQUE (ess_run_id);


--
-- Name: actual_comparisons actual_comparisons_pkey; Type: CONSTRAINT; Schema: prediction; Owner: -
--

ALTER TABLE ONLY prediction.actual_comparisons
    ADD CONSTRAINT actual_comparisons_pkey PRIMARY KEY (id);


--
-- Name: forecast_auto_inputs auto_forecast_inputs_pkey; Type: CONSTRAINT; Schema: prediction; Owner: -
--

ALTER TABLE ONLY prediction.forecast_auto_inputs
    ADD CONSTRAINT auto_forecast_inputs_pkey PRIMARY KEY (sha256);


--
-- Name: forecast_auto_outputs auto_forecast_outputs_pkey; Type: CONSTRAINT; Schema: prediction; Owner: -
--

ALTER TABLE ONLY prediction.forecast_auto_outputs
    ADD CONSTRAINT auto_forecast_outputs_pkey PRIMARY KEY (id);


--
-- Name: forecast_auto_outputs auto_forecast_outputs_run_id_scope_id_key; Type: CONSTRAINT; Schema: prediction; Owner: -
--

ALTER TABLE ONLY prediction.forecast_auto_outputs
    ADD CONSTRAINT auto_forecast_outputs_run_id_scope_id_key UNIQUE (run_id, scope_id);


--
-- Name: forecast_auto_runs auto_forecast_runs_input_sha256_model_sha256_model_id_key; Type: CONSTRAINT; Schema: prediction; Owner: -
--

ALTER TABLE ONLY prediction.forecast_auto_runs
    ADD CONSTRAINT auto_forecast_runs_input_sha256_model_sha256_model_id_key UNIQUE (input_sha256, model_sha256, model_id);


--
-- Name: forecast_auto_runs auto_forecast_runs_pkey; Type: CONSTRAINT; Schema: prediction; Owner: -
--

ALTER TABLE ONLY prediction.forecast_auto_runs
    ADD CONSTRAINT auto_forecast_runs_pkey PRIMARY KEY (id);


--
-- Name: forecast_auto_workers auto_forecast_workers_pkey; Type: CONSTRAINT; Schema: prediction; Owner: -
--

ALTER TABLE ONLY prediction.forecast_auto_workers
    ADD CONSTRAINT auto_forecast_workers_pkey PRIMARY KEY (id);


--
-- Name: distributions distributions_ess_run_id_key; Type: CONSTRAINT; Schema: prediction; Owner: -
--

ALTER TABLE ONLY prediction.distributions
    ADD CONSTRAINT distributions_ess_run_id_key UNIQUE (ess_run_id);


--
-- Name: distributions distributions_pkey; Type: CONSTRAINT; Schema: prediction; Owner: -
--

ALTER TABLE ONLY prediction.distributions
    ADD CONSTRAINT distributions_pkey PRIMARY KEY (id);


--
-- Name: predictions predictions_model_version_id_scope_id_target_at_cutoff_at_key; Type: CONSTRAINT; Schema: prediction; Owner: -
--

ALTER TABLE ONLY prediction.predictions
    ADD CONSTRAINT predictions_model_version_id_scope_id_target_at_cutoff_at_key UNIQUE (model_version_id, scope_id, target_at, cutoff_at);


--
-- Name: predictions predictions_pkey; Type: CONSTRAINT; Schema: prediction; Owner: -
--

ALTER TABLE ONLY prediction.predictions
    ADD CONSTRAINT predictions_pkey PRIMARY KEY (id);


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
-- Name: ops_ingestion_history collector_migrations_pkey; Type: CONSTRAINT; Schema: system; Owner: -
--

ALTER TABLE ONLY system.ops_ingestion_history
    ADD CONSTRAINT collector_migrations_pkey PRIMARY KEY (namespace, object_name);


--
-- Name: ops_collector_state collector_runtime_state_pkey; Type: CONSTRAINT; Schema: system; Owner: -
--

ALTER TABLE ONLY system.ops_collector_state
    ADD CONSTRAINT collector_runtime_state_pkey PRIMARY KEY (name);


--
-- Name: demo_observations demo_observations_pkey; Type: CONSTRAINT; Schema: system; Owner: -
--

ALTER TABLE ONLY system.demo_observations
    ADD CONSTRAINT demo_observations_pkey PRIMARY KEY (id);


--
-- Name: demo_observations demo_observations_source_record_key_key; Type: CONSTRAINT; Schema: system; Owner: -
--

ALTER TABLE ONLY system.demo_observations
    ADD CONSTRAINT demo_observations_source_record_key_key UNIQUE (source, record_key);


--
-- Name: ops_job_runs job_runs_job_key_key; Type: CONSTRAINT; Schema: system; Owner: -
--

ALTER TABLE ONLY system.ops_job_runs
    ADD CONSTRAINT job_runs_job_key_key UNIQUE (job_key);


--
-- Name: ops_job_runs job_runs_pkey; Type: CONSTRAINT; Schema: system; Owner: -
--

ALTER TABLE ONLY system.ops_job_runs
    ADD CONSTRAINT job_runs_pkey PRIMARY KEY (id);


--
-- Name: web_assets web_assets_pkey; Type: CONSTRAINT; Schema: web; Owner: -
--

ALTER TABLE ONLY web.web_assets
    ADD CONSTRAINT web_assets_pkey PRIMARY KEY (path);


--
-- Name: ix_open_meteo_web_summary; Type: INDEX; Schema: api; Owner: -
--

CREATE INDEX ix_open_meteo_web_summary ON api.api_weather_hourly USING btree (model, mode) INCLUDE (target_at, received_at);


--
-- Name: measurements_scope_time; Type: INDEX; Schema: api; Owner: -
--

CREATE INDEX measurements_scope_time ON api.measurements USING btree (scope_id, source, observed_at) INCLUDE (available_at, collected_at);


--
-- Name: measurements_source_time; Type: INDEX; Schema: api; Owner: -
--

CREATE INDEX measurements_source_time ON api.measurements USING btree (source, observed_at);


--
-- Name: open_meteo_calls_at; Type: INDEX; Schema: api; Owner: -
--

CREATE INDEX open_meteo_calls_at ON api.api_weather_calls USING btree (at);


--
-- Name: open_meteo_hourly_target; Type: INDEX; Schema: api; Owner: -
--

CREATE INDEX open_meteo_hourly_target ON api.api_weather_hourly USING btree (location_id, model, target_at);


--
-- Name: open_meteo_requests_live; Type: INDEX; Schema: api; Owner: -
--

CREATE INDEX open_meteo_requests_live ON api.api_weather_requests USING btree (mode, model, received_at);


--
-- Name: open_meteo_tasks_due; Type: INDEX; Schema: api; Owner: -
--

CREATE INDEX open_meteo_tasks_due ON api.api_weather_tasks USING btree (state, due_at, start_date);


--
-- Name: prices_scope_time; Type: INDEX; Schema: api; Owner: -
--

CREATE INDEX prices_scope_time ON api.prices USING btree (scope_id, source, observed_at) INCLUDE (available_at, collected_at);


--
-- Name: prices_source_time; Type: INDEX; Schema: api; Owner: -
--

CREATE INDEX prices_source_time ON api.prices USING btree (source, observed_at);


--
-- Name: raw_usage_calls_idx1; Type: INDEX; Schema: api; Owner: -
--

CREATE UNIQUE INDEX raw_usage_calls_idx1 ON api.raw_usage_calls USING btree (source, at);


--
-- Name: raw_usage_calls_idx2; Type: INDEX; Schema: api; Owner: -
--

CREATE INDEX raw_usage_calls_idx2 ON api.raw_usage_calls USING btree (source, day);


--
-- Name: service_forecasts_scope_time; Type: INDEX; Schema: api; Owner: -
--

CREATE INDEX service_forecasts_scope_time ON api.service_forecasts USING btree (scope_id, source, observed_at) INCLUDE (available_at, collected_at);


--
-- Name: service_forecasts_source_time; Type: INDEX; Schema: api; Owner: -
--

CREATE INDEX service_forecasts_source_time ON api.service_forecasts USING btree (source, observed_at);


--
-- Name: ess_runs_created; Type: INDEX; Schema: ess; Owner: -
--

CREATE INDEX ess_runs_created ON ess.optimization_runs USING btree (created_at);


--
-- Name: ix_forecast_experiment_models_experiment_id; Type: INDEX; Schema: model; Owner: -
--

CREATE INDEX ix_forecast_experiment_models_experiment_id ON model.forecast_lab_models USING btree (experiment_id);


--
-- Name: ix_forecast_experiments_scope_id; Type: INDEX; Schema: model; Owner: -
--

CREATE INDEX ix_forecast_experiments_scope_id ON model.forecast_lab_runs USING btree (scope_id);


--
-- Name: ix_model_analysis_variants_family; Type: INDEX; Schema: model; Owner: -
--

CREATE INDEX ix_model_analysis_variants_family ON model.model_analysis_variants USING btree (family);


--
-- Name: uq_single_active_model; Type: INDEX; Schema: model; Owner: -
--

CREATE UNIQUE INDEX uq_single_active_model ON model.model_versions USING btree (active) WHERE active;


--
-- Name: ix_auto_forecast_inputs_target_date; Type: INDEX; Schema: prediction; Owner: -
--

CREATE INDEX ix_auto_forecast_inputs_target_date ON prediction.forecast_auto_inputs USING btree (target_date);


--
-- Name: ix_auto_forecast_outputs_run_id; Type: INDEX; Schema: prediction; Owner: -
--

CREATE INDEX ix_auto_forecast_outputs_run_id ON prediction.forecast_auto_outputs USING btree (run_id);


--
-- Name: ix_auto_forecast_outputs_scope_id; Type: INDEX; Schema: prediction; Owner: -
--

CREATE INDEX ix_auto_forecast_outputs_scope_id ON prediction.forecast_auto_outputs USING btree (scope_id);


--
-- Name: ix_auto_forecast_runs_target_date; Type: INDEX; Schema: prediction; Owner: -
--

CREATE INDEX ix_auto_forecast_runs_target_date ON prediction.forecast_auto_runs USING btree (target_date);


--
-- Name: ix_predictions_scope_id; Type: INDEX; Schema: prediction; Owner: -
--

CREATE INDEX ix_predictions_scope_id ON prediction.predictions USING btree (scope_id);


--
-- Name: ix_predictions_target_at; Type: INDEX; Schema: prediction; Owner: -
--

CREATE INDEX ix_predictions_target_at ON prediction.predictions USING btree (target_at);


--
-- Name: prediction_comparisons_forecast; Type: INDEX; Schema: prediction; Owner: -
--

CREATE INDEX prediction_comparisons_forecast ON prediction.actual_comparisons USING btree (forecast_id);


--
-- Name: prediction_distributions_forecast; Type: INDEX; Schema: prediction; Owner: -
--

CREATE INDEX prediction_distributions_forecast ON prediction.distributions USING btree (forecast_id);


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
-- Name: demo_observations_scope_time; Type: INDEX; Schema: system; Owner: -
--

CREATE INDEX demo_observations_scope_time ON system.demo_observations USING btree (scope_id, source, observed_at) INCLUDE (available_at, collected_at);


--
-- Name: demo_observations_source_time; Type: INDEX; Schema: system; Owner: -
--

CREATE INDEX demo_observations_source_time ON system.demo_observations USING btree (source, observed_at);


--
-- Name: api_plants plant_asset; Type: TRIGGER; Schema: api; Owner: -
--

CREATE TRIGGER plant_asset BEFORE INSERT OR UPDATE OF id, name ON api.api_plants FOR EACH ROW EXECUTE FUNCTION api.sync_plant_asset();


--
-- Name: api_resources resource_asset; Type: TRIGGER; Schema: api; Owner: -
--

CREATE TRIGGER resource_asset BEFORE INSERT OR UPDATE OF scope_id, name ON api.api_resources FOR EACH ROW EXECUTE FUNCTION api.sync_resource_asset();


--
-- Name: measurements measurements_asset_fk; Type: FK CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.measurements
    ADD CONSTRAINT measurements_asset_fk FOREIGN KEY (source, scope_id) REFERENCES api.api_resources(service_source, scope_id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: measurements measurements_provider_fk; Type: FK CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.measurements
    ADD CONSTRAINT measurements_provider_fk FOREIGN KEY (source, kind) REFERENCES api.providers(service_source, kind) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: api_weather_hourly open_meteo_hourly_request_id_fkey; Type: FK CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.api_weather_hourly
    ADD CONSTRAINT open_meteo_hourly_request_id_fkey FOREIGN KEY (request_id) REFERENCES api.api_weather_requests(request_id);


--
-- Name: api_plants plants_asset_fk; Type: FK CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.api_plants
    ADD CONSTRAINT plants_asset_fk FOREIGN KEY (id) REFERENCES api.assets(scope_id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: api_location_points points_resource_fk; Type: FK CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.api_location_points
    ADD CONSTRAINT points_resource_fk FOREIGN KEY (source, resource) REFERENCES api.api_resources(source, resource) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: prices prices_provider_fk; Type: FK CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.prices
    ADD CONSTRAINT prices_provider_fk FOREIGN KEY (source, kind) REFERENCES api.providers(service_source, kind) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: raw_calls raw_calls_stream_id_fkey; Type: FK CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE api.raw_calls
    ADD CONSTRAINT raw_calls_stream_id_fkey FOREIGN KEY (stream_id) REFERENCES api.collection_streams(stream_id);


--
-- Name: raw_raw_responses raw_raw_responses_stream_id_fkey; Type: FK CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE api.raw_raw_responses
    ADD CONSTRAINT raw_raw_responses_stream_id_fkey FOREIGN KEY (stream_id) REFERENCES api.collection_streams(stream_id);


--
-- Name: raw_records raw_records_stream_id_fkey; Type: FK CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE api.raw_records
    ADD CONSTRAINT raw_records_stream_id_fkey FOREIGN KEY (stream_id) REFERENCES api.collection_streams(stream_id);


--
-- Name: raw_requests raw_requests_stream_id_fkey; Type: FK CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE api.raw_requests
    ADD CONSTRAINT raw_requests_stream_id_fkey FOREIGN KEY (stream_id) REFERENCES api.collection_streams(stream_id);


--
-- Name: raw_revisions raw_revisions_stream_id_fkey; Type: FK CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE api.raw_revisions
    ADD CONSTRAINT raw_revisions_stream_id_fkey FOREIGN KEY (stream_id) REFERENCES api.collection_streams(stream_id);


--
-- Name: raw_usage_blocks raw_usage_blocks_stream_id_fkey; Type: FK CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_usage_blocks
    ADD CONSTRAINT raw_usage_blocks_stream_id_fkey FOREIGN KEY (stream_id) REFERENCES api.collection_streams(stream_id);


--
-- Name: raw_usage_calls raw_usage_calls_stream_id_fkey; Type: FK CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_usage_calls
    ADD CONSTRAINT raw_usage_calls_stream_id_fkey FOREIGN KEY (stream_id) REFERENCES api.collection_streams(stream_id);


--
-- Name: raw_usage_raw_responses raw_usage_raw_responses_stream_id_fkey; Type: FK CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.raw_usage_raw_responses
    ADD CONSTRAINT raw_usage_raw_responses_stream_id_fkey FOREIGN KEY (stream_id) REFERENCES api.collection_streams(stream_id);


--
-- Name: api_resources resources_asset_fk; Type: FK CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.api_resources
    ADD CONSTRAINT resources_asset_fk FOREIGN KEY (scope_id) REFERENCES api.assets(scope_id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: api_resources resources_provider_fk; Type: FK CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.api_resources
    ADD CONSTRAINT resources_provider_fk FOREIGN KEY (source) REFERENCES api.providers(api_source) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: service_forecasts service_forecasts_provider_fk; Type: FK CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.service_forecasts
    ADD CONSTRAINT service_forecasts_provider_fk FOREIGN KEY (source, kind) REFERENCES api.providers(service_source, kind) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: service_forecasts service_forecasts_request_fk; Type: FK CONSTRAINT; Schema: api; Owner: -
--

ALTER TABLE ONLY api.service_forecasts
    ADD CONSTRAINT service_forecasts_request_fk FOREIGN KEY (request_id) REFERENCES api.api_weather_requests(request_id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: dispatch_steps dispatch_steps_run_id_fkey; Type: FK CONSTRAINT; Schema: ess; Owner: -
--

ALTER TABLE ONLY ess.dispatch_steps
    ADD CONSTRAINT dispatch_steps_run_id_fkey FOREIGN KEY (run_id) REFERENCES ess.optimization_runs(id);


--
-- Name: optimization_runs optimization_runs_forecast_id_fkey; Type: FK CONSTRAINT; Schema: ess; Owner: -
--

ALTER TABLE ONLY ess.optimization_runs
    ADD CONSTRAINT optimization_runs_forecast_id_fkey FOREIGN KEY (forecast_id) REFERENCES prediction.forecast_auto_outputs(id);


--
-- Name: forecast_lab_models forecast_experiment_models_experiment_id_fkey; Type: FK CONSTRAINT; Schema: model; Owner: -
--

ALTER TABLE ONLY model.forecast_lab_models
    ADD CONSTRAINT forecast_experiment_models_experiment_id_fkey FOREIGN KEY (experiment_id) REFERENCES model.forecast_lab_runs(id);


--
-- Name: model_versions model_versions_training_run_id_fkey; Type: FK CONSTRAINT; Schema: model; Owner: -
--

ALTER TABLE ONLY model.model_versions
    ADD CONSTRAINT model_versions_training_run_id_fkey FOREIGN KEY (training_run_id) REFERENCES model.model_training_runs(id);


--
-- Name: actual_comparisons actual_comparisons_ess_run_id_fkey; Type: FK CONSTRAINT; Schema: prediction; Owner: -
--

ALTER TABLE ONLY prediction.actual_comparisons
    ADD CONSTRAINT actual_comparisons_ess_run_id_fkey FOREIGN KEY (ess_run_id) REFERENCES ess.optimization_runs(id);


--
-- Name: actual_comparisons actual_comparisons_forecast_id_fkey; Type: FK CONSTRAINT; Schema: prediction; Owner: -
--

ALTER TABLE ONLY prediction.actual_comparisons
    ADD CONSTRAINT actual_comparisons_forecast_id_fkey FOREIGN KEY (forecast_id) REFERENCES prediction.forecast_auto_outputs(id);


--
-- Name: forecast_auto_outputs auto_forecast_outputs_run_id_fkey; Type: FK CONSTRAINT; Schema: prediction; Owner: -
--

ALTER TABLE ONLY prediction.forecast_auto_outputs
    ADD CONSTRAINT auto_forecast_outputs_run_id_fkey FOREIGN KEY (run_id) REFERENCES prediction.forecast_auto_runs(id);


--
-- Name: forecast_auto_runs auto_forecast_runs_input_sha256_fkey; Type: FK CONSTRAINT; Schema: prediction; Owner: -
--

ALTER TABLE ONLY prediction.forecast_auto_runs
    ADD CONSTRAINT auto_forecast_runs_input_sha256_fkey FOREIGN KEY (input_sha256) REFERENCES prediction.forecast_auto_inputs(sha256);


--
-- Name: forecast_auto_runs auto_model_identity_fk; Type: FK CONSTRAINT; Schema: prediction; Owner: -
--

ALTER TABLE ONLY prediction.forecast_auto_runs
    ADD CONSTRAINT auto_model_identity_fk FOREIGN KEY (model_id, model_sha256) REFERENCES model.model_versions(version, sha256) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: distributions distributions_ess_run_id_fkey; Type: FK CONSTRAINT; Schema: prediction; Owner: -
--

ALTER TABLE ONLY prediction.distributions
    ADD CONSTRAINT distributions_ess_run_id_fkey FOREIGN KEY (ess_run_id) REFERENCES ess.optimization_runs(id);


--
-- Name: distributions distributions_forecast_id_fkey; Type: FK CONSTRAINT; Schema: prediction; Owner: -
--

ALTER TABLE ONLY prediction.distributions
    ADD CONSTRAINT distributions_forecast_id_fkey FOREIGN KEY (forecast_id) REFERENCES prediction.forecast_auto_outputs(id);


--
-- Name: forecast_auto_outputs outputs_asset_fk; Type: FK CONSTRAINT; Schema: prediction; Owner: -
--

ALTER TABLE ONLY prediction.forecast_auto_outputs
    ADD CONSTRAINT outputs_asset_fk FOREIGN KEY (source, scope_id) REFERENCES api.api_resources(service_source, scope_id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: forecast_auto_outputs outputs_provider_fk; Type: FK CONSTRAINT; Schema: prediction; Owner: -
--

ALTER TABLE ONLY prediction.forecast_auto_outputs
    ADD CONSTRAINT outputs_provider_fk FOREIGN KEY (source) REFERENCES api.providers(service_source) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: predictions predictions_model_version_id_fkey; Type: FK CONSTRAINT; Schema: prediction; Owner: -
--

ALTER TABLE ONLY prediction.predictions
    ADD CONSTRAINT predictions_model_version_id_fkey FOREIGN KEY (model_version_id) REFERENCES model.model_versions(id);


--
-- Name: settlements settlements_prediction_id_fkey; Type: FK CONSTRAINT; Schema: settlement; Owner: -
--

ALTER TABLE ONLY settlement.settlements
    ADD CONSTRAINT settlements_prediction_id_fkey FOREIGN KEY (prediction_id) REFERENCES prediction.predictions(id);


--
-- Name: vpp_memberships vpp_memberships_plant_id_fkey; Type: FK CONSTRAINT; Schema: settlement; Owner: -
--

ALTER TABLE ONLY settlement.vpp_memberships
    ADD CONSTRAINT vpp_memberships_plant_id_fkey FOREIGN KEY (plant_id) REFERENCES api.api_plants(id);


--
-- Name: vpp_memberships vpp_memberships_portfolio_id_fkey; Type: FK CONSTRAINT; Schema: settlement; Owner: -
--

ALTER TABLE ONLY settlement.vpp_memberships
    ADD CONSTRAINT vpp_memberships_portfolio_id_fkey FOREIGN KEY (portfolio_id) REFERENCES settlement.vpp_portfolios(id);


--
-- Name: vpp_settlements vpp_settlements_model_version_id_fkey; Type: FK CONSTRAINT; Schema: settlement; Owner: -
--

ALTER TABLE ONLY settlement.vpp_settlements
    ADD CONSTRAINT vpp_settlements_model_version_id_fkey FOREIGN KEY (model_version_id) REFERENCES model.model_versions(id);


--
-- Name: vpp_settlements vpp_settlements_portfolio_id_fkey; Type: FK CONSTRAINT; Schema: settlement; Owner: -
--

ALTER TABLE ONLY settlement.vpp_settlements
    ADD CONSTRAINT vpp_settlements_portfolio_id_fkey FOREIGN KEY (portfolio_id) REFERENCES settlement.vpp_portfolios(id);


--
-- PostgreSQL database dump complete
--

\unrestrict mnoyXR8IAIsZjLJPw4zINmyxES3BTu9Dxgc9vk6Tt9ieiW0eNNlnkNJ6JbcxAl3
