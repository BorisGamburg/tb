--
-- PostgreSQL database dump
--


-- Dumped from database version 16.16 (Ubuntu 16.16-0ubuntu0.24.04.1)
-- Dumped by pg_dump version 16.16 (Ubuntu 16.16-0ubuntu0.24.04.1)

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: bot_closed_lots; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.bot_closed_lots (
    id bigint NOT NULL,
    symbol text NOT NULL,
    direction text NOT NULL,
    open_bot text NOT NULL,
    close_bot text NOT NULL,
    open_exec_id text NOT NULL,
    close_exec_id text NOT NULL,
    open_time timestamp with time zone NOT NULL,
    close_time timestamp with time zone NOT NULL,
    open_price numeric NOT NULL,
    close_price numeric NOT NULL,
    qty numeric NOT NULL,
    gross_pnl numeric NOT NULL,
    fees numeric NOT NULL,
    net_pnl numeric NOT NULL,
    calculated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: bot_closed_lots_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.bot_closed_lots_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: bot_closed_lots_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.bot_closed_lots_id_seq OWNED BY public.bot_closed_lots.id;


--
-- Name: bot_orders; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.bot_orders (
    order_id text NOT NULL,
    bot text NOT NULL,
    symbol text NOT NULL,
    side text NOT NULL,
    status text NOT NULL,
    filled_qty numeric NOT NULL,
    avg_price numeric NOT NULL,
    fee numeric NOT NULL,
    saved_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: bybit_executions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.bybit_executions (
    exec_id text NOT NULL,
    symbol text NOT NULL,
    exec_time timestamp with time zone NOT NULL,
    exec_type text NOT NULL,
    side text,
    exec_price numeric,
    exec_qty numeric,
    exec_value numeric,
    exec_fee numeric,
    fee_rate numeric,
    fee_currency text,
    is_maker boolean,
    order_id text,
    order_link_id text,
    order_type text,
    closed_size numeric,
    raw jsonb NOT NULL
);


--
-- Name: bybit_executions_sync; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.bybit_executions_sync (
    symbol text NOT NULL,
    verified_from timestamp with time zone NOT NULL,
    verified_until timestamp with time zone NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: bybit_executions_test; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.bybit_executions_test (
    exec_id text NOT NULL,
    symbol text NOT NULL,
    exec_time timestamp with time zone NOT NULL,
    exec_type text NOT NULL,
    side text,
    exec_price numeric,
    exec_qty numeric,
    exec_value numeric,
    exec_fee numeric,
    fee_rate numeric,
    fee_currency text,
    is_maker boolean,
    order_id text,
    order_link_id text,
    order_type text,
    closed_size numeric,
    raw jsonb NOT NULL
);


--
-- Name: closed_lots; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.closed_lots (
    symbol text NOT NULL,
    direction text NOT NULL,
    open_exec_id text NOT NULL,
    close_exec_id text NOT NULL,
    open_time timestamp with time zone NOT NULL,
    close_time timestamp with time zone NOT NULL,
    open_price numeric NOT NULL,
    close_price numeric NOT NULL,
    qty numeric NOT NULL,
    gross_pnl numeric NOT NULL,
    fees numeric NOT NULL,
    net_pnl numeric NOT NULL
);


--
-- Name: open_lots; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.open_lots (
    symbol text NOT NULL,
    side text NOT NULL,
    open_exec_id text NOT NULL,
    open_time timestamp with time zone NOT NULL,
    open_price numeric NOT NULL,
    open_qty numeric NOT NULL,
    remaining_qty numeric NOT NULL,
    remaining_fee numeric NOT NULL
);


--
-- Name: bot_closed_lots id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bot_closed_lots ALTER COLUMN id SET DEFAULT nextval('public.bot_closed_lots_id_seq'::regclass);


--
-- Name: bot_closed_lots bot_closed_lots_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bot_closed_lots
    ADD CONSTRAINT bot_closed_lots_pkey PRIMARY KEY (id);


--
-- Name: bot_orders bot_orders_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bot_orders
    ADD CONSTRAINT bot_orders_pkey PRIMARY KEY (order_id);


--
-- Name: bybit_executions_sync bybit_executions_sync_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bybit_executions_sync
    ADD CONSTRAINT bybit_executions_sync_pkey PRIMARY KEY (symbol);


--
-- Name: closed_lots closed_lots_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.closed_lots
    ADD CONSTRAINT closed_lots_pkey PRIMARY KEY (open_exec_id, close_exec_id);


--
-- Name: open_lots open_lots_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.open_lots
    ADD CONSTRAINT open_lots_pkey PRIMARY KEY (open_exec_id);


--
-- Name: bot_closed_lots_close_bot_symbol_close_time_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX bot_closed_lots_close_bot_symbol_close_time_idx ON public.bot_closed_lots USING btree (close_bot, symbol, close_time);


--
-- Name: bybit_executions_exec_side_uidx; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX bybit_executions_exec_side_uidx ON public.bybit_executions USING btree (exec_id, COALESCE(side, ''::text));


--
-- Name: bybit_executions_symbol_time_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX bybit_executions_symbol_time_idx ON public.bybit_executions USING btree (symbol, exec_time);


--
-- Name: closed_lots_symbol_close_time_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX closed_lots_symbol_close_time_idx ON public.closed_lots USING btree (symbol, close_time);


--
-- Name: open_lots_symbol_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX open_lots_symbol_idx ON public.open_lots USING btree (symbol);


--
-- PostgreSQL database dump complete
--


