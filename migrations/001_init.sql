-- Run once as the migration owner on a dedicated PostgreSQL 15+ database.
-- Create a separate LOGIN role and grant it membership in risk_lab_app outside this script.
BEGIN;
CREATE ROLE risk_lab_app NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE SCHEMA lab;
REVOKE ALL ON SCHEMA lab FROM PUBLIC;
GRANT USAGE ON SCHEMA lab TO risk_lab_app;
CREATE TABLE lab.users (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  issuer varchar(500) NOT NULL, subject varchar(255) NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(), last_seen_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE(issuer,subject)
);
CREATE TABLE lab.positions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id uuid NOT NULL REFERENCES lab.users ON DELETE CASCADE,
  exchange text NOT NULL DEFAULT 'Bybit' CHECK(exchange='Bybit'),
  symbol varchar(40) NOT NULL CHECK(symbol ~ '^[A-Z0-9_]+USDT$'),
  side text NOT NULL CHECK(side IN ('Long','Short')),
  margin_mode text NOT NULL DEFAULT 'ISOLATED' CHECK(margin_mode='ISOLATED'),
  entry_price numeric(38,18) NOT NULL CHECK(entry_price>0),
  quantity numeric(38,18) NOT NULL CHECK(quantity>0),
  leverage numeric(38,18) NOT NULL CHECK(leverage>0),
  extra_margin numeric(38,18) NOT NULL CHECK(extra_margin>=0),
  fee_rate numeric(20,18) NOT NULL CHECK(fee_rate>=0 AND fee_rate<1),
  fee_source varchar(40) NOT NULL, fee_observed_at timestamptz NOT NULL,
  tier_hint integer CHECK(tier_hint>0),
  exchange_lp numeric(38,18) CHECK(exchange_lp>0), exchange_lp_observed_at timestamptz,
  CHECK((exchange_lp IS NULL)=(exchange_lp_observed_at IS NULL)),
  target_lp numeric(38,18) CHECK(target_lp>0),
  opened_at timestamptz NOT NULL, notes varchar(500) NOT NULL DEFAULT '',
  state text NOT NULL DEFAULT 'OPEN' CHECK(state IN ('OPEN','CLOSED')), closed_at timestamptz,
  CHECK((state='CLOSED')=(closed_at IS NOT NULL)),
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  version integer NOT NULL DEFAULT 1 CHECK(version>=1),
  UNIQUE(owner_id,id)
);
CREATE UNIQUE INDEX one_open ON lab.positions(owner_id,symbol) WHERE state='OPEN';
CREATE INDEX tracked ON lab.positions(owner_id,state,updated_at DESC);
CREATE TABLE lab.position_events (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id uuid NOT NULL, position_id uuid NOT NULL,
  event_type text NOT NULL CHECK(event_type IN ('CREATE','EDIT','CLOSE','ADD_MARGIN','SET_TARGET','PLAN')),
  recorded_at timestamptz NOT NULL DEFAULT now(), necessary_snapshot jsonb NOT NULL,
  FOREIGN KEY(owner_id,position_id) REFERENCES lab.positions(owner_id,id) ON DELETE CASCADE
);
CREATE INDEX history ON lab.position_events(owner_id,position_id,recorded_at);
CREATE TABLE lab.margin_plans (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id uuid NOT NULL, position_id uuid NOT NULL, position_version integer NOT NULL,
  mode text NOT NULL CHECK(mode IN ('target','stress')), target_price numeric(38,18) NOT NULL CHECK(target_price>0),
  added_margin numeric(38,18) NOT NULL CHECK(added_margin>=0),
  total_extra_margin numeric(38,18) NOT NULL CHECK(total_extra_margin>=0),
  resultant_lp numeric NOT NULL CHECK(resultant_lp>0), step numeric(38,18) NOT NULL CHECK(step>0),
  rule_snapshot_hash varchar(64) NOT NULL, market_snapshot_at timestamptz NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY(owner_id,position_id) REFERENCES lab.positions(owner_id,id) ON DELETE CASCADE
);
CREATE INDEX planned ON lab.margin_plans(owner_id,position_id,created_at);
CREATE TABLE lab.watchlists (
  owner_id uuid NOT NULL REFERENCES lab.users ON DELETE CASCADE,
  symbol varchar(40) NOT NULL CHECK(symbol ~ '^[A-Z0-9_]+USDT$'),
  created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(owner_id,symbol)
);
ALTER TABLE lab.users ENABLE ROW LEVEL SECURITY;
ALTER TABLE lab.users FORCE ROW LEVEL SECURITY;
CREATE POLICY own_identity ON lab.users FOR ALL TO risk_lab_app
  USING (issuer=current_setting('lab.issuer',true) AND subject=current_setting('lab.subject',true))
  WITH CHECK (issuer=current_setting('lab.issuer',true) AND subject=current_setting('lab.subject',true));
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['positions','position_events','margin_plans','watchlists'] LOOP
    EXECUTE format('ALTER TABLE lab.%I ENABLE ROW LEVEL SECURITY',t);
    EXECUTE format('ALTER TABLE lab.%I FORCE ROW LEVEL SECURITY',t);
    EXECUTE format('CREATE POLICY own_rows ON lab.%I FOR ALL TO risk_lab_app
      USING (owner_id IN (SELECT id FROM lab.users))
      WITH CHECK (owner_id IN (SELECT id FROM lab.users))',t);
  END LOOP;
END $$;
GRANT SELECT,DELETE ON lab.users TO risk_lab_app;
GRANT INSERT(issuer,subject),UPDATE(last_seen_at) ON lab.users TO risk_lab_app;
GRANT SELECT,INSERT,UPDATE,DELETE ON lab.positions TO risk_lab_app;
GRANT SELECT,INSERT ON lab.position_events,lab.margin_plans TO risk_lab_app;
GRANT SELECT,INSERT,DELETE ON lab.watchlists TO risk_lab_app;
COMMIT;
