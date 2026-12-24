-- ============================================================================
--  Model Information Board — schema
--
--  contract/ IS SHARED. Changes go through a PR so the other engineer sees them.
--
--  The lane boundary runs between `thread_context` and `claim`:
--      collect/  fills  document, thread_context, author, model_version, model_alias
--      judge/    fills  claim, claim_weight, cell, label
--  Nothing flows back.
-- ============================================================================


-- ============================================================================
--  REGISTRY — ground truth. Seeded now (10 models), polled from week 5.
--  A social post can TRIGGER a re-check here. It can never WRITE here.
-- ============================================================================

CREATE TABLE model_version (
  id                          text PRIMARY KEY,
  canonical_id                text NOT NULL UNIQUE,   -- e.g. google/gemini-2.5-flash
  provider                    text NOT NULL,
  family                      text,                   -- for same-family disambiguation
  display_name                text,

  release_date                date,
  deprecation_date            date,
  retirement_date             date,
  lifecycle                   text,                   -- preview | ga | deprecated | retired

  advertised_context          int,
  max_output_tokens           int,

  -- The RELIABLE knowledge cutoff, not the training-data cutoff, where a
  -- provider publishes both. They differ: Claude Haiku 4.5 is Feb 2025
  -- reliable and Jul 2025 training. The answer path uses this to reason about
  -- what a model knows, and overstating that costs a wrong recommendation.
  knowledge_cutoff            date,

  -- USD per 1M tokens. NULL when a `price_tier` row exists for this model:
  -- see the warning above that table. These are NOT the lowest tier.
  price_in                    numeric(12,6),
  price_out                   numeric(12,6),
  price_cached_read           numeric(12,6),
  batch_discount              numeric(4,3),

  supports_tools              boolean DEFAULT false,
  supports_structured_output  boolean DEFAULT false,
  supports_vision             boolean DEFAULT false,
  supports_caching            boolean DEFAULT false,
  supports_batch              boolean DEFAULT false,
  regions                     text[],

  -- FR-2: every field traceable to where it came from and when
  sources                     jsonb NOT NULL,         -- {field: {url, retrieved_at}}

  possibly_changed            boolean NOT NULL DEFAULT false,
  -- seed | polled | unpolled. THREE STATES, AND ONLY ONE IS A FIXTURE.
  --   polled    OpenRouter carries it.
  --   seed      a BUILD FIXTURE polling replaces. `assert_no_fixtures`
  --             refuses these outside development, and means only these.
  --   unpolled  a real model hand-entered because no poll carries it - either
  --             never will (Recraft, ElevenLabs, Qwen Omni: OpenRouter lists
  --             no standalone image or speech vendor) or has not yet (Gemini
  --             3.8 Flash). Nothing about it is a fixture and it carries real
  --             evidence: 65 claims and 11 cells on 2026-09-23.
  -- Added by 20260923T0500_model_version_unpolled_provenance.sql, #382. Before
  -- it, the third state was labelled with the word that means fixture.
  provenance                  text NOT NULL,
  in_window                   boolean NOT NULL DEFAULT true,

  first_seen_at               timestamptz NOT NULL DEFAULT now(),
  updated_at                  timestamptz NOT NULL DEFAULT now(),

  -- WHEN THIS MODEL WAS LAST SWEPT FOR EVIDENCE. Not when the row was written.
  --
  -- `updated_at` says when the FACTS changed; this says when we last went
  -- looking for what engineers said. They come apart the moment a rotation
  -- exists, and a rotation is forced: 900 daily requests / 81.45 per model is
  -- 11 models a night against a feed carrying 340.
  --
  -- NULLABLE, AND NULL MEANS NEVER SWEPT. Not "swept long ago" and not
  -- "swept now" — a model polled into the registry has had its facts read and
  -- its evidence not looked for, and those are different states (rule 6).
  --
  -- IT EXISTS BEFORE THE ROTATION DOES, ON PURPOSE. A rotation without it is
  -- rule 4 with a date on it: a model whose evidence is five days old renders
  -- identically to one swept last night, and the gate reads both as current.
  -- Nothing records the difference unless this column does.
  --
  -- It does not make every rotation safe. At 340 models a full pass takes 31
  -- days against a 30-day half-life on ops.latency_ttft, so the sweep would
  -- lose to the decay curve and a timestamp only lets you SEE that. Which
  -- models to track is a scoping decision — issue #33.
  last_swept_at               timestamptz,

  -- `catalogued` (#616, 2026-11-10): a row seated from OpenRouter's CATALOGUE for a
  -- model the poll never brings, so its evidence can be filed. Written only by
  -- collect/ops/catalogue_seat.py, which never touches an existing row; the poll
  -- upgrades it to `polled` if it later brings the model. Never tracked: `auto_track`
  -- requires `polled`. Order: polled > seed / unpolled > catalogued.
  CONSTRAINT model_version_provenance_ck
    CHECK (provenance IN ('seed', 'polled', 'unpolled', 'catalogued'))
);

-- ============================================================================
--  THE MIGRATION LEDGER — collect/migrate.py
--
--  Which forward-only migrations have been applied to THIS database, and the
--  content hash each was applied at. Here rather than created only on demand,
--  because a freshly-applied schema and a migrated one must be identical - and
--  `tests/test_migrations.py` compares them object by object, so a table
--  present in one and not the other is the first thing it catches.
--
--  `content_hash` is what makes an edited migration detectable. An edit after
--  application means two databases already disagree, and `migrate()` refuses
--  the whole run rather than compounding it.
--
--  Not a schema table. A ledger of what happened to the schema.
-- ============================================================================

CREATE TABLE schema_migration (
  filename     text PRIMARY KEY,
  content_hash text NOT NULL,
  applied_at   timestamptz NOT NULL DEFAULT now()
);


-- FR-4: APPEND ONLY. Never DELETE, never UPDATE. Old aliases must keep
-- resolving old quotes, and `latest` in March is not `latest` in June.
CREATE TABLE model_alias (
  id                text PRIMARY KEY,
  surface           text NOT NULL,        -- as written by a human
  normalized        text NOT NULL,        -- lowercased, punctuation stripped
  variants          text[] NOT NULL,      -- search expansions; no fuzzy operator
                                          -- exists in the GitHub or Reddit APIs
  provider_hint     text,
  model_version_id  text REFERENCES model_version(id),
  family            text,
  specificity       text NOT NULL,        -- snapshot | version | family
  valid_from        date,
  valid_until       date,                 -- NULL = still current
  confidence        real NOT NULL DEFAULT 1.0,
  created_at        timestamptz NOT NULL DEFAULT now(),

  CONSTRAINT model_alias_specificity_ck
    CHECK (specificity IN ('snapshot', 'version', 'family'))
);
CREATE INDEX model_alias_normalized_idx ON model_alias (normalized);

CREATE TABLE model_event (
  id                text PRIMARY KEY,
  model_version_id  text NOT NULL REFERENCES model_version(id),
  type              text NOT NULL,   -- new-model | new-snapshot | alias-moved
                                     -- price-change | deprecation-announced
  occurred_at       timestamptz,
  detected_at       timestamptz NOT NULL DEFAULT now(),
  payload           jsonb,
  source_url        text
);

-- ============================================================================
--  TIERED PRICING (item 18). Some providers charge by input length: Gemini
--  2.5 Pro is $1.25/$10.00 at or below 200k input tokens and $2.50/$15.00
--  above it. A single numeric cannot hold that.
--
--  model_version.price_in / price_out are NULL when a row exists here. They are
--  NOT the lowest tier. A lowest-tier fallback would let any caller that forgets
--  to read this table price a model at half its real rate on long-context work,
--  which is a false qualification and reads as plausible on the page.
--
--  With NULL, forgetting fails loudly: a candidate with no cost renders as
--  unpriced rather than as cheap. An unpriced frontier model is a visible gap
--  somebody fixes; a frontier model at half its real price is a wrong
--  recommendation nobody catches.
-- ============================================================================

CREATE TABLE price_tier (
  model_version_id  text NOT NULL REFERENCES model_version(id),
  dimension         text NOT NULL,   -- input_tokens | output_tokens
  min_tokens        int NOT NULL DEFAULT 0,
  max_tokens        int,             -- NULL = no upper bound
  price             numeric(12,6) NOT NULL,
  price_cached_read numeric(12,6),

  -- FR-2 applies here as much as to model_version. Note that FR-2's wording
  -- says "every populated field on any `model_version` row", so a tier row is
  -- outside the requirement as written. `check_source_coverage` walks these
  -- rows anyway: the alternative is provenance with a second place to hide.
  sources           jsonb NOT NULL,

  PRIMARY KEY (model_version_id, dimension, min_tokens),
  CONSTRAINT price_tier_dimension_ck CHECK (dimension IN ('input_tokens','output_tokens'))
);

CREATE TABLE pricing_history (
  model_version_id  text NOT NULL REFERENCES model_version(id),
  price_in          numeric(12,6),
  price_out         numeric(12,6),
  price_cached_read numeric(12,6),
  observed_at       timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (model_version_id, observed_at)
);

-- ── model_catalog - OpenRouter's whole list, every output type (2026-10-14) ──
-- For the Models pages ONLY; nothing in the evidence pipeline reads it, so a
-- voice or video model listed here never becomes a search target. Writer:
-- collect/registry/catalog.py. Reader: judge/catalog.py. Column meanings in
-- migrations/20261014T1300_model_catalog.sql.
CREATE TABLE model_catalog (
  canonical_id       text PRIMARY KEY,   -- OpenRouter's id as listed
  provider           text NOT NULL,      -- vendor segment, '~' stripped
  name               text NOT NULL,
  description        text,
  listed_at          timestamptz,        -- when OPENROUTER listed it, not a release date
  input_modalities   text[] NOT NULL,
  output_modalities  text[] NOT NULL,    -- OpenRouter's types, as published
  context_length     int,
  price_in           numeric(12,6),      -- USD per 1M tokens; NULL = not priced per token
  price_out          numeric(12,6),
  price_cached_read  numeric(12,6),      -- USD per 1M cached input tokens; NULL = none published
  pricing            jsonb NOT NULL,     -- as published (per image, per second ...)
  max_output_tokens  int,
  supported_parameters text[] NOT NULL DEFAULT '{}',  -- empty = none listed, not "none supported"
  expiration_date    date,                -- OpenRouter stops serving it; NULL = none announced
  knowledge_cutoff   date,                -- as the feed states it; NULL = not stated
  first_seen_at      timestamptz NOT NULL DEFAULT now(),
  last_seen_at       timestamptz NOT NULL
);

CREATE INDEX model_catalog_seen_idx ON model_catalog (last_seen_at);

-- ── unit_price - a price in its own unit, for models not priced per token ──
-- (2026-11-05, #602). NEVER compared with price_in / price_out, which are USD
-- per 1M tokens: nothing that ranks or sorts token prices reads this table.
-- Append-only snapshots; the reader takes the newest per model and source.
-- Writer: scripts/load_litellm_prices.py. Reader: judge/catalog.py. Column
-- meanings in migrations/20261105T1200_unit_price.sql.
CREATE TABLE unit_price (
  canonical_id  text NOT NULL,                    -- as model_catalog lists it
  unit          text NOT NULL,                    -- second_of_video | image
  direction     text NOT NULL,                    -- input | output
  variant       text NOT NULL DEFAULT 'default',  -- the source's tier (720p, 4k ...) or default
  usd           numeric(14,8) NOT NULL,           -- US dollars per one unit
  source        text NOT NULL,                    -- litellm
  source_key    text NOT NULL,                    -- the source's id, host-prefixed
  source_url    text NOT NULL,
  retrieved_at  timestamptz NOT NULL,
  PRIMARY KEY (canonical_id, unit, direction, variant, source, retrieved_at),
  CONSTRAINT unit_price_unit_ck CHECK (unit IN ('second_of_video', 'image')),
  CONSTRAINT unit_price_direction_ck CHECK (direction IN ('input', 'output')),
  CONSTRAINT unit_price_source_ck CHECK (source IN ('litellm')),
  CONSTRAINT unit_price_usd_ck CHECK (usd >= 0)
);

CREATE INDEX unit_price_latest_idx ON unit_price (canonical_id, source, retrieved_at DESC);


-- The measured GGUF files behind the local VRAM tool (2026-10-23,
-- migrations/20261023T1000_local_model_file.sql says what each column means).
-- WHO WRITES: collect/local_models/poll.py. WHO READS: judge/local_models.py.
CREATE TABLE local_model_file (
  model_id          text NOT NULL,
  quant             text NOT NULL,
  gguf_repo         text NOT NULL,
  files             text[] NOT NULL,
  bytes             bigint,
  missing_files     text[] NOT NULL DEFAULT '{}',
  header            jsonb,
  header_note       text,
  repo_sha          text,
  raw_ref           text,
  measured_at       timestamptz NOT NULL,
  pipeline_version  text NOT NULL,
  PRIMARY KEY (model_id, quant),
  CONSTRAINT local_model_file_bytes_ck CHECK (bytes IS NULL OR bytes > 0),
  CONSTRAINT local_model_file_size_or_missing_ck
    CHECK ((bytes IS NULL) = (cardinality(missing_files) > 0)),
  CONSTRAINT local_model_file_header_or_note_ck CHECK ((header IS NULL) = (header_note IS NOT NULL))
);


-- ============================================================================
--  THE INTERFACE — collect/ fills these, judge/ reads them.
--  Agree any change to these two tables together, in a PR.
-- ============================================================================

CREATE TABLE author (
  id                   text PRIMARY KEY,
  source               text NOT NULL,          -- github | blog | reddit
  external_id          text NOT NULL,
  handle_hash          text,                   -- hashed: we don't need the handle
  account_created_at   timestamptz,
  karma                int,
  technical_history_score real,

  -- FR-17: one engineer on two platforms is ONE voice, not two.
  -- Unresolved stays separate, so counts are an upper bound.
  identity_cluster_id  text,

  first_seen_at        timestamptz NOT NULL DEFAULT now(),
  UNIQUE (source, external_id)
);

CREATE TABLE author_identity_cluster (
  id                 text PRIMARY KEY,
  member_author_ids  text[] NOT NULL,
  evidence           text NOT NULL,   -- matching-handle | linked-profile | shared-repo-link
  merged_at          timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE document (
  id                      text PRIMARY KEY,
  source                  text NOT NULL,          -- github | blog | reddit
  external_id             text NOT NULL,
  url                     text NOT NULL,
  author_id               text REFERENCES author(id),

  thread_root_id          text,                   -- self for a root post
  parent_id               text,

  created_at              timestamptz,            -- when the human posted it
  fetched_at              timestamptz NOT NULL DEFAULT now(),
  lang                    text,

  -- THE PLATFORM'S OWN LINK-POST FLAG. Added 2026-09-08 so
  -- `triage.gates.pure_link_post` has an input: it read `Document.is_self_post`
  -- from the day it was written and no column carried it, so the gate reported
  -- NOT_APPLICABLE on all 5,010 triaged documents in the first real run.
  --
  -- THREE STATES AND ALL THREE ARE MEANINGFUL (rule 6):
  --   true    a self/text post. The poster wrote the body.
  --   false   a LINK submission. Dropped only if it also carries no commentary.
  --   NULL    the platform has no such notion for this record, and never will.
  --           A blog article, a GitHub issue, and A COMMENT ON ANY PLATFORM -
  --           the self/link distinction is about how a SUBMISSION carries its
  --           content, so a comment's NULL is the honest answer rather than a
  --           gap somebody should fill.
  --
  -- NOT DERIVED BY US, AND THAT IS WHY IT IS A GATE INPUT RATHER THAN A WEIGHT.
  -- reddit sends `is_self`; Hacker News is a story with `text` (true) or with a
  -- `url` and no `text` (false). Both are the platform's own declaration, so
  -- rule 8's error-rate question is answered by the platform and not by a
  -- population we chose.
  --
  -- THE POSTER'S COMMENTARY IS DELIBERATELY NOT A COLUMN. `pure_link_post`
  -- needs it too, and it is `selftext` / `text` - the payload's own body, which
  -- `text_ref` already addresses. Storing it here would duplicate the payload
  -- and put derived bytes beside a hash that identifies the original, which is
  -- the ruling `collect/assemble/prose.py` exists to enforce. Triage reads it
  -- from the payload it is already parsing.
  is_self_post            boolean,

  -- `text_ref` LOCATES the payload; `content_hash` IDENTIFIES it. They are
  -- separate columns because NFR-6 requires the hash to outlive the bytes:
  -- "tombstone a document; its quotes vanish next run, only the content hash
  -- remains" only parses if the two are separable. Storage can therefore move
  -- (filesystem now, an object store later) without rewriting identity.
  --
  --   text_ref      "raw/sha256/ab/cd/abcd...ef"   see collect/rawstore.py
  --   content_hash  "abcd...ef"
  --
  -- Full text is retained privately for verification and reprocessing. It is
  -- never republished: published content is quote + attribution + link.
  text_ref                text NOT NULL,
  content_hash            text NOT NULL,

  -- length-aware near-duplicate detection: simhash is unstable below ~200 tokens
  minhash                 bytea,                  -- short documents
  simhash                 bigint,                 -- long-form

  engagement              jsonb,                  -- {score, comments, upvote_ratio}

  -- SPECIFICITY. Five counted components and the composite they combine into.
  -- Written per document at ingest by collect/triage/specificity.py, BEFORE E3
  -- ranks — child selection happens inside E3, so a score computed in E4 would
  -- arrive a stage too late. E4's floor is the second reader, not the producer.
  --
  -- The COMPONENTS are stored, not just the composite, because the floor is a
  -- five-way OR over them: from the composite alone a row cannot say why it was
  -- kept or dropped, and the evidence drill-down has nothing countable to show.
  --
  -- NULL MEANS NOT SCORED, AND IS NOT false. Every row written before this
  -- existed carries NULL in all six. The floor returns UNKNOWN for those rather
  -- than DROPPED, and E3 must not coalesce the composite to 0 — that would sort
  -- unscored documents last while making them look scored (rule 6).
  --
  -- NOT judge/vet/weight.py's f_specificity: that is per CLAIM, over four
  -- booleans of which two the extractor emits, on a 0.3-1.0 range. These must
  -- never be merged and never compared.
  --
  -- document.has_numbers is readable from judge/ as a FALSIFIER for the
  -- extractor's self-reported claim.has_numbers. It falsifies and cannot
  -- confirm: false here makes a claim asserting true a fabrication; true here
  -- says nothing about whether the quote contains a number.
  -- THE FIVE COMPONENTS. Computed per document at ingest by
  -- collect/triage/specificity.py, from the text alone. No model participates.
  --
  -- ⚠ judge/: `names_version` AND `has_conditions` ARE THE SOURCE FOR
  --   `weight.compute()`'s `version_named=` and `has_conditions=` ARGUMENTS.
  --
  --   Those two are required parameters of `judge/vet/weight.py:compute` and
  --   `ExtractedClaim` carries neither — it has `has_repro_steps` and
  --   `has_numbers` only. So whoever calls `compute()` first has to supply them
  --   from somewhere, and these columns are that somewhere: derived by code
  --   from the same text, which is what "derive them rather than add extractor
  --   fields" meant. judge/ reads `document`; nothing needs to change in the
  --   extractor schema, and nothing needs to change here.
  --
  --   `has_numbers` is the pair that already exists on both sides, and
  --   collect/triage/specificity.py records what that is good for: a document
  --   whose `has_numbers` is False FALSIFIES a claim asserting `has_numbers:
  --   true`, because there are no numbers for the quote to contain. It cannot
  --   confirm — True says nothing about whether THAT quote carried one.
  has_numbers             boolean,
  has_error_strings       boolean,
  has_code                boolean,
  has_conditions          boolean,
  names_version           boolean,
  -- ⚠ COMPARABLE WITHIN A SOURCE, NEVER ACROSS SOURCES.
  --
  -- The weighted composite. Weights live in contract/harvest.yaml and are
  -- PROVISIONAL — nothing has calibrated them. E3 ranks on
  -- specificity_score x log(1 + engagement), which is intra-thread and
  -- therefore intra-source, which is the only comparison this column supports.
  --
  -- #24 closed on the reason: has_error_strings and names_version are 0.45 of
  -- the weight and on the measured corpus both are largely a proxy for MEDIUM
  -- (42.0%/3.6% and 48.3%/6.3%, github/blogs). Sorting two sources by this
  -- column sorts by which source they came from, wearing the clothes of
  -- sorting by evidence quality. Measured means: github 0.527, blogs 0.286.
  --
  -- The five component columns above carry no such restriction: the floor is a
  -- five-way OR over them and never reads the weights, so component-level
  -- comparisons and every gate built on them hold across sources and under any
  -- weighting. If you need to compare documents from different platforms, use
  -- the components, not this.
  specificity_score       real,

  dedup_cluster_id        text,
  is_canonical_in_cluster boolean,

  triage_verdict          text,                   -- kept | dropped
  filter_reasons          text[],
  status                  text NOT NULL DEFAULT 'kept',

  -- ── RETRIEVAL PROVENANCE ──────────────────────────────────────────────
  --
  -- ⚠ ADDED BY E1 2026-08-24 AND NEEDS E2's SIGN-OFF, per the lane rule on
  --   contract/. Two columns, and the second is the reason the first is worth
  --   having.
  --
  -- WHAT WAS ASKED. `harvest_run_id` names the query that retrieved this
  -- document — which alias, which capability entry, which page. It is the join
  -- that separates "this page is empty because we never asked" from "we asked
  -- and got nothing", and without it neither is answerable: 343 documents are
  -- stored and not one of them can name what retrieved it.
  --
  -- FK ADDED BY ALTER BELOW, not inline, because `harvest_run` is created after
  -- `document` in this file.
  harvest_run_id          text,
  --
  -- WHY A SECOND COLUMN, AND IT IS NOT BOOKKEEPING. A nullable FK cannot say
  -- WHY it is null, and the two reasons are opposite findings:
  --
  --   no_run_for_source  THIS RUN issued no per-query run. A blog feed fetch
  --                      renders no query; a reddit SUBREDDIT LISTING renders
  --                      none either. So NULL here is CORRECT and complete —
  --                      there is no run to point at.
  --
  --                      ⚠ IT IS A CLAIM ABOUT THE RUN, NOT ABOUT THE SOURCE,
  --                      and this comment said the second until 2026-08-28.
  --                      "reddit comes from a listing" is not a property of
  --                      reddit: the per-model fetch's reddit arm issues
  --                      MODEL-NAME QUERIES through the same writer, and 853
  --                      rows landed here asserting there had been nothing to
  --                      record. A positive claim that nothing is missing, on
  --                      rows where something was — worse than the absent value
  --                      it was chosen over. `reddit_write.py` now requires the
  --                      caller to type it and refuses to guess.
  --   not_recorded       a run existed, or might have, and nobody wrote it
  --                      down. Every row predating these columns is this.
  --   run_recorded       `harvest_run_id` is set.
  --
  -- Collapsing those into one NULL is rule 6 exactly, and it is the mistake
  -- this project has now made four times — an absent value read as a definite
  -- one. A coverage page that cannot tell them apart reports "no provenance"
  -- for a blog document whose provenance is complete, and "provenance absent"
  -- for a github document nobody instrumented, which have opposite repairs.
  --
  -- DEFAULT IS THE HONEST STATE FOR AN UNINSTRUMENTED WRITER. A new writer
  -- that forgets to set this gets `not_recorded` rather than a claim, so the
  -- failure mode is under-claiming. Blog and reddit writers set
  -- `no_run_for_source` explicitly; that is a statement about the source, and
  -- it should require somebody to type it.
  --
  -- NOT PERMANENT FOR BLOGS. `collect/adapters/blog/validators.py` already
  -- names `feed_url` as the natural `watermark.query_key`, so a blog feed fetch
  -- could become a `harvest_run` row and move those documents to
  -- `run_recorded`. This column is what makes that migration visible instead of
  -- silently reinterpreting existing NULLs.
  retrieval_provenance    text NOT NULL DEFAULT 'not_recorded',

  CONSTRAINT document_status_ck
    CHECK (status IN ('kept', 'filtered', 'rejected', 'tombstoned')),
  -- A FOURTH VALUE (`unreviewed_writer`) WAS ADDED HERE ON 2026-08-28 AND
  -- WITHDRAWN THE SAME DAY. Recorded because the reasoning is the useful part.
  --
  -- It was meant for a document written by code not on `main`, by a run that
  -- opened no `harvest_run`. It was wrong for two reasons, and only the second
  -- was obvious in advance:
  --
  --   WRONG AXIS. This column answers ONE question - what do we know about what
  --   retrieved this row - and "the writer is not on main" is a fact about CODE.
  --   Two rows could both carry it with one having rendered a query and one not,
  --   at which point the column stops answering its own question.
  --
  --   IT BREAKS A READER. judge/pages/pipeline_status.py counts exactly these
  --   three values as three `count(*) FILTER` buckets against `count(*)` as the
  --   total. A fourth makes them stop summing: rows in the total and in no
  --   bucket, in the one page built to honour rules 4, 6 and 7. It shipped
  --   because nobody checked for a reader, on the same day an audit of readers
  --   was published.
  --
  -- The 853 rows it was for are `not_recorded`, which the vocabulary above
  -- already covers: *"a run existed, OR MIGHT HAVE, and nobody wrote it down."*
  CONSTRAINT document_retrieval_provenance_ck
    CHECK (retrieval_provenance IN ('run_recorded', 'no_run_for_source', 'not_recorded')),
  -- THE TWO COLUMNS CANNOT DISAGREE. `run_recorded` with no id would be a
  -- provenance claim with nothing behind it, and an id under any other state
  -- would be provenance the page refuses to show. Either is worse than both
  -- being absent.
  CONSTRAINT document_retrieval_provenance_agrees_ck
    CHECK ((retrieval_provenance = 'run_recorded') = (harvest_run_id IS NOT NULL)),
  UNIQUE (source, external_id)
);
CREATE INDEX document_minhash_idx     ON document (minhash);
CREATE INDEX document_simhash_idx     ON document (simhash);
CREATE INDEX document_thread_root_idx ON document (thread_root_id);
CREATE INDEX document_status_idx      ON document (status) WHERE status = 'kept';
-- The join `harvest_run_id` exists for: "which documents did this query produce".
-- Present in the migration and MISSED HERE, which `test_the_chain_and_the_file
-- _agree_on_indexes` caught — the second time a migration/DDL divergence has been
-- found by that equivalence rather than by anything behavioural.
CREATE INDEX document_harvest_run_idx ON document (harvest_run_id);

CREATE TABLE dedup_cluster (
  id                    text PRIMARY KEY,
  canonical_document_id text NOT NULL REFERENCES document(id),
  size                  int NOT NULL,
  reach                 int,            -- amplifications contribute to REACH,
                                        -- never to WEIGHT
  first_seen_at         timestamptz NOT NULL DEFAULT now()
);

-- FR-14, FR-15. The single most important table in the interface.
--
-- flattened_text is the exact byte string sent to the extractor.
-- offset_map is how a quote gets back to the comment a human actually wrote.
--
-- THE MAP CANNOT BE RECONSTRUCTED LATER. It is ~10 lines while already walking
-- the thread tree, and impossible afterwards. Anything extracted without it
-- must be re-run.
CREATE TABLE thread_context (
  id                  text PRIMARY KEY,
  thread_root_id      text NOT NULL,
  member_document_ids text[] NOT NULL,   -- root + the 3–5 selected children

  -- Same convention as document.text_ref: a location, not a hash. Uses the
  -- `flattened/` namespace of the same store, which is a regenerable cache —
  -- raw/ is irreplaceable, flattened/ can be dropped and rebuilt.
  flattened_text_ref  text NOT NULL,

  -- SEGMENTS, NOT WHOLE COMMENTS.
  --
  -- [{"flat": [412, 587], "doc": "gh_8842_c3", "raw": [88, 263]}, ...]
  --
  -- Normalisation rewrites text in place: an emoji becomes
  -- `[upside_down_face]`, one character becoming eighteen. So flattened and
  -- raw offsets DRIFT APART inside a single comment, and one offset delta per
  -- comment silently resolves to the wrong text — or past the end of the
  -- document — the moment a quote spans a substitution.
  --
  -- E3 therefore emits:
  --   * one segment per contiguous run where flat and raw are identical
  --     (flat length == raw length; offsets shift linearly)
  --   * one segment per substitution
  --     (flat length != raw length; the span is taken whole, because there
  --      is no meaningful position inside a rewrite)
  --
  -- Consumer: judge/extract/verify.py, step 2. Covered by
  -- tests/test_verify.py::TestDisplay.
  offset_map          jsonb NOT NULL,

  -- ── COVERAGE (#54, ruled 2026-08-18) ──────────────────────────────────
  --
  -- What the selection SAW, so a `thread_context` row cannot claim to
  -- describe a thread it read 4% of. One getPostComments call returned 200 of
  -- 4,833 comments, and Reddit orders SIBLINGS rather than the tree, so the
  -- last-seen score bounds nothing unseen.
  --
  -- ALL FOUR NULLABLE. A row written before coverage existed has not been
  -- measured at 0% — it has not been measured (rule 6).

  -- Comments actually fetched and stored for this thread.
  observed_children        int,

  -- sum(reported counts) + count(unsized markers). What truncation ADMITTED
  -- TO, never the remainder: of 252 `more` markers on the measured thread,
  -- 126 report a hidden count and 126 report none.
  hidden_children_min      int,

  -- Markers reporting no count at all. KEPT SEPARATE, and the argument for it
  -- was inverted during review and the inversion was right: it measured 0 on
  -- fourteen threads and 126 on the fifteenth, which is exactly what makes it
  -- worth recording. A field that is 0 almost always and large occasionally is
  -- how you tell which kind of thread you are holding, and the unexplained
  -- 126/252 split cannot be investigated without it. You cannot investigate
  -- what you do not record.
  hidden_branches_unsized  int,

  -- ⚠ AN UPPER BOUND ON COVERAGE, NEVER A MEASUREMENT OF IT.
  --
  -- `hidden_children_min` is a FLOOR, so the denominator is understated and
  -- this ratio is correspondingly overstated. A thread reading 0.04 was seen
  -- at AT MOST 4%, and the true figure is lower by however much truncation did
  -- not admit to.
  --
  -- That matters to whoever reads this column from a query rather than from
  -- the coverage page, which is why it is here and not only in the page code:
  -- a bound presented as a measurement is rule 7's failure with the unsafe
  -- lean, and this one leans towards flattering our own coverage.
  --
  -- GENERATED, NOT STORED BESIDE ITS INPUTS. The fifth instance of one drift:
  -- a derived value written next to what it derives from means somebody
  -- corrects `hidden_children_min` in a backfill, does not recompute the
  -- ratio, and the row disagrees with itself silently — in the direction that
  -- flatters coverage. The database recomputes it or it does not exist.
  --
  -- The CASE has NO ELSE on purpose: an empty tree yields NULL rather than
  -- 1.0, so 0/0 cannot become full coverage. NULL here is "not measurable",
  -- which is the truth for a thread with nothing observed and nothing hidden.
  coverage_ratio           real GENERATED ALWAYS AS (
                             CASE WHEN COALESCE(observed_children, 0)
                                     + COALESCE(hidden_children_min, 0) > 0
                                  THEN observed_children::real
                                       / (observed_children + hidden_children_min)
                             END
                           ) STORED,

  child_count         int NOT NULL,
  -- children ranked by specificity_score × log(1 + engagement), NOT engagement
  -- alone: the top-voted replies are jokes; the two-line correction that
  -- matters sits at +2
  selection_method    text NOT NULL DEFAULT 'specificity_x_log_engagement',

  assembled_at        timestamptz NOT NULL DEFAULT now(),
  pipeline_version    text NOT NULL
);
CREATE INDEX thread_context_root_idx ON thread_context (thread_root_id);


-- ============================================================================
--  CLAIMS — judge/ fills these.
-- ============================================================================

CREATE TABLE capability (
  key            text PRIMARY KEY,
  failure_mode   text NOT NULL,   -- silent | loud. Drives how much evidence
                                  -- the answer path demands.
  description    text,
  version        text NOT NULL,
  active         boolean NOT NULL DEFAULT true,

  CONSTRAINT capability_failure_mode_ck CHECK (failure_mode IN ('silent', 'loud'))
);

-- A capability key a model PROPOSED and nobody has ruled on. NOT a capability.
--
-- `capability` above holds the twelve keys the contract defines and `claim` FKs
-- to. This table deliberately has NO relationship to either: a proposal a claim
-- could be filed against is a vocabulary decision taken by an INSERT, and the
-- capability list is contract/capabilities.yaml's to change (rule 5). Adoption
-- is a PR against that file, not a flag flipped here.
--
-- THE ABSENCE OF A FOREIGN KEY TO `capability` IS THE DESIGN, NOT AN OMISSION.
-- A proposal exists precisely to name a key the twelve do not have, so a FK
-- constraining proposed_key to existing keys would reject the very rows this
-- table is for. The missing constraint is what forces adoption through
-- capabilities.yaml plus two eyes rather than an INSERT here - it is load-
-- bearing, and someone tidying "unconstrained" columns should read this first.
--
-- The whole point is the COUNT — "how many documents proposed this key" — so:
--   * proposed_key is NOT UNIQUE: the same name from two documents is two pieces
--     of evidence, and collapsing them would lose the count that separates a
--     real capability from one person's phrasing.
--   * one row per (document, key, prompt_label, pipeline_version), and `id` is
--     the content-hash of exactly that tuple, so re-running the classifier is
--     idempotent (ON CONFLICT DO NOTHING) and cannot inflate that count.
--   * the count is a FLOOR: free-text keys fragment one capability across
--     phrasings ('tool_calling.parallel' vs 'parallel_tool_use'), so a GROUP BY
--     on the raw string UNDER-counts. MEASURED: the withheld run produced 552
--     proposals with 528 distinct names, so an exact-string GROUP BY would
--     report 528 candidates where there are really a handful. Clustering
--     near-duplicate keys belongs with the 8★ signal derivation (the same
--     vocabulary problem); until it lands, any figure shown from here reads
--     ">= N", with its population, per rule 7.
CREATE TABLE capability_candidate (
  id                text PRIMARY KEY,   -- content-hash of the natural key below

  proposed_key      text NOT NULL,
  definition        text NOT NULL,

  -- Provenance. A proposal with no document behind it is an opinion.
  document_id       text NOT NULL REFERENCES document(id),

  -- The RAW span (verification step 3), never the flattened form: an admin
  -- rules on what a claim would render.
  quote             text NOT NULL,
  -- Rule 1's shape. A proposal whose quote does not verify is stored `false`,
  -- not discarded — a fabricated span is the most interesting row here.
  quote_verified    boolean NOT NULL,

  -- Which model proposed it, under which prompt: a temporary prompt's output
  -- must not be indistinguishable from the extractor's.
  proposer_model    text NOT NULL,
  prompt_label      text NOT NULL,
  pipeline_version  text NOT NULL,
  created_at        timestamptz NOT NULL DEFAULT now(),

  -- A person's ruling. NULL means nobody has looked — NOT "declined" (rule 6).
  reviewed_at       timestamptz,
  ruling            text,
  -- What an adopted/merged candidate BECAME: the contract key it was adopted as,
  -- or the key/candidate it was merged into. Without it the trail ends on the
  -- adopted row and "which proposals fed capability X" is unanswerable.
  ruling_target     text,

  CONSTRAINT capability_candidate_ruling_ck
    CHECK (ruling IS NULL OR ruling IN ('adopted', 'declined', 'merged')),
  -- A ruling and its date travel together: a ruling with no date is a claim
  -- about a review that may not have happened.
  CONSTRAINT capability_candidate_reviewed_ck
    CHECK ((ruling IS NULL) = (reviewed_at IS NULL)),
  -- A target exists exactly when the candidate became something: adopted/merged
  -- require it; declined and not-yet-ruled must not carry one.
  CONSTRAINT capability_candidate_target_ck CHECK (
    CASE WHEN ruling IN ('adopted', 'merged') THEN ruling_target IS NOT NULL
         ELSE ruling_target IS NULL END
  ),
  -- Idempotency: one row per (document, key, prompt, version). A re-run of the
  -- classifier lands ON CONFLICT DO NOTHING here rather than doubling the count.
  CONSTRAINT capability_candidate_natural_key
    UNIQUE (document_id, proposed_key, prompt_label, pipeline_version)
);
CREATE INDEX capability_candidate_key_idx ON capability_candidate (proposed_key);

CREATE TABLE claim (
  id                    text PRIMARY KEY,
  document_id           text NOT NULL REFERENCES document(id),
  thread_context_id     text NOT NULL REFERENCES thread_context(id),
  source_comment_id     text NOT NULL,   -- WHICH comment inside the flattened text
  author_id             text REFERENCES author(id),

  model_version_id      text NOT NULL REFERENCES model_version(id),
  family                text,
  specificity           text NOT NULL,   -- snapshot | version | family
  resolution_confidence real,

  -- NULLABLE SINCE 2026-09-10, and the nullability is the point. The board's
  -- capability section is DISCOVERED from the evidence and unbounded; this
  -- column is the closed twelve, and it feeds the legacy cell score only. Six
  -- of the eight capability sections on the reference board have no ratified
  -- key, so NOT NULL forced every one of them to name a neighbour - which
  -- manufactures agreement about something nobody said, and gated the open
  -- vocabulary behind the closed one.
  --
  -- NULL means "no ratified key fits", never "no capability": the discovered
  -- section is on `board_entry`, and the unratified key the classifier
  -- proposed is on `capability_candidate` for a person to rule on.
  capability_key        text REFERENCES capability(key),
  taxonomy_version      text NOT NULL,
  condition_bucket      text NOT NULL,   -- e.g. tools:6-15
  conditions            jsonb,
  pain_points           text[],

  polarity              text NOT NULL,   -- positive | negative | neutral
                                         -- neutral = a voice, never a sentiment:
                                         -- counts toward discussion and weight,
                                         -- toward neither positive nor negative.
  severity              text,            -- mild | clear | severe
                                         -- PHRASE SELECTION ONLY. Never averaged.
  comparison_target_id  text,            -- set when the quote compares two models

  -- FR-12. The anti-fabrication guarantee.
  quote                 text NOT NULL,   -- the RAW span, as written, for display
  quote_flat_offset     int4range NOT NULL,  -- into flattened_text  → verified step 1
  quote_raw_offset      int4range NOT NULL,  -- into the source doc  → resolved step 2
  quote_verified        boolean NOT NULL,

  relevance             text NOT NULL,   -- central | passing
  has_repro_steps       boolean,
  has_numbers           boolean,
  is_sarcastic          boolean,         -- true → the claim is DISCARDED and logged

  evidence_tier         text NOT NULL,   -- A B C D E F

  -- WHOSE claim this is, not whether it is true. Supplies `evidence_tier` via
  -- `contract/harvest.yaml:evidence_tier_by_speaking`, and weights only - it is
  -- NOT a storage gate, so a vendor's own words are stored and discounted
  -- rather than refused.
  --
  -- NULLABLE, and that is deliberate: the four rows written before the column
  -- existed have no answer, and back-filling would need the surface population
  -- each was resolved against. A guess there is rule 6 on a provenance field.
  speaking              text,            -- own-experience | vendor-about-own-product
                                         -- | relayed-from-elsewhere
  extractor_model       text NOT NULL,
  extractor_confidence  real,
  pipeline_version      text NOT NULL,
  created_at            timestamptz NOT NULL DEFAULT now(),

  CONSTRAINT claim_polarity_ck  CHECK (polarity IN ('positive', 'negative', 'neutral')),
  CONSTRAINT claim_relevance_ck CHECK (relevance IN ('central', 'passing')),
  CONSTRAINT claim_severity_ck  CHECK (severity IS NULL
                                       OR severity IN ('mild', 'clear', 'severe')),
  -- FR-13: an unverified claim must never exist
  CONSTRAINT claim_verified_ck  CHECK (quote_verified = true),
  -- Added by 20260821T1600_claim_speaking.sql, and this file did not describe it
  -- for two days. The migration ran against staging and was verified THERE, so
  -- every check I made passed and the equivalence test in CI - which compares a
  -- migrated database against this file - was the only thing that could see the
  -- gap. Checking the artifact is not checking the contract.
  -- NO `IS NULL OR`, deliberately, and it is not a semantic choice: a CHECK
  -- fails only on FALSE, so `speaking IN (...)` already admits NULL. The
  -- equivalence test compares `pg_get_constraintdef` TEXTUALLY, so this has to
  -- render identically to what the migration produced or the two disagree about
  -- a constraint that behaves the same.
  CONSTRAINT claim_speaking_check CHECK (speaking IN (
                                    'own-experience',
                                    'vendor-about-own-product',
                                    'relayed-from-elsewhere'))
);

-- the aggregation hot path
CREATE INDEX claim_cell_idx
  ON claim (model_version_id, capability_key, condition_bucket, created_at);

CREATE TABLE claim_weight (
  claim_id         text PRIMARY KEY REFERENCES claim(id) ON DELETE CASCADE,
  w_final          real NOT NULL,

  -- FR-19: itemised, because "why does this page say that?" must be answerable
  -- with a table
  f_evidence       real NOT NULL,   -- tier: A 1.00 · B 0.65 · C 0.35 · D 0.12 · E 0.04 · F 0.02
  f_platform       real NOT NULL,   -- github 0.95 · blog 0.90 · reddit 0.85
  f_specificity    real NOT NULL,   -- version named · numbers · conditions · repro
  f_relevance      real NOT NULL,   -- central 1.0 · passing 0.4
  f_recency        real NOT NULL,   -- exp(-ln2 · age_days / half_life)
  f_launch         real NOT NULL,   -- FR-20: FROZEN at extraction, NEVER recomputed
  f_fuzziness      real NOT NULL,   -- snapshot 1.0 · version 0.6 · family 0.3

  computed_at      timestamptz NOT NULL DEFAULT now(),
  pipeline_version text NOT NULL
);


-- ============================================================================
--  EXTRACTION LEDGER — that a thread was READ, separately from what it said.
--  judge/ fills this. Proposed by E2, ruled 2026-08-18.
-- ============================================================================

-- WHY THIS IS NOT DERIVABLE FROM `claim`.
--
-- A nightly batch must not re-extract a thread it has already read: at
-- $0.00164 a thread, re-paying for the whole corpus every night is 96% of the
-- monthly bill buying rows that already exist, since claim_id hashes the
-- pipeline version and the writes come out identical.
--
-- The obvious skip is "threads that already have claims at this
-- pipeline_version", and it is WRONG in the direction that costs most:
--
--     A THREAD THAT YIELDED ZERO CLAIMS IS NOT AN UNEXTRACTED THREAD.
--
-- It looks unextracted forever and is re-paid for every night — and those are
-- precisely the threads that cost the most and return the least. Rule 6,
-- landing on the single signal the whole saving depends on. `claim` cannot
-- express "read it, found nothing", because that row does not exist.
CREATE TABLE thread_extraction (
  thread_context_id text NOT NULL REFERENCES thread_context(id),

  -- Part of the key, not an attribute. A re-extraction under a changed prompt
  -- is new work on old text and must NOT be skipped — the same reason
  -- claim_id hashes it.
  pipeline_version  text NOT NULL,

  extracted_at      timestamptz NOT NULL DEFAULT now(),

  -- ⚠ NOT NULL, AND 0 IS A RESULT RATHER THAN AN ABSENCE.
  --
  -- This column is the entire point of the table. `0` says "we read this and
  -- there was nothing in it", which is a finding; the ABSENCE OF A ROW says
  -- "nobody has read this", which is a job. Same distinction as
  -- `phrase_present` NULL versus 0, on a table where it decides what gets
  -- billed.
  claims_written    int NOT NULL,

  -- What the call actually reported, NULL where the provider did not say.
  -- Never 0 for "unknown" (rule 6): a completion reporting no usage silently
  -- disables the spend cap, and `judge/extract/budget.py` counts those
  -- separately for exactly that reason. This is also where E1's token
  -- measurement lands without a second mechanism — the estimate in
  -- ESTIMATED_INPUT_TOKENS assumes 4 chars per token and is wrong by whatever
  -- the real tokenizer says.
  input_tokens      int,
  output_tokens     int,

  -- Retries are recorded because they are paid for. A thread that needed two
  -- calls cost twice and looks identical afterwards.
  schema_retries    int NOT NULL DEFAULT 0,

  -- ⚠ WHAT WAS READ, because the id does not say.
  --
  -- `thread_context.id` is stable_id("thread_context", root_id, version) and
  -- IGNORES CONTENT, so a thread re-assembled with different children keeps
  -- the same id. E1 found this: `specificity.py` changed, the scorer picked
  -- different children, and PIPELINE_VERSION did not move.
  --
  -- Without this column the skip is wrong in the expensive direction: the
  -- ledger says "already extracted at this version", the id and version both
  -- match, and the thread we would skip is not the thread we read. Evidence
  -- silently never extracted, which is worse than paying twice.
  --
  -- sha256 of `flattened_text` - the exact bytes the extractor was given.
  content_fingerprint text,

  PRIMARY KEY (thread_context_id, pipeline_version)
);

-- The skip lookup: every thread already read at one pipeline version.
CREATE INDEX thread_extraction_version_idx
  ON thread_extraction (pipeline_version);

-- ============================================================================
--  CELLS — what the board is allowed to say. judge/ fills these.

-- ============================================================================
--  board_entry - WHAT THE CLASSIFIER DISCOVERED, and what the Board renders
-- ============================================================================
--  Ungated on purpose. `cell` publishes a VERDICT and is gated (n_eff >= 3.0,
--  two platforms); the board's three sections are OBSERVATIONS, and gating
--  them behind four agreeing voices would leave every section empty while the
--  evidence sat in the database. What is still enforced: quote_verified is
--  CHECKed true (rule 1 does not bend for a new table), a metric row carries
--  its unit/figure/basis, and `basis` keeps stated and reported apart.
--  `slug` has NO closed vocabulary - the sections are discovered, so the cost
--  is duplicates rather than gaps, and `ruling`/`ruling_target` is how a
--  person merges two names for one section. Rationale in full:
--  contract/migrations/20260908T1700_board_entry.sql
-- ----------------------------------------------------------------------------

CREATE TABLE board_entry (
  id                text PRIMARY KEY,   -- content hash of the natural key below

  -- WHICH OF THE THREE, and they are of equal standing. No section is a
  -- fallback for another, and one quote may produce a row in each.
  section           text NOT NULL,      -- best_for | capability | metric
  slug              text NOT NULL,      -- grouping key, normalised in code
  name              text NOT NULL,      -- the heading the board renders
  definition        text NOT NULL,      -- the test a report has to meet

  -- ── metric-only ──────────────────────────────────────────────────────────
  unit              text,               -- "milliseconds", "USD per 1M tokens"
  value_verbatim    text,               -- THE FIGURE AS WRITTEN. Never computed.
  basis             text,               -- stated | reported

  -- ── provenance: every row traces to one verified quote ───────────────────
  model_version_id  text REFERENCES model_version(id),
  document_id       text NOT NULL REFERENCES document(id),
  claim_id          text REFERENCES claim(id),
  quote             text NOT NULL,
  quote_verified    boolean NOT NULL,
  polarity          text NOT NULL,      -- positive | negative | neutral
  proposer_model    text NOT NULL,      -- which model classified it

  -- searched | mentioned | NULL. WHICH POPULATION THIS ROW CAME FROM: the
  -- model the run was FOR, or a model merely named inside a thread
  -- retrieved for a different one. A run for one model produces claims
  -- about every model its threads compared against - 2 of 40 were about
  -- the searched model on 2026-09-11 - and the comparisons are kept on
  -- purpose. Without this, a section's counts silently mix a model
  -- searched exhaustively with one mentioned once (rule 7).
  --
  -- The distinction used to live in the ID SHAPE by accident (canonical
  -- for searched, internal `mv_` for mentioned) and stopped being visible
  -- when the read path learned to resolve both. NULL is not backfilled:
  -- guessing from the old shape would bake an accident in as a decision.
  model_scope       text,

  -- ── the heading the extractor filed an entry under (2026-10-14) ─────────
  -- One of its section's headings in contract/slug_parents.yaml, or NULL:
  -- written before this column, or the extractor gave no heading or one that
  -- is not real (counted per section in store_entries' outcome as
  -- `unfiled_by_section`). Read by board_sections to place a leaf the
  -- contract has not filed; the contract wins wherever it has an answer.
  parent_proposed   text,

  -- ── was this row's SLUG backed by its own quote? #368 ────────────────────
  -- `axis_verbatim` and `subject_verbatim` are the words COPIED from the
  -- quote, or NULL when the quote named none. They existed on the extraction
  -- schema from #385 and were thrown away at write time: `axis_slug()` used
  -- the axis to set `slug` and discarded it, so a stored row could not be
  -- asked what its slug was derived from (rule 9).
  --
  -- The live case for `subject_verbatim`: three entries attribute a
  -- capability to `google/gemini-2.5-flash` from a Spotify post whose quotes
  -- say only "the worker model". A NULL here beside a non-NULL
  -- `model_version_id` means the attribution was inferred from the document
  -- rather than read from the quote.
  --
  -- ⚠ `axis_quoted` HAS THREE STATES AND NULL IS NOT false.
  --     NULL   no check ran - created_at < 2026-09-21T10:29:16Z, when #385
  --            merged and `axis_slug()` began running. `pipeline_version`
  --            cannot discriminate: it is `e5.4` on both sides.
  --     true   axis_verbatim copied AND found in the quote.
  --     false  checked, slug not backed by the quote - either the quote named
  --            no benchmark, or it named one that is not in it. Both are
  --            `false` because the page's question is the same for both; the
  --            two are counted apart per run as `axis_absent` and
  --            `axis_unsupported` in judge/store/board_entries.py.
  -- No DEFAULT, deliberately: `DEFAULT false` would assert that every
  -- pre-existing row was checked and failed (rule 6). RENDER all three,
  -- never filter on `= true`, or every NULL row vanishes from the page
  -- silently (rule 4).
  axis_verbatim     text,
  subject_verbatim  text,
  axis_quoted       boolean,

  pipeline_version  text NOT NULL,
  created_at        timestamptz NOT NULL DEFAULT now(),

  -- ── consolidation, not publication ───────────────────────────────────────
  -- There is no gate here. A ruling only ever REMOVES or REDIRECTS a row that
  -- should not stand on its own; a row with `ruling IS NULL` is shown.
  ruling            text,               -- adopted | declined | merged
  ruling_target     text,               -- the slug a `merged` row folds into
  reviewed_at       timestamptz,

  -- WHO IS SPEAKING, from the extractor's `model_ref.speaking`. Added by
  -- 20261112T0900_board_entry_speaking.sql: the value was paid for on every
  -- call and stored only on `claim`, which LEGACY_CELLS=off never writes.
  -- NULL = not recorded (the row predates the column), never a speaker.
  -- Never gates storage or display (rule 8). Named like the constraint the
  -- migration's inline CHECK produces, so the two render identically.
  -- LAST, where the migration's ADD COLUMN puts it on a migrated database
  -- (#626 review: a positional copy between two databases that differed only
  -- in column order once put values into the wrong columns).
  speaking          text,
  CONSTRAINT board_entry_speaking_check CHECK (speaking IN (
                                    'own-experience',
                                    'vendor-about-own-product',
                                    'relayed-from-elsewhere')),

  CONSTRAINT board_entry_model_scope_ck
    CHECK (model_scope IS NULL OR model_scope IN ('searched', 'mentioned')),
  CONSTRAINT board_entry_section_ck
    CHECK (section IN ('best_for', 'capability', 'metric')),

  CONSTRAINT board_entry_basis_ck
    CHECK (basis IS NULL OR basis IN ('stated', 'reported')),

  CONSTRAINT board_entry_polarity_ck
    CHECK (polarity IN ('positive', 'negative', 'neutral')),

  -- A metric row is the figure, its unit, and where it came from. Any one of
  -- them missing makes the row unrenderable, so it is refused at the boundary.
  CONSTRAINT board_entry_metric_complete_ck CHECK (
    CASE WHEN section = 'metric'
         THEN unit IS NOT NULL AND value_verbatim IS NOT NULL AND basis IS NOT NULL
         ELSE TRUE END
  ),

  -- Rule 1, restated in the schema. NO `IS NULL OR`: an unverified quote has no
  -- business in a table the board reads.
  CONSTRAINT board_entry_quote_verified_ck CHECK (quote_verified = true),

  CONSTRAINT board_entry_ruling_ck
    CHECK (ruling IS NULL OR ruling IN ('adopted', 'declined', 'merged')),
  CONSTRAINT board_entry_reviewed_ck
    CHECK ((ruling IS NULL) = (reviewed_at IS NULL)),
  CONSTRAINT board_entry_merge_target_ck CHECK (
    CASE WHEN ruling = 'merged' THEN ruling_target IS NOT NULL ELSE TRUE END
  ),

  -- IDEMPOTENT RE-RUNS. Re-classifying the same corpus must not double the
  -- report count the page shows, so the natural key is the quote in its
  -- document under this section and slug, at this pipeline version.
  CONSTRAINT board_entry_natural_key
    UNIQUE (document_id, section, slug, quote, pipeline_version)
);

-- The board reads by section then slug on every page load; the model pages read
-- by model. Both are the whole access pattern.
CREATE INDEX board_entry_section_slug_idx ON board_entry (section, slug);
CREATE INDEX board_entry_model_idx        ON board_entry (model_version_id);

-- ============================================================================

CREATE TABLE cell (
  model_version_id   text NOT NULL REFERENCES model_version(id),
  capability_key     text NOT NULL REFERENCES capability(key),
  condition_bucket   text NOT NULL,

  n_eff              real NOT NULL,   -- Σ w. w_max = 0.95, so n_eff ≥ 3.0
                                      -- already implies ≥4 claims
  independent_voices int NOT NULL,    -- distinct PEOPLE, after identity clustering
  platform_count     int NOT NULL,
  max_author_share   real NOT NULL,
  positive           int NOT NULL,
  negative           int NOT NULL,

  status             text NOT NULL,   -- published | insufficient | contested
  provenance         text NOT NULL,   -- harvested | hand_curated

  consensus_phrase   text,            -- TEMPLATE-ASSEMBLED from counts.
                                      -- Never model-written. Never a score.
  conditional_note   text,            -- "fine under 5 tools, breaks above 10"
  quote_ids          text[],

  freshest_at        timestamptz,
  median_age         interval,
  computed_at        timestamptz NOT NULL DEFAULT now(),
  pipeline_version   text NOT NULL,

  PRIMARY KEY (model_version_id, capability_key, condition_bucket),
  CONSTRAINT cell_status_ck     CHECK (status IN ('published','insufficient','contested')),
  CONSTRAINT cell_provenance_ck CHECK (provenance IN ('harvested','hand_curated'))
);

-- what the answer path reads. It never touches the pipeline (NFR-2).
CREATE VIEW cell_current AS
  SELECT * FROM cell WHERE status IN ('published', 'contested');

-- FR-31: match against the REPORTED limit, never the advertised one
CREATE TABLE reported_context (
  model_version_id text PRIMARY KEY REFERENCES model_version(id),
  advertised       int,
  reported_low     int,
  reported_high    int,
  quote_ids        text[],

  -- FR-31 reads `reported_low` as a HARD FILTER, so a hand-seeded value
  -- silently excludes models from every long-context recommendation.
  --
  -- Every other number on this board argues its case in front of the reader
  -- and can be disagreed with. This one removes candidates before the reader
  -- sees them: a wrong `cell` shows up as a phrase somebody can read, a wrong
  -- `reported_low` shows up as an absence, and nobody audits a model that was
  -- never in the list. Same guard as cell.provenance, for a stronger reason.
  --
  -- assert_no_fixtures() refuses to start outside development while any row
  -- here is hand_seeded. In development, where hand-seeded rows legitimately
  -- exist, judge/ names the exclusion and says the threshold is hand-seeded.
  provenance       text NOT NULL DEFAULT 'harvested',

  computed_at      timestamptz NOT NULL DEFAULT now(),

  CONSTRAINT reported_context_provenance_ck
    CHECK (provenance IN ('harvested', 'hand_seeded'))
);

CREATE TABLE label (
  id                  text PRIMARY KEY,
  model_version_id    text NOT NULL REFERENCES model_version(id),
  kind                text NOT NULL,   -- praised-for | criticised-for | contested
                                       -- undiscussed | just-launched
                                       -- possibly-changed | deprecating
  capability_key      text REFERENCES capability(key),
  state               text NOT NULL,   -- pending | provisional | established
                                       -- weakening | withdrawn
  -- FR-26: "click the label, see the words" is a property of the data
  earned_by_quote_ids text[] NOT NULL,
  first_seen_at       timestamptz NOT NULL DEFAULT now(),
  last_confirmed_at   timestamptz
);

-- FR-27: a board that changes its answers without explaining why
-- doesn't get trusted twice
CREATE TABLE label_change (
  id          text PRIMARY KEY,
  label_id    text NOT NULL REFERENCES label(id),
  direction   text NOT NULL,   -- gained | lost
  driver      text NOT NULL,   -- new-evidence | price-change
                               -- version-change | config-change
  quote_ids   text[],
  occurred_at timestamptz NOT NULL DEFAULT now()
);


-- ============================================================================
--  ANSWER PATH — judge/ fills these.
-- ============================================================================

CREATE TABLE task_profile (
  id                 text PRIMARY KEY,
  raw_text           text NOT NULL,
  profile            jsonb NOT NULL,
  complexity_tier    int,
  error_cost         text,   -- experimental | internal | customer-facing | irreversible

  -- THE VOLUME INVARIANT: the user always states REQUESTS.
  -- Role volume is always derived. Q6 multiplies by runs_per_request
  -- exactly once; nothing else may.
  requests_per_month bigint,

  inferred_fields    text[],  -- FR-30: shown to the user as editable
  created_at         timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE role (
  id                text PRIMARY KEY,
  task_profile_id   text NOT NULL REFERENCES task_profile(id),
  name              text NOT NULL,
  capability_needs  jsonb NOT NULL,
  runs_per_request  int NOT NULL DEFAULT 1,   -- where the money is
  failure_mode      text,                     -- silent | loud
  error_cost        text,
  dependents        text[]
);

CREATE TABLE answer (
  id          text PRIMARY KEY,
  role_id     text NOT NULL REFERENCES role(id),
  candidates  jsonb NOT NULL,   -- [{model_version_id, band, cost_per_task,
                                --   margins, weakest, risks, quote_ids}]
  abstained   boolean NOT NULL DEFAULT false,
  reason      text,
  assumptions text[],
  created_at  timestamptz NOT NULL DEFAULT now()
);

-- the only measure that can tell us we were wrong
CREATE TABLE outcome (
  answer_id        text PRIMARY KEY REFERENCES answer(id),
  adopted          boolean NOT NULL,
  model_version_id text REFERENCES model_version(id),
  success          boolean,
  retries          int,
  latency_ms       int,
  cost_usd         numeric(12,6),
  failure_kind     text,
  what_happened    text,
  reported_at      timestamptz NOT NULL DEFAULT now()
);


-- ============================================================================
--  QC
-- ============================================================================

CREATE TABLE golden_label (
  document_id text NOT NULL,
  label_type  text NOT NULL,   -- extraction | entity_resolution | filter
  label       jsonb NOT NULL,
  labeler     text NOT NULL,
  labeled_at  timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (document_id, label_type, labeler)
);

CREATE TABLE audit (
  id         text PRIMARY KEY,
  claim_id   text NOT NULL REFERENCES claim(id),
  auditor    text NOT NULL,
  verdict    text NOT NULL,   -- correct | wrong | unclear
  notes      text,
  audited_at timestamptz NOT NULL DEFAULT now()
);

-- Every feed is a source row. The initial nine are seeded from
-- `contract/sources.yaml` so the list is reviewable and diffable; feeds
-- discovered from links in already-harvested content are inserted here
-- directly and never written back to the contract file.
CREATE TABLE source (
  id           text PRIMARY KEY,
  platform     text NOT NULL,
  endpoint     text,
  base_trust   real NOT NULL,   -- github 0.95 · blog 0.90 · reddit 0.85
  tos_notes    text NOT NULL,   -- NFR-5: reviewed and recorded per source

  -- Item 20's shape, applied to sources. Without this, a feed that arrived by
  -- link is indistinguishable from one somebody vetted, and silently inherits
  -- a class ruling nobody made about it — a value that reads as reviewed,
  -- gating whether we are allowed to fetch at all.
  provenance   text NOT NULL,   -- seed | discovered

  -- NFR-5, the machine-readable half. `tos_notes` is the prose a human reads;
  -- these are what `assert_terms_reviewed()` gates on. A row with no ruling is
  -- refused, and a ruling whose evidence has gone stale is refused too — a
  -- ruling asserted forever against a site that changed in October is the
  -- unreviewed placeholder again, wearing a date.
  --
  -- NULLABLE, and that is rule 6 rather than laxity. `reddit` genuinely has
  -- no ruling: access is deferred, nobody has read the terms, and the row has
  -- to exist anyway because `watermark.source_id` references it. NOT NULL
  -- here would force one of two lies — a sentinel ruling id, which is the
  -- placeholder this design removed wearing a better name, or a fabricated
  -- date. NULL says "not reviewed", the reader can act on it, and
  -- `assert_terms_reviewed()` refuses to fetch it. An unreviewed source is
  -- visible as unreviewed instead of missing.
  terms_ruling      text,       -- an id from sources.yaml:terms_rulings
  terms_checked_on  date,       -- when this row's evidence was measured

  -- The mechanical observations the ruling is applied to: robots status and
  -- HTTP code, which paths are permitted, paywall, feed type.
  terms_evidence    jsonb,

  health_status text,
  last_yield   int,             -- FR-10: a drop means broken markup,
                                -- not a quiet internet

  CONSTRAINT source_provenance_ck CHECK (provenance IN ('seed', 'discovered')),

  -- The honest gap above is available to the hand-curated seed only. A feed
  -- that arrived by a link in harvested content must carry a ruling made
  -- about *its* host: without this, a discovered row inserts ruling-less and
  -- is indistinguishable at the gate from one somebody deferred on purpose.
  -- Item 20 again — the value that cannot be told apart from a considered one.
  CONSTRAINT source_discovered_needs_ruling_ck
    CHECK (provenance = 'seed' OR terms_ruling IS NOT NULL)
);

-- Deliberately NOT swept by assert_no_fixtures(). `source.provenance = 'seed'`
-- is a curation decision that stays, unlike `model_version.provenance = 'seed'`
-- which is a build fixture standing in for the week-5 poller.

-- FR-9: resume exactly where consumption paused
CREATE TABLE watermark (
  source_id       text NOT NULL REFERENCES source(id),
  query_key       text NOT NULL,
  last_run_at     timestamptz,
  cursor          text,

  -- FR-9's acceptance is "resumes with no gap and no REFETCH". A cursor alone
  -- cannot say whether a query paused mid-pagination or reached the end of
  -- its results, and on resume the first must be continued while the second
  -- must not.
  exhausted       boolean NOT NULL DEFAULT false,

  PRIMARY KEY (source_id, query_key)
);


-- ============================================================================
--  HARVEST RUNS — one row per source, per query, per run. collect/ fills it.
--
--  Serves three requirements that would otherwise each need their own place:
--    FR-9   whether a query finished or paused mid-pagination
--    FR-10  yield HISTORY, so a drop is visible as a drop. `source.last_yield`
--           holds one number with nothing to compare it against, and
--           collect/CLAUDE.md requires a 14-day burn-in before the related
--           alert arms for exactly that reason.
--    FR-11  truncation by a budget cap, named rather than silent
-- ============================================================================

CREATE TABLE harvest_run (
  id               text PRIMARY KEY,
  source_id        text NOT NULL REFERENCES source(id),
  query_key        text NOT NULL,   -- matches watermark.query_key

  started_at       timestamptz NOT NULL DEFAULT now(),
  finished_at      timestamptz,

  items_fetched    int NOT NULL DEFAULT 0,
  items_kept       int NOT NULL DEFAULT 0,   -- FR-10: the yield figure
  http_errors      int NOT NULL DEFAULT 0,

  -- NULL while running; false when paused mid-pagination; true when the query
  -- reached the end of its results and must not be resumed.
  exhausted        boolean,

  -- FR-11. NULL when the harvest ran to completion. Naming the cap that cut
  -- it short is what stops silent truncation reading as "we looked
  -- everywhere" when we did not. Closed set on purpose: FR-11's acceptance is
  -- a check, and a check over arbitrary strings is not one.
  --
  -- TWO KINDS, AND THE COVERAGE PAGE MUST RENDER THEM DIFFERENTLY:
  --
  --   CAPS WE CHOSE           query-budget · time-budget · extraction-budget
  --     "we decided not to look further"
  --
  --   THE PLATFORM STOPPING US   rate-limit · result-ceiling
  --     "we were not allowed to look further"
  --
  -- Those are opposite statements about the same missing data. One is a
  -- decision somebody can revisit by raising a budget; the other is a wall
  -- that raising a budget will not move, and the only remedies are narrower
  -- queries or a different access path.
  --
  -- `result-ceiling` covers any platform limit on how many results a query
  -- can ever yield, regardless of pagination: GitHub Search returns at most
  -- 1,000 results per query (100 per page) and at most 4,000 repositories
  -- for a repository search. Same class, same consequence.
  --
  -- NOT in this set: a query whose syntax the platform silently discarded.
  -- That query returned everything it matched, so it was not cut short. It
  -- was the wrong query, which is a different failure and needs a different
  -- signal.
  truncated_by     text,

  -- WHAT HAPPENED, and it is NOT a kind of truncation. `truncated_by` says a
  -- sweep stopped early; a refused sweep never started, so filing it there
  -- would make that column mean "cut short" and "never begun" at once.
  --
  --   ok        it ran
  --   refused   we declined to try - the terms gate said no
  --   error     we tried and something broke
  --
  -- The last two need different responses: a ruling gap and a network failure
  -- are not the same fault, and collapsing them files a compliance state as a
  -- defect.
  --
  -- NULL is still-running-or-killed, matching `job_run.outcome` exactly, and
  -- the vocabulary is job_run's for the same reason: that table spent a whole
  -- migration replacing `failed` with `error` so one concept has one word.
  --
  -- ⚠ ANY DURATION FIGURE OVER THIS TABLE MUST FILTER `outcome = 'ok'`.
  -- A refused run has finished_at ≈ started_at, because the gate check is all
  -- that happened between them. Averaging those in with real sweeps is not a
  -- small bias: BOTH harvest commands refuse until the terms rulings land, so
  -- the first population of this table is entirely refusals and the mean
  -- duration of a sweep would be the mean duration of a gate check.
  outcome          text,

  -- Issue #5. Pages requested against pages written to `raw/`, which differ the
  -- moment `max_pages` rises above one - and the difference is exactly what
  -- makes "recoverable by re-sieving" true or false for a run. A re-sieve that
  -- can say "this run stored page 1 of 4" is a re-sieve nobody over-trusts.
  --
  -- NULL means NOT RECORDED, never zero. A run that stored no pages is 0; a row
  -- written before these columns existed is unknown, and the two must not read
  -- alike (rule 6).
  pages_fetched    int,
  pages_stored     int,

  -- The sieve's own yield for this run, which the GitHub harvester already
  -- computes and rounds to three places. Carried here so FR-10's figure has a
  -- denominator that travels with it rather than being recomputed downstream.
  sieve_pass_rate  real,

  pipeline_version text NOT NULL,

  CONSTRAINT harvest_run_truncated_ck
    CHECK (truncated_by IS NULL OR truncated_by IN ('query-budget', 'rate-limit',
                                                    'time-budget', 'extraction-budget',
                                                    'result-ceiling')),

  CONSTRAINT harvest_run_outcome_ck
    CHECK (outcome IS NULL OR outcome IN ('ok', 'refused', 'error')),

  -- THE FAILED-CLOSE CASE IS WHY THIS EXISTS, and the argument is Engineer 2's.
  -- Without it, an update that sets `finished_at` and forgets `outcome` succeeds
  -- and leaves a row reading "finished, verdict unknown" - which is
  -- indistinguishable from a schema that never recorded verdicts at all. With
  -- it, that update is REJECTED and the row stays both-NULL, which is job_run's
  -- own "did not finish" and is TRUE.
  --
  -- So the constraint makes a half-written row accurate rather than missing.
  -- That is the better argument: the cost is not that a refused sweep gets a
  -- finished_at, it is that a partial write cannot lie.
  CONSTRAINT harvest_run_finish_ck
    CHECK ((finished_at IS NULL) = (outcome IS NULL))
);

-- `document.harvest_run_id`'s foreign key, declared here because `document` is
-- created ~680 lines above `harvest_run` and an inline REFERENCES would fail on
-- a fresh schema. See the RETRIEVAL PROVENANCE block on `document`.
--
-- NO ON DELETE CASCADE, deliberately. A document outlives the query that found
-- it: deleting a harvest_run must never delete evidence. ON DELETE SET NULL is
-- also wrong, because it would silently move a row from `run_recorded` to a
-- state its own CHECK forbids — so a harvest_run with documents cannot be
-- deleted at all, which is the correct answer for an append-only ledger.
ALTER TABLE document
  ADD CONSTRAINT document_harvest_run_fk
  FOREIGN KEY (harvest_run_id) REFERENCES harvest_run(id);
CREATE INDEX harvest_run_source_query_idx
  ON harvest_run (source_id, query_key, started_at DESC);
CREATE INDEX harvest_run_truncated_idx ON harvest_run (truncated_by)
  WHERE truncated_by IS NOT NULL;


-- ============================================================================
--  COVERAGE — what the board does not know.
--  collect/ fills this. judge/ reads it for the coverage page.
--
--  Gaps that live only in CLI output become permanent the first time somebody
--  scripts the load. FR-11's principle generalises past budget caps: a gap
--  nobody can see reads as "we looked everywhere" when we did not.
-- ============================================================================

CREATE TABLE coverage_gap (
  id               text PRIMARY KEY,
  kind             text NOT NULL,
  subject          text NOT NULL,   -- canonical_id. Deliberately NOT a foreign
                                    -- key: a gap can concern a model that is
                                    -- not in the registry, which is itself one
                                    -- of the things worth reporting.
  detail           text NOT NULL,
  observed_at      timestamptz NOT NULL DEFAULT now(),
  pipeline_version text NOT NULL,   -- every derived row carries one, so a
                                    -- reporting change is re-runnable

  -- An unconstrained `kind` is how a fifth gap type gets added later without
  -- the coverage page knowing it exists. Adding one is then a deliberate
  -- contract change with a review attached.
  CONSTRAINT coverage_gap_kind_ck CHECK (kind IN (
    'unsourced-field',
    'missing-spelling',
    'out-of-window',
    'unknown-release-date'
  )),

  -- A nightly re-run must not multiply the same gap.
  CONSTRAINT coverage_gap_unique UNIQUE (kind, subject, detail, pipeline_version)
);
CREATE INDEX coverage_gap_kind_idx ON coverage_gap (kind);


-- ============================================================================
--  THE RUN LEDGER — collect/ops/chain.py
--
--  Every stage of every nightly run. WRITTEN BEFORE THE WORK, updated after.
--
--  WHY A TABLE AND NOT THE JSONL ARTIFACT IT WAS FIRST PROPOSED AS. Three
--  defects reduced to one question a file on the machine cannot answer:
--
--      in_window at its schema default on 340 rows   has recompute_window run?
--      one last_swept_at from an ad-hoc mark_swept   has anything ever swept?
--      three writers greping as wired                has this caller ever run?
--
--  Each cost a manual investigation. `assert_no_phantom_sweeps` is cheap only
--  because it can join `last_swept_at` against `harvest_run` — a CONTRADICTION
--  is checkable and an ABSENCE is not. This table generalises that from one
--  column to every stage, in the database the rows are about.
-- ============================================================================

CREATE TABLE job_run (
  id            text PRIMARY KEY,
  stage         text NOT NULL,
  started_at    timestamptz NOT NULL DEFAULT now(),

  -- ⚠ NULL MEANS DID NOT FINISH. IT DOES NOT MEAN FAILED.
  --
  -- A killed process cannot write its own failure, so the absence has to carry
  -- that meaning: "started 03:00, never finished" is a fact, and a row written
  -- only on success leaves nothing at all, which reads as a night with no work.
  --
  -- Same treatment as `harvest_run.truncated_by` and for the same reason:
  -- ANYTHING READING THIS MUST NOT COLLAPSE THE TWO. `finished_at IS NULL` with
  -- `outcome IS NULL` is still-running-or-killed; `outcome = 'failed'` is a
  -- stage that ran and reported failure. A dashboard showing both as red loses
  -- the distinction between a crash and a refusal, which are opposite repairs.
  finished_at   timestamptz,

  -- NULL while running. Closed set, because a check over arbitrary strings is
  -- not a check.
  --   ok       the stage did its work
  --   refused  the stage declined deliberately — a gate, a missing input, a
  --            precondition. NOT an error, and it must not render as one.
  --   error    the stage tried and raised
  --
  -- These are `collect/ops/chain.py`'s OK / REFUSED / ERROR verbatim. The
  -- first version of this CHECK said 'failed' instead of 'error' and would
  -- have needed a writer translating between the two — one concept, two
  -- vocabularies, drifting from the day it was written. Corrected by
  -- 20260818T1520.
  outcome       text,

  -- NULL WHERE UNKNOWN, NEVER 0 (rule 6). A stage that refused counted nothing;
  -- 0 would assert it counted and found none, which is the distinction this
  -- project has now had to make four times.
  items_in      int,
  items_out     int,

  -- The refusal text, or the stage's own report. Free-form on purpose: the
  -- closed set above is what gets queried, this is what gets read.
  detail        jsonb,

  pipeline_version text NOT NULL,

  CONSTRAINT job_run_outcome_ck
    CHECK (outcome IS NULL OR outcome IN ('ok', 'refused', 'error')),

  -- An outcome without a finish is a row that claims to have concluded and did
  -- not record when. The reverse is legitimate and common: finished_at set with
  -- outcome NULL cannot happen either, so both directions are refused.
  CONSTRAINT job_run_finish_ck
    CHECK ((finished_at IS NULL) = (outcome IS NULL))
);

-- The two questions asked of this table: "when did stage X last run" and
-- "what is still running".
CREATE INDEX job_run_stage_idx ON job_run (stage, started_at DESC);
CREATE INDEX job_run_unfinished_idx ON job_run (started_at) WHERE finished_at IS NULL;

-- ══ SHARED TELEMETRY ══════════════════════════════════════════════════
-- Spend, fetch logs and quota readings from EVERY machine. Each writer
-- writes its var/ file first and these tables best-effort, so a run that
-- dies because the database is unreachable can still report it.
-- Added 2026-09-11 by 20260911T1000_shared_telemetry.sql.

-- ── every paid model call, from any machine ──────────────────────────────
CREATE TABLE IF NOT EXISTS spend_ledger (
  -- sha256 of machine|run|at|stage|model|tokens. Deterministic, so the same
  -- call recorded twice is one row and a re-run of the backfill is a no-op.
  id             text PRIMARY KEY,

  at             timestamptz NOT NULL,
  stage          text NOT NULL,
  model          text NOT NULL,
  input_tokens   integer NOT NULL,
  output_tokens  integer NOT NULL,

  -- numeric, not float: this is money and it gets summed. A double accumulates
  -- error across thousands of rows in the direction nobody audits.
  usd            numeric(16, 10) NOT NULL,

  -- The model has no published rate, so `usd` is 0.0 and the TOKENS are the
  -- only real figure on the row. A total containing one of these is a floor.
  unpriced       boolean NOT NULL DEFAULT false,

  machine        text NOT NULL,
  run_id         text,
  recorded_at    timestamptz NOT NULL DEFAULT now(),

  -- The same closed set rule 2 permits to call a model. Any other value is a
  -- rule-2 violation and should be refused by the database rather than appear
  -- as a new line on a chart nobody questions. 'blog' is the generator rule 2
  -- named on 2026-10-06; it is recorded OUTSIDE the daily cap
  -- (20261007T0900_spend_ledger_blog_stage.sql). 'quiz' is the quiz question
  -- drafter, outside the cap the same way (20261015T1400_quiz_question.sql).
  -- 'feed' is the evidence feed's paraphraser and summariser, outside the cap
  -- the same way (20261021T1000_evidence_feed.sql, PROPOSED).
  -- 'report_picture' is the News page's analysis pictures, outside the cap the
  -- same way (20261130T1600_report_pictures.sql, PROPOSED).
  -- 'browser_feed' is Jev's shadow answers on browser-feed posts, outside the
  -- cap the same way (20261211T1200_spend_ledger_browser_feed_stage.sql,
  -- PROPOSED with #743).
  -- 'iai_kind' is AI Watch's "what kind of post" decision model, in shadow,
  -- outside the cap the same way (20261211T1300_spend_ledger_iai_kind_stage.sql:
  -- added to whatever list the database holds, so no other stage is dropped).
  -- 'site_picture' is the home page's illustrations, made once by hand on
  -- 2026-12-14 and recorded from their manifest, outside the cap the same way
  -- (20261216T1000_spend_ledger_site_picture_stage.sql, PROPOSED with #767).
  -- 'iai_discovery' is account discovery's quality judge, outside the cap the
  -- same way (20261216T1100_iai_account_discovery.sql, PROPOSED: added at the
  -- end of whatever list the database holds).
  -- 'yt_lane' is the YouTube lane's model steps (selection, keyword mining,
  -- caption articles, classifiers) once they call a paid model, outside the cap
  -- the same way (20261217T0900_spend_ledger_yt_lane_stage.sql, PROPOSED
  -- 2026-12-17, anooj). Both migrations append to the list, so a database that
  -- applied them in the other order holds the same stages in another order.
  CONSTRAINT spend_ledger_stage_ck CHECK (stage IN ('extract', 'ask', 'blog', 'quiz', 'feed', 'report_picture', 'browser_feed', 'iai_kind', 'site_picture', 'iai_discovery', 'yt_lane'))
);

-- The two questions asked of this table: "what has today cost" (the shared cap)
-- and "what has this run cost".
CREATE INDEX IF NOT EXISTS spend_ledger_at_idx ON spend_ledger (at DESC);
CREATE INDEX IF NOT EXISTS spend_ledger_run_idx ON spend_ledger (run_id) WHERE run_id IS NOT NULL;

COMMENT ON COLUMN spend_ledger.machine IS
  'Hostname that recorded the call. NOT the person: this app has a single '
  'account, so who clicked is genuinely unknown and is not guessed here.';


-- ── the per-stage fetch log, one row per line ────────────────────────────
CREATE TABLE IF NOT EXISTS fetch_log (
  -- sha256 of run_id|seq|payload, for the same idempotence reason.
  id           text PRIMARY KEY,

  run_id       text NOT NULL,

  -- Position within the run. The log is a SEQUENCE — "E3 started" before "E3
  -- failed" is the whole meaning — and timestamps are second-resolution, so
  -- several lines share one. Ordering by `at` alone scrambles a run.
  seq          integer NOT NULL,

  at           timestamptz,
  machine      text NOT NULL,

  -- The line verbatim. Deliberately not columns-per-field: the writer adds
  -- stage-specific counts freely, and a schema that had to grow a column for
  -- each would be a schema people route around. The queryable bits are lifted
  -- out below.
  payload      jsonb NOT NULL,

  -- Lifted from the payload so a run can be listed without reading every line.
  kind         text,
  model_version_id text,

  recorded_at  timestamptz NOT NULL DEFAULT now(),

  CONSTRAINT fetch_log_run_seq_uq UNIQUE (run_id, seq)
);

CREATE INDEX IF NOT EXISTS fetch_log_run_idx ON fetch_log (run_id, seq);
CREATE INDEX IF NOT EXISTS fetch_log_recent_idx ON fetch_log (recorded_at DESC);

COMMENT ON TABLE fetch_log IS
  'A mirror of var/fetch/<run_id>.jsonl, written best-effort AFTER the file. '
  'The file is the survivor: a run that fails because the database is '
  'unreachable must still be able to report that it did.';


-- ── the metered-API quota, newest READING wins ───────────────────────────
CREATE TABLE IF NOT EXISTS rapidapi_quota (
  -- One row per METER, not per key and not per machine. Measured 2026-09-10:
  -- Reddit and X are separate accounts with separate limits (1,000,000 and
  -- 100,000), so a single row would show one meter's figure under the other's
  -- heading.
  meter           text PRIMARY KEY,

  quota_remaining bigint,
  quota_limit     bigint,

  -- WHEN THE READING WAS TAKEN, which is not when the row was written. Two
  -- machines racing on a decreasing counter can have the later WRITE carry the
  -- older READING; the upsert below compares this, so newest-reading wins.
  read_at         timestamptz NOT NULL,

  read_by         text NOT NULL,
  source_run_id   text,

  -- WHO OBSERVED IT. Provenance, and NOT whose quota it is - the board is
  -- hosted, so a run starts from any browser and the machine that read the
  -- header is rarely the one that "owns" anything. See `key_fingerprint`.
  machine         text NOT NULL,

  -- WHOSE COUNTER. sha256(api key)[:12], never the key - see
  -- collect/usage.py:key_fingerprint. `meter` says WHICH counter; this says
  -- whose, which is what a shared subscription merged by recency could not
  -- otherwise assert. NULL means not recorded (pre-2026-09-16 rows, or a
  -- reading taken with no credential) and never "a different account".
  key_fingerprint text,

  -- x-ratelimit-requests-reset AS READ: seconds remaining until this meter's
  -- window resets. Never a computed date - add it to `read_at` for the
  -- boundary. Both adapters have always parsed this header; until 2026-09-16
  -- nothing persisted it, so the window LENGTH stayed unmeasured while the
  -- panel called the quota "monthly". NULL is "not recorded", never "now".
  quota_reset_seconds bigint,

  recorded_at     timestamptz NOT NULL DEFAULT now(),

  -- A reading with neither figure is not a reading. Refused here as well as in
  -- collect/usage.py, because "no header" must never become "a quota of zero".
  CONSTRAINT rapidapi_quota_has_a_figure_ck
    CHECK (quota_remaining IS NOT NULL OR quota_limit IS NOT NULL)
);

COMMENT ON COLUMN rapidapi_quota.quota_limit IS
  'The denominator AS THIS READING STATED IT, or NULL when the response '
  'carried none. NEVER inherited from a previous reading: the arms are '
  'separately metered, so an inherited limit may belong to another meter.';


CREATE TABLE IF NOT EXISTS rapidapi_quota_reading (
  -- sha256 of meter|machine|run|observed_at|remaining|limit|reset|fingerprint.
  -- Deterministic, so a replay is a no-op. MACHINE AND RUN ARE IN THE HASH for
  -- spend_ledger's reason: two hosts can read the same counter in the same
  -- instant and those are two real observations of a shared subscription.
  id                  text PRIMARY KEY,

  -- Which meter. NOT a foreign key to rapidapi_quota: that table holds only the
  -- latest row per meter and may be pruned or rebuilt, and a history that can be
  -- deleted by tidying the thing it is the history OF is not a history.
  meter               text NOT NULL,

  quota_remaining     bigint,
  quota_limit         bigint,

  -- Seconds remaining until this meter's window resets, as read. Carried from
  -- the first row so the series can date window BOUNDARIES without a backfill -
  -- a backfill could not supply it anyway, since the header was never stored.
  quota_reset_seconds bigint,

  -- WHAT THE ARM READ. Second resolution, same value as rapidapi_quota.read_at.
  read_at             timestamptz NOT NULL,

  -- WHEN THIS CALL RECORDED IT. Microseconds. See the header: this is what makes
  -- two same-second readings two rows.
  observed_at         timestamptz NOT NULL,

  read_by             text NOT NULL,
  source_run_id       text,
  machine             text NOT NULL,

  -- WHICH SUBSCRIPTION. Without it a series spanning a key change reads as one
  -- counter that jumped, which is a wrong finding rather than a missing one.
  -- NULL is "not recorded" and never "a different account" (rule 6), same
  -- reading as 20260916T0930's column.
  key_fingerprint     text,

  recorded_at         timestamptz NOT NULL DEFAULT now(),

  -- Same refusal as the latest-row table and as collect/usage.py: a reading with
  -- neither figure is not a reading, and "no header" must never become "zero".
  CONSTRAINT rapidapi_quota_reading_has_a_figure_ck
    CHECK (quota_remaining IS NOT NULL OR quota_limit IS NOT NULL)
);

-- The series is always read per meter and in time order. Both questions this
-- table exists for - consumption rate, and where a window boundary falls - are
-- that scan.
CREATE INDEX IF NOT EXISTS rapidapi_quota_reading_meter_read_at_idx
  ON rapidapi_quota_reading (meter, read_at);

COMMENT ON TABLE rapidapi_quota_reading IS
  'Append-only history of RapidAPI quota header readings, one row per metered '
  'call. rapidapi_quota holds the latest row per meter and keeps its '
  'newest-reading-wins merge; this never updates and never deletes.';

COMMENT ON COLUMN rapidapi_quota_reading.observed_at IS
  'When this call recorded the reading, microsecond precision. Distinct from '
  'read_at, which is second resolution: two calls in one second that read the '
  'same figures must be two rows, because an unmoved counter is the signal.';


-- ============================================================================
--  BLOG GENERATION HISTORY AND REVIEW
--  (migration 20261006T1200_blog_generation_history.sql - why it exists and
--   why review is append-only are written there)
-- ============================================================================

CREATE TABLE blog_generation_run (
  id               text PRIMARY KEY,
  started_at       timestamptz NOT NULL,
  finished_at      timestamptz,
  state            text NOT NULL,
  requested_count  integer NOT NULL,
  model            text,
  cost_usd         numeric(12,6),
  tokens_in        bigint,
  tokens_out       bigint,
  posts_written    text[] NOT NULL DEFAULT '{}',
  posts_failed     text[] NOT NULL DEFAULT '{}',
  message          text,
  log              text
);

-- run_id is NULL for a post stored from files, which no recorded run wrote
-- (made nullable by 20261006T1500_blog_post_store.sql).
CREATE TABLE blog_post_review (
  id          text PRIMARY KEY,
  slug        text NOT NULL,
  run_id      text REFERENCES blog_generation_run(id),
  decision    text NOT NULL CHECK (decision IN ('approved', 'rejected', 'reopened')),
  reason      text,
  decided_at  timestamptz NOT NULL
);

CREATE INDEX blog_post_review_slug_at ON blog_post_review (slug, decided_at DESC);

-- ============================================================================
--  BLOG POSTS: pending, approved, or rejected (kept, never shown)
--  (migration 20261006T1500_blog_post_store.sql - the states, why a rejected
--   post is kept, and who writes are written there)
-- ============================================================================

CREATE TABLE blog_post (
  slug          text PRIMARY KEY,
  state         text NOT NULL CHECK (state IN ('pending', 'approved', 'rejected')),
  doc           jsonb NOT NULL,
  plan_key      text,
  run_id        text REFERENCES blog_generation_run(id),
  generated_at  timestamptz,
  stored_at     timestamptz NOT NULL
);

CREATE INDEX blog_post_state ON blog_post (state);

-- ============================================================================
--  THE SHARED RAW STORE: one row per raw payload, zlib-compressed
--  (migration 20261007T1200_raw_blob.sql - why it is a table and not a bucket,
--   the measured size, and the key format are written there)
-- ============================================================================

CREATE TABLE raw_blob (
  key        text PRIMARY KEY,
  data       bytea NOT NULL,
  size       bigint NOT NULL,
  stored_at  timestamptz NOT NULL DEFAULT now()
);

-- THE QUIZ'S QUESTION BANK (2026-10-15): drafted by a model, approved by a
-- person; the daily quiz draws approved rows only. See
-- contract/migrations/20261015T1400_quiz_question.sql.
CREATE TABLE IF NOT EXISTS quiz_question (
  -- qq_ + sha256 of the normalised question text, so a re-draft of the same
  -- question is one row, not two.
  id              text PRIMARY KEY,
  topic           text NOT NULL,
  difficulty      text NOT NULL,
  question        text NOT NULL,
  -- Exactly four answer texts, in the order drafted. The page shuffles.
  options         jsonb NOT NULL,
  answer_index    integer NOT NULL,
  explanation     text NOT NULL,
  state           text NOT NULL DEFAULT 'pending',
  proposer_model  text NOT NULL,
  run_id          text NOT NULL,
  generated_at    timestamptz NOT NULL DEFAULT now(),
  reviewed_at     timestamptz,
  review_note     text,
  CONSTRAINT quiz_question_state_ck CHECK (state IN ('pending', 'approved', 'rejected')),
  CONSTRAINT quiz_question_difficulty_ck CHECK (difficulty IN ('easy', 'medium', 'hard')),
  CONSTRAINT quiz_question_options_ck
    CHECK (jsonb_typeof(options) = 'array' AND jsonb_array_length(options) = 4),
  CONSTRAINT quiz_question_answer_ck CHECK (answer_index BETWEEN 0 AND 3),
  -- A decision has a time; a pending question has none.
  CONSTRAINT quiz_question_reviewed_ck CHECK ((state = 'pending') = (reviewed_at IS NULL))
);

CREATE INDEX IF NOT EXISTS quiz_question_state_idx ON quiz_question (state);

-- THE BLOG'S TOPIC HARVEST (2026-10-16): papers and posts about AI in general,
-- for the blog only. See contract/migrations/20261016T0900_topic_item.sql.
CREATE TABLE IF NOT EXISTS topic_item (
  -- 'arxiv:<id>' for a paper; '<feed source id>|<entry id>' for a post.
  id            text PRIMARY KEY,
  -- 'arxiv', or the feed's source id as contract/sources.yaml names it.
  source        text NOT NULL,
  kind          text NOT NULL,
  title         text NOT NULL,
  -- The abstract or the feed summary, as plain text. NULL when the feed gives none.
  summary       text,
  url           text NOT NULL,
  authors       text[] NOT NULL DEFAULT '{}',
  -- When the publisher says it was published. NULL when it does not say.
  published_at  timestamptz,
  -- The blog_topics.yaml keys its title and summary match. Recomputed on every
  -- harvest, so a topic added later re-labels old items.
  topics        text[] NOT NULL DEFAULT '{}',
  harvested_at  timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT topic_item_kind_ck CHECK (kind IN ('paper', 'post'))
);

CREATE INDEX IF NOT EXISTS topic_item_published_idx ON topic_item (published_at);
CREATE INDEX IF NOT EXISTS topic_item_topics_idx ON topic_item USING gin (topics);

-- READERS' DISCUSSION POSTS (2026-10-20): stored pending, shown only once a
-- person approves them in Admin -> Discussions; never added to any count. See
-- contract/migrations/20261020T1000_discussion_post.sql.
CREATE TABLE IF NOT EXISTS discussion_post (
  -- dp_ + random hex. A post is not deduplicated by its text.
  id            text PRIMARY KEY,
  -- One of contract/discussions.yaml `topics[].slug`, checked in code.
  topic         text NOT NULL,
  -- The post this answers; NULL for a post that opens a discussion. A reply
  -- takes its parent's topic.
  parent_id     text REFERENCES discussion_post (id) ON DELETE CASCADE,
  -- A post's title; NULL exactly for a reply (CHECK below).
  title         text,
  body          text NOT NULL,
  -- The display name, required in code since 2026-10-20 (judge/discussions.py);
  -- the column stays nullable, so a NULL can only predate that.
  author_name   text,
  -- Optional canonical id of the model the post is about.
  model_id      text,
  state         text NOT NULL DEFAULT 'pending',
  created_at    timestamptz NOT NULL DEFAULT now(),
  reviewed_at   timestamptz,
  review_note   text,
  CONSTRAINT discussion_post_state_ck CHECK (state IN ('pending', 'approved', 'rejected')),
  -- A decision has a time; a pending post has none.
  CONSTRAINT discussion_post_reviewed_ck CHECK ((state = 'pending') = (reviewed_at IS NULL)),
  -- A post has a title and no parent; a reply has a parent and no title.
  CONSTRAINT discussion_post_reply_ck CHECK ((parent_id IS NULL) = (title IS NOT NULL))
);

CREATE INDEX IF NOT EXISTS discussion_post_state_idx ON discussion_post (state, created_at DESC);
CREATE INDEX IF NOT EXISTS discussion_post_parent_idx ON discussion_post (parent_id);

-- THE EVIDENCE FEED (2026-10-21, PROPOSED): each report in our own words, its
-- source beside it, and a person-approved summary per model. See
-- contract/migrations/20261021T1000_evidence_feed.sql.
-- ONE PARAPHRASE PER REPORT, per prompt version. A report is one document
-- about one model - the unit the board counts as "reports".
CREATE TABLE IF NOT EXISTS feed_paraphrase (
  document_id       text NOT NULL REFERENCES document (id),
  -- The registry id the board groups on (board_entry.model_version_id can hold
  -- either id shape; this is the resolved one).
  model_version_id  text NOT NULL REFERENCES model_version (id),
  prompt_version    text NOT NULL,
  -- sha256 of the excerpts this was written from. When a report gains or
  -- loses an entry the digest changes and the paraphrase is re-drafted, so a
  -- stored paraphrase never describes a different set of quotes from the one
  -- the counts are made of.
  excerpts_digest   text NOT NULL,
  text              text NOT NULL,
  -- The model OpenRouter SERVED, not the one asked for.
  proposer_model    text NOT NULL,
  run_id            text NOT NULL,
  generated_at      timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (document_id, model_version_id, prompt_version)
);

CREATE INDEX IF NOT EXISTS feed_paraphrase_model_idx ON feed_paraphrase (model_version_id);

-- HOW A REDDIT OR X DOCUMENT IS CITED: the platform's official embed, or the
-- reason there is none. One row per document, whichever models it is about.
-- A Reddit link post's `document.url` is the LINKED content, not the thread,
-- so the post address comes from the raw payload (scripts/build_evidence_feed.py).
CREATE TABLE IF NOT EXISTS feed_embed (
  document_id  text PRIMARY KEY REFERENCES document (id),
  platform     text NOT NULL,
  outcome      text NOT NULL,
  -- The ID-ONLY address (judge/feed/items.py canonical_embed_url):
  -- reddit.com/comments/<post>/[_/<comment>/] or x.com/i/status/<id>. No
  -- subreddit, no title slug, no handle; the payload carries only the ids.
  -- (Reddit's oEmbed title, author and community were stored here until the
  -- #558 second review, 2026-10-23: nothing read them, and the embed shows
  -- them itself. Dropped before this migration first ran on a shared DB.)
  url          text,
  resolved_at  timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT feed_embed_platform_ck CHECK (platform IN ('reddit', 'x')),
  CONSTRAINT feed_embed_outcome_ck
    CHECK (outcome IN ('embeddable', 'no_post_address', 'unavailable')),
  -- An address exactly when there is something to embed.
  CONSTRAINT feed_embed_url_ck CHECK ((outcome = 'embeddable') = (url IS NOT NULL))
);

-- ONE PAGE PER MODEL, DRAFTED BY A MODEL, APPROVED BY A PERSON. The page shows
-- the newest approved row; a new approval supersedes the last.
CREATE TABLE IF NOT EXISTS feed_summary (
  -- fs_ + random hex.
  id                 text PRIMARY KEY,
  model_version_id   text NOT NULL REFERENCES model_version (id),
  prompt_version     text NOT NULL,
  -- [{"text": ..., "cites": [document_id, ...]}], every paragraph citing at
  -- least one report it was written from (checked in code).
  paragraphs         jsonb NOT NULL,
  -- What the soft checks found, for the reviewer: [{"check": ..., "detail": ...}].
  flags              jsonb NOT NULL DEFAULT '[]'::jsonb,
  -- The denominator travels with the summary (rule 7): written from the newest
  -- `reports_used` of `reports_available` paraphrased reports.
  reports_used       integer NOT NULL,
  reports_available  integer NOT NULL,
  -- When the newest report it was written from was POSTED, so the page can say
  -- how many reports arrived since.
  newest_report_at   timestamptz,
  state              text NOT NULL DEFAULT 'pending',
  proposer_model     text NOT NULL,
  run_id             text NOT NULL,
  generated_at       timestamptz NOT NULL DEFAULT now(),
  reviewed_at        timestamptz,
  review_note        text,
  -- A REVISION IS A SUMMARY WITH A PARENT (2026-10-27, PROPOSED,
  -- 20261027T1200_feed_agent.sql): the approved summary it edits, and each
  -- edited point - before, after, the reports it adds, why. A draft has neither.
  parent_id          text REFERENCES feed_summary (id),
  changes            jsonb,
  CONSTRAINT feed_summary_state_ck
    CHECK (state IN ('pending', 'approved', 'rejected', 'superseded')),
  -- A decision has a time; a pending draft has none.
  CONSTRAINT feed_summary_reviewed_ck CHECK ((state = 'pending') = (reviewed_at IS NULL)),
  CONSTRAINT feed_summary_paragraphs_ck
    CHECK (jsonb_typeof(paragraphs) = 'array' AND jsonb_array_length(paragraphs) > 0),
  CONSTRAINT feed_summary_reports_ck CHECK (0 < reports_used AND reports_used <= reports_available),
  CONSTRAINT feed_summary_revision_ck CHECK ((parent_id IS NULL) = (changes IS NULL))
);

CREATE INDEX IF NOT EXISTS feed_summary_model_state_idx ON feed_summary (model_version_id, state, generated_at DESC);

-- ── The Benchmarks page (2026-10-22) ─────────────────────────────────────────
-- contract/migrations/20261022T1200_bench_tables.sql, which says what each table
-- is for. Separate from the board: nothing here is evidence or read into a count.

-- One execution of the pipeline: its trigger, status, report and log.
CREATE TABLE IF NOT EXISTS bench_run (
  id            bigserial PRIMARY KEY,
  -- Set by the page's Run button so it can find the run it started.
  request_id    text,
  trigger       text NOT NULL,
  scope         text NOT NULL,
  dry_run       boolean NOT NULL DEFAULT false,
  status        text NOT NULL DEFAULT 'running',
  started_at    timestamptz NOT NULL DEFAULT now(),
  finished_at   timestamptz,
  -- Per-source results, totals and alerts (doc 14 "per-source run report", 20.5).
  report        jsonb,
  -- The run's whole terminal output at verbose level (doc 23.1 rule 7), so a
  -- run can be read on the page after the log file is gone.
  log_text      text,
  CONSTRAINT bench_run_status_ck CHECK (status IN ('running', 'ok', 'partial', 'error', 'dry_run')),
  CONSTRAINT bench_run_trigger_ck CHECK (trigger IN ('manual_run', 'page_button', 'scheduled')),
  CONSTRAINT bench_run_finished_ck CHECK ((status = 'running') = (finished_at IS NULL))
);
CREATE INDEX IF NOT EXISTS bench_run_started_idx ON bench_run (started_at DESC);
CREATE INDEX IF NOT EXISTS bench_run_request_idx ON bench_run (request_id);

-- One line of the table: a seed model's base row, or a setting row under it
-- ("GPT 6 Astra (max)") created the first time a source publishes that setting.
CREATE TABLE IF NOT EXISTS bench_row (
  -- "<registry id>" for the base row, "<registry id>:<setting>" for a setting row.
  row_id             text PRIMARY KEY,
  host_model_id      text NOT NULL,
  setting            text,
  -- A dated release of the model, as the source wrote the date ("(12/25)",
  -- "0813", "2025-12-11"): its own row, never filled from the model's row.
  dated              text,
  display_label      text NOT NULL,
  auto_created       boolean NOT NULL DEFAULT false,
  first_seen_source  text,
  first_seen_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS bench_row_model_idx ON bench_row (host_model_id);

-- The saved copy of each fetched page or file, gzip-compressed, so a source
-- can be re-parsed without fetching it again (doc 4, use_snapshot).
CREATE TABLE IF NOT EXISTS bench_snapshot (
  id            bigserial PRIMARY KEY,
  run_id        bigint NOT NULL REFERENCES bench_run (id),
  source_key    text NOT NULL,
  method        text NOT NULL,
  url           text NOT NULL,
  final_url     text,
  http_status   integer,
  content_hash  text NOT NULL,
  size_bytes    integer NOT NULL,
  body_gz       bytea NOT NULL,
  fetched_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS bench_snapshot_source_idx ON bench_snapshot (source_key, fetched_at DESC);

-- One source's value for one cell. Several sources can hold one; merge picks
-- which is published. Kept while the source lists it; `stale` once it stops.
CREATE TABLE IF NOT EXISTS bench_observation (
  source_key          text NOT NULL,
  row_id              text NOT NULL REFERENCES bench_row (row_id),
  benchmark_key       text NOT NULL,
  metric              text NOT NULL,
  value               double precision NOT NULL,
  rank_high           integer,
  tied                boolean NOT NULL DEFAULT false,
  rank_out_of         integer,
  rank_board          text,
  -- The test setup ("mini-SWE-agent", "Claude Code"); NULL = none stated.
  variant             text,
  raw_text            text NOT NULL,
  raw_model_name      text NOT NULL,
  url                 text NOT NULL,
  -- The source's own date for the value (a run date, an entry date), as given.
  source_date         text,
  setting_not_stated  boolean NOT NULL DEFAULT false,
  priority            integer NOT NULL,
  run_id              bigint NOT NULL REFERENCES bench_run (id),
  collected_at        timestamptz NOT NULL,
  stale               boolean NOT NULL DEFAULT false,
  -- The pipeline that read it (collect/benchmarks/store.PIPELINE_VERSION): a
  -- change to parsing, matching or merging is re-runnable and diffable.
  pipeline_version    text NOT NULL,
  PRIMARY KEY (source_key, row_id, benchmark_key, metric),
  CONSTRAINT bench_observation_metric_ck CHECK (metric IN ('score', 'rank', 'rating'))
);

-- The published table: one value per (row, benchmark, metric), with where it came from.
CREATE TABLE IF NOT EXISTS bench_cell (
  row_id              text NOT NULL REFERENCES bench_row (row_id),
  benchmark_key       text NOT NULL,
  metric              text NOT NULL,
  value               double precision NOT NULL,
  rank_high           integer,
  tied                boolean NOT NULL DEFAULT false,
  rank_out_of         integer,
  rank_board          text,
  variant             text,
  benchmark_version   text,
  source_key          text NOT NULL,
  url                 text NOT NULL,
  raw_text            text NOT NULL,
  raw_model_name      text NOT NULL,
  source_date         text,
  setting_not_stated  boolean NOT NULL DEFAULT false,
  collected_at        timestamptz NOT NULL,
  needs_review        boolean NOT NULL DEFAULT false,
  run_id              bigint NOT NULL REFERENCES bench_run (id),
  updated_at          timestamptz NOT NULL DEFAULT now(),
  -- As on bench_observation: the pipeline that published it.
  pipeline_version    text NOT NULL,
  PRIMARY KEY (row_id, benchmark_key, metric),
  CONSTRAINT bench_cell_metric_ck CHECK (metric IN ('score', 'rank', 'rating'))
);

-- The changelog: every cell added, changed or removed, by run. Never pruned.
CREATE TABLE IF NOT EXISTS bench_change (
  id               bigserial PRIMARY KEY,
  run_id           bigint NOT NULL REFERENCES bench_run (id),
  changed_at       timestamptz NOT NULL DEFAULT now(),
  row_id           text NOT NULL,
  benchmark_key    text,
  metric           text,
  -- added | updated | removed | source_changed | variant_added
  change_type      text NOT NULL,
  old_value        double precision,
  new_value        double precision,
  -- The values as the sources printed them ("88.0", "0.9577", "#3"): what the
  -- page shows. old_value/new_value are the same values in one unit, for the checks.
  old_raw          text,
  new_raw          text,
  old_source       text,
  new_source       text,
  rank_out_of_old  integer,
  rank_out_of_new  integer,
  -- The source's own date for the new value (an entry or release date), as
  -- given; NULL when the source states none. Tells a fresh result from a backfill.
  source_date      text,
  -- better | worse | same, worked out from the column's direction (ranks: lower is better).
  direction        text,
  reason           text NOT NULL,
  actor            text NOT NULL,
  note             text,
  needs_review     boolean NOT NULL DEFAULT false,
  CONSTRAINT bench_change_type_ck CHECK (change_type IN
    ('added', 'updated', 'removed', 'source_changed', 'variant_added')),
  CONSTRAINT bench_change_direction_ck CHECK (direction IN ('better', 'worse', 'same'))
);
CREATE INDEX IF NOT EXISTS bench_change_run_idx ON bench_change (run_id);
CREATE INDEX IF NOT EXISTS bench_change_at_idx ON bench_change (changed_at DESC);

-- A flagged problem waiting for a person (doc 20.3).
CREATE TABLE IF NOT EXISTS bench_review_item (
  id             bigserial PRIMARY KEY,
  run_id         bigint NOT NULL REFERENCES bench_run (id),
  -- The check that raised it: disagreement, large_jump, ambiguous_duplicate, unknown_setting, ...
  check_code     text NOT NULL,
  severity       text NOT NULL DEFAULT 'flag',
  source_key     text,
  row_id         text,
  benchmark_key  text,
  metric         text,
  message        text NOT NULL,
  status         text NOT NULL DEFAULT 'open',
  created_at     timestamptz NOT NULL DEFAULT now(),
  -- resolved: a later run that read the same source no longer raised it
  -- (the name now matches, the duplicate is decided, ...). Set by the run.
  CONSTRAINT bench_review_status_ck CHECK (status IN ('open', 'accepted', 'overridden', 'rejected', 'resolved')),
  CONSTRAINT bench_review_severity_ck CHECK (severity IN ('flag', 'block'))
);
CREATE INDEX IF NOT EXISTS bench_review_status_idx ON bench_review_item (status, created_at DESC);

-- Names a source lists that match no tracked model (doc 6, B6). The list
-- a person reads to add an alias. No "closest model" is stored: a similar
-- name is a different model (2026-10-22).
CREATE TABLE IF NOT EXISTS bench_unmatched (
  source_key        text NOT NULL,
  raw_name          text NOT NULL,
  -- unmatched | similar_to_registry | unknown_setting | setting_not_allowed
  reason            text NOT NULL,
  -- The name without a setting or date at its end ("GPT-5.2 (xhigh)" -> "GPT-5.2"),
  -- and the same normalised: what a decision in bench_name_decision is keyed on.
  base_name         text,
  base_key          text,
  -- reason similar_to_registry: the registry/tracked models this name is very
  -- close to (same numbers, only filler words differ). Shown for a person to
  -- confirm with Same model as; never matched automatically.
  similar_to        text[],
  seen_count        integer NOT NULL DEFAULT 1,
  first_seen        timestamptz NOT NULL DEFAULT now(),
  last_seen         timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (source_key, raw_name)
);

-- What a person decided about a name in the Unmatched list (Benchmarks page ->
-- Unmatched names). The next run, or a re-parse of the saved pages, applies it:
--   alias    the name is the same model as `target_model_id`, written differently
--   new_row  the name is a model of its own: it gets a row below the tracked ones
--   ignore   leave it out of the Unmatched list
-- Stored here, not in YAML, so a decision needs no code change (2026-10-23).
CREATE TABLE IF NOT EXISTS bench_name_decision (
  -- The name normalised the way matching compares names (bench_unmatched.base_key).
  name_key          text PRIMARY KEY,
  name              text NOT NULL,
  action            text NOT NULL,
  target_model_id   text,
  actor             text NOT NULL,
  created_at        timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT bench_name_decision_action_ck CHECK (action IN ('alias', 'new_row', 'ignore')),
  CONSTRAINT bench_name_decision_target_ck CHECK ((action = 'alias') = (target_model_id IS NOT NULL))
);

-- THE FEED AGENT'S MEMORY OF REFUSALS (2026-10-27, PROPOSED,
-- 20261027T1200_feed_agent.sql). Nothing is scheduled until a refusal is
-- remembered (Parvathi, #558): an unstored refusal is paid for again every run.
-- A paraphrase the checks refused, for the excerpts it was asked from; asked
-- again only when the excerpts or the prompt version change.
CREATE TABLE IF NOT EXISTS feed_paraphrase_refusal (
  document_id       text NOT NULL REFERENCES document (id),
  model_version_id  text NOT NULL REFERENCES model_version (id),
  prompt_version    text NOT NULL,
  excerpts_digest   text NOT NULL,
  reason            text NOT NULL,
  run_id            text NOT NULL,
  refused_at        timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (document_id, model_version_id, prompt_version)
);

-- Every summary attempt and its outcome: stored, refused, or no change. The
-- weekly cadence counts from `attempted_at`; a model is not asked again until a
-- report newer than `newest_report_at` arrives.
CREATE TABLE IF NOT EXISTS feed_summary_attempt (
  id                  bigserial PRIMARY KEY,
  model_version_id    text NOT NULL REFERENCES model_version (id),
  kind                text NOT NULL,
  outcome             text NOT NULL,
  parent_id           text REFERENCES feed_summary (id),
  summary_id          text REFERENCES feed_summary (id),
  newest_report_at    timestamptz,
  reports_considered  integer NOT NULL,
  detail              text,
  prompt_version      text NOT NULL,
  run_id              text NOT NULL,
  attempted_at        timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT feed_summary_attempt_kind_ck CHECK (kind IN ('draft', 'revision')),
  CONSTRAINT feed_summary_attempt_outcome_ck CHECK (outcome IN ('stored', 'refused', 'no_change')),
  CONSTRAINT feed_summary_attempt_stored_ck CHECK ((outcome = 'stored') = (summary_id IS NOT NULL)),
  CONSTRAINT feed_summary_attempt_parent_ck CHECK ((kind = 'revision') = (parent_id IS NOT NULL)),
  CONSTRAINT feed_summary_attempt_reports_ck CHECK (reports_considered >= 0)
);

CREATE INDEX IF NOT EXISTS feed_summary_attempt_model_idx ON feed_summary_attempt (model_version_id, attempted_at DESC);

-- Fresh AI news for the News page, /news (2026-10-28, contract/news_sources.yaml;
-- migrations/20261028T1200_news_item.sql says what each column means).
-- WHO WRITES: collect/news/harvest.py. WHO READS: judge/news.py.
-- Never evidence: no claim, quote or board entry is made from a news item.
CREATE TABLE IF NOT EXISTS news_item (
  id                text PRIMARY KEY,
  slug              text NOT NULL UNIQUE,
  source_key        text NOT NULL,
  url               text NOT NULL,
  title             text NOT NULL,
  published_at      timestamptz,
  summary           text,
  summary_source    text,
  feed_summary      text,
  feed_summary_source text,
  author            text,
  categories        text[] NOT NULL DEFAULT '{}',
  image_url         text,
  image_source      text,
  preview_checked_at timestamptz,
  preview_outcome   text,
  preview_attempts  integer NOT NULL DEFAULT 0,
  preview_raw_ref   text,
  llm_keywords      text[] NOT NULL DEFAULT '{}',
  daily_count       integer,
  raw_ref           text NOT NULL,
  first_seen_at     timestamptz NOT NULL,
  updated_at        timestamptz NOT NULL,
  pipeline_version  text NOT NULL,
  CONSTRAINT news_item_daily_count_ck CHECK (daily_count IS NULL OR daily_count > 0),
  CONSTRAINT news_item_image_https_ck CHECK (image_url IS NULL OR image_url LIKE 'https://%'),
  CONSTRAINT news_item_image_source_ck CHECK (image_source IN ('feed', 'link_preview')),
  CONSTRAINT news_item_image_has_source_ck CHECK ((image_url IS NULL) = (image_source IS NULL)),
  CONSTRAINT news_item_summary_source_ck
    CHECK (summary_source IN ('feed', 'feed_content', 'page_description')),
  CONSTRAINT news_item_summary_has_source_ck CHECK ((summary IS NULL) = (summary_source IS NULL)),
  CONSTRAINT news_item_feed_summary_source_ck CHECK (feed_summary_source IN ('feed', 'feed_content')),
  CONSTRAINT news_item_feed_summary_has_source_ck
    CHECK ((feed_summary IS NULL) = (feed_summary_source IS NULL)),
  CONSTRAINT news_item_preview_outcome_ck CHECK (preview_outcome IN
    ('found', 'none', 'robots_refused', 'robots_no_answer', 'not_https', 'not_html',
     'http_error', 'error')),
  CONSTRAINT news_item_preview_attempts_ck CHECK (preview_attempts >= 0)
);

CREATE INDEX IF NOT EXISTS news_item_published_idx ON news_item (published_at DESC);
CREATE INDEX IF NOT EXISTS news_item_seen_idx ON news_item (first_seen_at DESC);

-- What each source's read did in each run (ok, refused by robots.txt, failed),
-- so the page says a source is quiet or failing rather than show nothing.
CREATE TABLE IF NOT EXISTS news_fetch (
  run_id            text NOT NULL,
  source_key        text NOT NULL,
  fetched_at        timestamptz NOT NULL,
  outcome           text NOT NULL,
  http_status       integer,
  detail            text,
  items_seen        integer,
  items_new         integer,
  PRIMARY KEY (run_id, source_key),
  CONSTRAINT news_fetch_outcome_ck
    CHECK (outcome IN ('ok', 'robots_refused', 'http_error', 'error')),
  CONSTRAINT news_fetch_detail_ck CHECK ((outcome = 'ok') = (detail IS NULL))
);

CREATE INDEX IF NOT EXISTS news_fetch_source_idx ON news_fetch (source_key, fetched_at DESC);

-- The News edition (2026-11-30, PROPOSED with feat/data-representation;
-- migrations/20261130T1200_news_edition.sql). The editor-in-chief proposes,
-- code checks each item at ingest, a person approves item by item; only
-- approved, unstruck, passing items reach /ai-news. Writer and reader:
-- judge/news_edition.py (store, approve, for_review, latest_approved).
CREATE TABLE IF NOT EXISTS news_edition (
  id               text PRIMARY KEY,
  edition_date     date NOT NULL,
  created_at       timestamptz NOT NULL DEFAULT now(),
  writer           text NOT NULL,
  window_from      timestamptz NOT NULL,
  window_to        timestamptz NOT NULL,
  status           text NOT NULL,
  edition          jsonb NOT NULL,
  items            jsonb NOT NULL,
  struck           text[] NOT NULL DEFAULT '{}',
  approved_by      text,
  approved_at      timestamptz,
  pipeline_version text NOT NULL,
  CONSTRAINT news_edition_status_ck CHECK (status IN ('proposed', 'approved', 'refused')),
  CONSTRAINT news_edition_approved_ck CHECK ((status = 'approved') = (approved_at IS NOT NULL))
);

CREATE INDEX IF NOT EXISTS news_edition_date_idx ON news_edition (edition_date DESC, created_at DESC);

-- Our reports (2026-11-30, PROPOSED with feat/data-representation;
-- migrations/20261130T1500_news_report.sql). The reporter proposes a report,
-- code checks every part at ingest, a person approves or rejects it; only
-- approved reports reach /ai-news. Writer and reader: judge/news_reports.py.
CREATE TABLE IF NOT EXISTS news_report (
  id               text PRIMARY KEY,
  slug             text NOT NULL,
  report_date      date NOT NULL,
  created_at       timestamptz NOT NULL DEFAULT now(),
  writer           text NOT NULL,
  status           text NOT NULL,
  report           jsonb NOT NULL,
  checks           jsonb NOT NULL,
  public           jsonb,
  decided_by       text,
  decided_at       timestamptz,
  decision_note    text,
  pipeline_version text NOT NULL,
  CONSTRAINT news_report_status_ck CHECK (status IN ('proposed', 'approved', 'rejected', 'refused', 'withdrawn')),
  CONSTRAINT news_report_decided_ck CHECK ((status IN ('approved', 'rejected')) = (decided_at IS NOT NULL)),
  CONSTRAINT news_report_public_ck CHECK ((status = 'refused') = (public IS NULL))
);

CREATE INDEX IF NOT EXISTS news_report_date_idx ON news_report (report_date DESC, created_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS news_report_approved_slug_uq ON news_report (slug) WHERE status = 'approved';

-- AI in industries blogs (2026-12-01, PROPOSED with feat/industry-blogs;
-- migrations/20261201T1000_industry_blog_post.sql). One story per row, one
-- industry per story; stored `pending` by scripts/industry_blogs.py ingest, and
-- shown under Blogs -> AI in industries only once a person approves it in Admin.
-- Writer and reader: judge/industry_blogs.py.
CREATE TABLE IF NOT EXISTS industry_blog_post (
  slug           text PRIMARY KEY,
  domain         text NOT NULL,
  status         text NOT NULL,
  doc            jsonb NOT NULL,
  writer         text NOT NULL,
  stored_at      timestamptz NOT NULL DEFAULT now(),
  decided_by     text,
  decided_at     timestamptz,
  decision_note  text,
  CONSTRAINT industry_blog_post_status_ck CHECK (status IN ('pending', 'approved', 'rejected')),
  CONSTRAINT industry_blog_post_decided_ck CHECK ((status IN ('approved', 'rejected')) = (decided_at IS NOT NULL))
);

CREATE INDEX IF NOT EXISTS industry_blog_post_domain_idx ON industry_blog_post (domain, status);

-- The analysis pictures (2026-11-30, PROPOSED; migrations/20261130T1600_report_pictures.sql).
-- Writer and reader: judge/news_report_pictures.py (generate, served, for_admin).
CREATE TABLE IF NOT EXISTS news_report_picture (
  id               text PRIMARY KEY,
  created_at       timestamptz NOT NULL DEFAULT now(),
  model            text NOT NULL,
  prompt           text NOT NULL,
  alt              text NOT NULL,
  content_type     text NOT NULL,
  width            integer NOT NULL,
  height           integer NOT NULL,
  bytes            bytea NOT NULL,
  usd              numeric(16, 10),
  pipeline_version text NOT NULL,
  CONSTRAINT news_report_picture_type_ck CHECK (content_type IN ('image/png', 'image/jpeg', 'image/webp'))
);

-- THE PRIVATE SITEMAP'S CHANGE LOG (2026-12-01, PROPOSED;
-- migrations/20261201T1200_internal_sitemap_page.sql). One row per page: a
-- fingerprint of what it shows and of its code, and when each last changed.
-- Writer and reader: judge/internal_sitemap.py (record, removed).
CREATE TABLE IF NOT EXISTS internal_sitemap_page (
  path                text PRIMARY KEY,
  family              text NOT NULL,
  content_fingerprint text NOT NULL,
  code_fingerprint    text,
  recorded_at         timestamptz,
  first_listed_at     timestamptz NOT NULL DEFAULT now(),
  content_changed_at  timestamptz NOT NULL,
  code_changed_at     timestamptz,
  last_listed_at      timestamptz NOT NULL DEFAULT now()
);

-- THE UPDATES PAGE'S DECISIONS (2026-10-29, PROPOSED,
-- 20261029T1200_update_review.sql). An update is rebuilt from the registry on
-- every read and never stored; what a person decides about it is, by its key.
-- No row: shown, not reviewed yet. declined hides it from News headlines.
CREATE TABLE IF NOT EXISTS update_review (
  update_key   text PRIMARY KEY,
  kind         text NOT NULL,
  status       text NOT NULL,
  style        text,
  headline     text,
  detail       text,
  reviewed_by  text NOT NULL,
  reviewed_at  timestamptz NOT NULL DEFAULT now(),
  home_headline      text,
  home_detail        text,
  home_published_by  text,
  home_published_at  timestamptz,
  CONSTRAINT update_review_home_ck CHECK (
    (home_published_at IS NULL) = (home_headline IS NULL)
    AND (home_published_at IS NULL) = (home_published_by IS NULL)),
  CONSTRAINT update_review_status_ck CHECK (status IN ('pending', 'approved', 'declined')),
  CONSTRAINT update_review_kind_ck CHECK (
    kind IN ('launch', 'price_cut', 'price_rise', 'price_change', 'retiring', 'benchmark',
      'roundup'))
);

-- Every change to a decision, so it can be undone; `before` is the row as it
-- was (NULL: none). Undo puts it back and marks the change undone.
CREATE TABLE IF NOT EXISTS update_review_log (
  id           bigserial PRIMARY KEY,
  update_key   text NOT NULL,
  action       text NOT NULL,
  before       jsonb,
  after        jsonb,
  acted_by     text NOT NULL,
  acted_at     timestamptz NOT NULL DEFAULT now(),
  undone_by    text,
  undone_at    timestamptz,
  CONSTRAINT update_review_log_action_ck CHECK (
    action IN ('approve', 'decline', 'restore', 'style', 'edit', 'publish', 'unpublish')),
  CONSTRAINT update_review_log_undone_ck CHECK ((undone_by IS NULL) = (undone_at IS NULL))
);

CREATE INDEX IF NOT EXISTS update_review_log_key_idx ON update_review_log (update_key, id DESC);

CREATE INDEX IF NOT EXISTS update_review_home_idx ON update_review (home_published_at DESC)
  WHERE home_published_at IS NOT NULL;

-- OFFICIAL DEVELOPER SOURCES AND A VIDEO INDEX, for the Guides (2026-10-30,
-- PROPOSED; contract/official_sources.yaml; migrations/
-- 20261030T1500_official_sources.sql says what each column means).
-- WHO WRITES: collect/official/harvest.py. WHO READS: generate_sample_blogs.py's
-- guide packs (--guide-pack, phase B, 2026-10-30); which columns, in
-- contract/column_states.yaml.
-- Never evidence: no claim, quote or board entry is made from these rows.
CREATE TABLE IF NOT EXISTS official_doc (
  id                text PRIMARY KEY,
  repo_key          text NOT NULL,
  provider          text NOT NULL,
  doc_kind          text NOT NULL,
  path              text NOT NULL,
  format            text NOT NULL,
  blob_sha          text NOT NULL,
  size_bytes        integer NOT NULL,
  licence           text NOT NULL,
  html_url          text NOT NULL,
  title             text NOT NULL,
  title_source      text NOT NULL,
  raw_ref           text NOT NULL,
  text_ref          text,
  first_seen_at     timestamptz NOT NULL,
  changed_at        timestamptz NOT NULL,
  unlisted_at       timestamptz,
  pipeline_version  text NOT NULL,
  CONSTRAINT official_doc_path_uq UNIQUE (repo_key, path),
  CONSTRAINT official_doc_kind_ck CHECK (doc_kind IN ('cookbook', 'changelog', 'spec')),
  CONSTRAINT official_doc_provider_ck
    CHECK (provider IN ('openai', 'anthropic', 'google', 'mistral')),
  CONSTRAINT official_doc_title_source_ck CHECK (title_source IN ('h1', 'file_name')),
  CONSTRAINT official_doc_size_ck CHECK (size_bytes >= 0),
  CONSTRAINT official_doc_spec_has_no_text_ck CHECK (doc_kind <> 'spec' OR text_ref IS NULL)
);
CREATE INDEX IF NOT EXISTS official_doc_repo_idx ON official_doc (repo_key, doc_kind);

CREATE TABLE IF NOT EXISTS official_release (
  id                text PRIMARY KEY,
  repo_key          text NOT NULL,
  provider          text NOT NULL,
  tag               text NOT NULL,
  name              text,
  published_at      timestamptz,
  html_url          text NOT NULL,
  prerelease        boolean NOT NULL,
  raw_ref           text NOT NULL,
  first_seen_at     timestamptz NOT NULL,
  changed_at        timestamptz NOT NULL,
  pipeline_version  text NOT NULL,
  CONSTRAINT official_release_tag_uq UNIQUE (repo_key, tag),
  CONSTRAINT official_release_provider_ck
    CHECK (provider IN ('openai', 'anthropic', 'google', 'mistral'))
);
CREATE INDEX IF NOT EXISTS official_release_published_idx ON official_release (repo_key, published_at DESC);

CREATE TABLE IF NOT EXISTS video_ref (
  id                text PRIMARY KEY,
  path              text NOT NULL UNIQUE,
  blob_sha          text NOT NULL,
  event             text NOT NULL,
  event_year        integer NOT NULL,
  pyvideo_id        bigint,
  title             text NOT NULL,
  recorded          date,
  speakers          text[] NOT NULL DEFAULT '{}',
  description       text,
  video_urls        text[] NOT NULL DEFAULT '{}',
  video_hosts       text[] NOT NULL DEFAULT '{}',
  thumbnail_url     text,
  duration_seconds  integer,
  language          text,
  copyright_text    text,
  llm_terms         text[] NOT NULL DEFAULT '{}',
  raw_ref           text NOT NULL,
  first_seen_at     timestamptz NOT NULL,
  changed_at        timestamptz NOT NULL,
  unlisted_at       timestamptz,
  pipeline_version  text NOT NULL,
  CONSTRAINT video_ref_hosts_match_urls_ck
    CHECK (cardinality(video_urls) = cardinality(video_hosts)),
  CONSTRAINT video_ref_duration_ck CHECK (duration_seconds IS NULL OR duration_seconds >= 0)
);
CREATE INDEX IF NOT EXISTS video_ref_event_idx ON video_ref (event_year DESC, event);

CREATE TABLE IF NOT EXISTS official_fetch (
  run_id                 text NOT NULL,
  source_key             text NOT NULL,
  fetched_at             timestamptz NOT NULL,
  outcome                text NOT NULL,
  http_status            integer,
  detail                 text,
  files_listed           integer NOT NULL,
  files_unchanged        integer NOT NULL,
  files_fetched          integer NOT NULL,
  files_new              integer NOT NULL,
  files_changed          integer NOT NULL,
  files_deferred         integer NOT NULL,
  files_too_large        integer NOT NULL,
  files_failed           integer NOT NULL,
  files_unlisted         integer NOT NULL,
  talks_no_year          integer,
  talks_before_min_year  integer,
  talks_withheld         integer,
  talks_withdrawn        integer,
  releases_seen          integer,
  releases_new           integer,
  releases_changed       integer,
  api_calls              integer NOT NULL,
  rate_remaining         integer,
  PRIMARY KEY (run_id, source_key),
  CONSTRAINT official_fetch_outcome_ck CHECK (outcome IN
    ('ok', 'partial', 'licence_mismatch', 'rate_limited', 'http_error', 'error')),
  CONSTRAINT official_fetch_detail_ck CHECK ((outcome = 'ok') = (detail IS NULL))
);
CREATE INDEX IF NOT EXISTS official_fetch_source_idx ON official_fetch (source_key, fetched_at DESC);

-- ── unresolved_entry - board entries whose model is not in the registry yet ──
-- (2026-11-05, #602). Held, never shown: no page reads it. Filed onto the board
-- by scripts/attribute_unresolved_entries.py once the model is seated, with no
-- second model call. Writer: judge/pipeline.py. Column meanings in
-- migrations/20261105T1300_unresolved_entry.sql.
CREATE TABLE unresolved_entry (
  id                 text PRIMARY KEY,
  surface            text NOT NULL,
  document_id        text NOT NULL REFERENCES document(id),
  thread_context_id  text,
  section            text NOT NULL,
  slug               text NOT NULL,
  name               text NOT NULL,
  definition         text NOT NULL,
  unit               text,
  value_verbatim     text,
  basis              text,
  parent_proposed    text,
  axis_verbatim      text,
  subject_verbatim   text,
  polarity           text NOT NULL,
  quote              text NOT NULL,
  proposer_model     text NOT NULL,
  pipeline_version   text NOT NULL,
  created_at         timestamptz NOT NULL DEFAULT now(),
  attributed_at      timestamptz,
  attributed_to      text REFERENCES model_version(id),
  attributed_entry   text,
  -- model_ref.speaking, carried onto board_entry.speaking on attribution
  -- (20261112T0900_board_entry_speaking.sql). NULL = not recorded. LAST, where
  -- the migration's ADD COLUMN puts it (#626 review).
  speaking           text,
  CONSTRAINT unresolved_entry_section_ck
    CHECK (section IN ('best_for', 'capability', 'metric')),
  CONSTRAINT unresolved_entry_polarity_ck
    CHECK (polarity IN ('positive', 'negative', 'neutral')),
  CONSTRAINT unresolved_entry_attributed_ck
    CHECK ((attributed_at IS NULL) = (attributed_to IS NULL)),
  CONSTRAINT unresolved_entry_speaking_check CHECK (speaking IN (
                                    'own-experience',
                                    'vendor-about-own-product',
                                    'relayed-from-elsewhere'))
);

CREATE INDEX unresolved_entry_held_idx ON unresolved_entry (surface) WHERE attributed_at IS NULL;

-- ─────────────────────────────────────────────────────────────────────────
-- THE CONTENT WORKSPACE (Admin -> Content workspace, /admin/content; anooj,
-- 2026-11-19, 20261119T1200_content_workspace.sql). Not evidence: nothing on
-- the board reads a cw_* table, and no cw_* table references a board table.
-- ─────────────────────────────────────────────────────────────────────────

CREATE TABLE cw_platform (
    key               text PRIMARY KEY,
    name              text NOT NULL,
    sort_order        integer NOT NULL,
    formats           text[] NOT NULL,
    topic_kinds       text[] NOT NULL,
    video_creation    boolean NOT NULL,
    ai_writer_allowed boolean NOT NULL,
    researched        boolean NOT NULL,
    seeded_at         timestamptz NOT NULL DEFAULT now()
);

-- One philosophy point, research finding, rule or recommendation.
-- platform_key NULL: applies to every platform.
CREATE TABLE cw_note (
    id           bigserial PRIMARY KEY,
    platform_key text REFERENCES cw_platform (key),
    section      text NOT NULL
                 CHECK (section IN ('philosophy', 'research', 'rule', 'recommendation')),
    seed_key     text UNIQUE,
    topic        text,
    source       text NOT NULL,
    source_type  text,
    body         text NOT NULL CHECK (btrim(body) <> ''),
    -- Rules only: which coded check tests it, how a miss is shown, its
    -- parameters (limits) and the formats it applies to (NULL = all).
    check_id     text,
    severity     text CHECK (severity IN ('fail', 'warn', 'manual')),
    params       jsonb NOT NULL DEFAULT '{}'::jsonb,
    formats      text[],
    sort_order   integer NOT NULL DEFAULT 0,
    archived     boolean NOT NULL DEFAULT false,
    created_at   timestamptz NOT NULL DEFAULT now(),
    created_by   text,
    updated_at   timestamptz NOT NULL DEFAULT now(),
    updated_by   text,
    CONSTRAINT cw_note_rule_fields_ck CHECK (
        (section = 'rule' AND check_id IS NOT NULL AND severity IS NOT NULL)
        OR (section <> 'rule' AND check_id IS NULL AND severity IS NULL)
    )
);

CREATE INDEX cw_note_platform_idx ON cw_note (platform_key, section);

-- Every edit keeps what the note said before it.
CREATE TABLE cw_note_edit (
    id        bigserial PRIMARY KEY,
    note_id   bigint NOT NULL REFERENCES cw_note (id),
    before    jsonb NOT NULL,
    after     jsonb NOT NULL,
    edited_at timestamptz NOT NULL DEFAULT now(),
    edited_by text
);

CREATE TABLE cw_draft (
    id            bigserial PRIMARY KEY,
    platform_key  text NOT NULL REFERENCES cw_platform (key),
    format        text NOT NULL,
    topic_kind    text,
    title         text,
    body          text NOT NULL DEFAULT '',
    tags          text[] NOT NULL DEFAULT '{}',
    -- The suggestion the draft started from: its evidence and board links.
    suggestion    jsonb,
    -- A person says whether an AI drafted any of it. Only X and LinkedIn
    -- allow that; elsewhere the platform's rules decide what it means.
    ai_assisted   boolean NOT NULL DEFAULT false,
    status        text NOT NULL DEFAULT 'draft'
                  CHECK (status IN ('draft', 'ready', 'posted', 'dropped')),
    posted_url    text,
    posted_at     timestamptz,
    created_at    timestamptz NOT NULL DEFAULT now(),
    created_by    text,
    updated_at    timestamptz NOT NULL DEFAULT now(),
    updated_by    text,
    -- The first comment (LinkedIn) or reply (X) that goes with a post: where
    -- the link to the model page lives when the platform's rules keep links
    -- out of the post itself. Checked with the post for links, handles, quotes.
    first_comment text
);

CREATE INDEX cw_draft_platform_idx ON cw_draft (platform_key, status);

-- One run of the platform fit check over one version of a draft.
CREATE TABLE cw_check_run (
    id          bigserial PRIMARY KEY,
    draft_id    bigint NOT NULL REFERENCES cw_draft (id),
    ran_at      timestamptz NOT NULL DEFAULT now(),
    ran_by      text,
    content_sha text NOT NULL,
    results     jsonb NOT NULL,
    counts      jsonb NOT NULL
);

CREATE INDEX cw_check_run_draft_idx ON cw_check_run (draft_id, ran_at DESC);

-- The AI writer for platforms that allow one (cw_platform.ai_writer_allowed:
-- X and LinkedIn). One row per model call. The model PROPOSES text; code
-- checks it; a person chooses whether to use it and edits it. Spend lives
-- here, not in spend_ledger (CLAUDE.md rule 2, the writer's entry).
CREATE TABLE cw_writer_run (
    id            bigserial PRIMARY KEY,
    draft_id      bigint NOT NULL REFERENCES cw_draft (id),
    platform_key  text NOT NULL REFERENCES cw_platform (key),
    format        text NOT NULL,
    instructions  text,
    model_asked   text NOT NULL,
    model_served  text,
    input_tokens  integer,
    output_tokens integer,
    -- As OpenRouter reported it. NULL = not reported, never zero (rule 6).
    cost_usd      numeric(16, 10),
    -- proposed: passed the code checks. refused: failed them (reasons says
    -- which). failed: no usable answer (an error, a substituted model).
    state         text NOT NULL CHECK (state IN ('proposed', 'refused', 'failed')),
    reasons       jsonb NOT NULL DEFAULT '[]'::jsonb,
    proposal      jsonb,
    fit           jsonb,
    prompt_sha    text NOT NULL,
    requested_by  text,
    created_at    timestamptz NOT NULL DEFAULT now(),
    used_at       timestamptz,
    used_by       text,
    -- The draft's title and text before this proposal replaced them.
    replaced      jsonb
);

CREATE INDEX cw_writer_run_draft_idx ON cw_writer_run (draft_id, created_at DESC);
CREATE INDEX cw_writer_run_day_idx ON cw_writer_run (created_at);

-- What a posted draft did, as the platform's own analytics showed it. One row
-- per observation: a later reading is a new row, so the log keeps how a number
-- moved. A metric nobody recorded has no row and reads as "not recorded",
-- never as zero.
CREATE TABLE cw_result (
    id          bigserial PRIMARY KEY,
    draft_id    bigint NOT NULL REFERENCES cw_draft (id),
    metric      text NOT NULL,
    value       bigint NOT NULL CHECK (value >= 0),
    -- When the platform showed this number (it keeps changing after posting).
    observed_at timestamptz NOT NULL,
    -- Where the person read it ("LinkedIn post analytics", "YouTube Studio").
    source      text NOT NULL CHECK (btrim(source) <> ''),
    note        text,
    recorded_at timestamptz NOT NULL DEFAULT now(),
    recorded_by text
);

CREATE INDEX cw_result_draft_idx ON cw_result (draft_id, metric, observed_at DESC);

-- A person's tick (or untick) of a hand-checked rule on a draft. Append-only:
-- the latest row per (draft, rule) is the state. `content_sha` is what the
-- draft said when it was ticked, so a tick made before an edit shows as such
-- instead of silently vouching for text nobody re-read.
CREATE TABLE cw_tick (
    id          bigserial PRIMARY KEY,
    draft_id    bigint NOT NULL REFERENCES cw_draft (id),
    note_id     bigint NOT NULL REFERENCES cw_note (id),
    ticked      boolean NOT NULL,
    content_sha text NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    by_whom     text
);

CREATE INDEX cw_tick_draft_idx ON cw_tick (draft_id, note_id, at DESC);

-- A media file made for a draft (a carousel PDF, a card or chart image), made
-- outside the page and stored here so the page can show and download it.
-- Internal: like everything in the workspace, served only to a signed-in person.
CREATE TABLE cw_media (
    id           bigserial PRIMARY KEY,
    draft_id     bigint NOT NULL REFERENCES cw_draft (id),
    kind         text NOT NULL CHECK (kind IN ('carousel_pdf', 'card_png', 'chart_png',
                                                'cover_png', 'other')),
    filename     text NOT NULL,
    content_type text NOT NULL CHECK (content_type IN ('application/pdf', 'image/png')),
    data         bytea NOT NULL,
    size_bytes   integer NOT NULL,
    width        integer,
    height       integer,
    pages        integer,
    -- How it was made, e.g. "claude-code: field report generator".
    made_with    text NOT NULL CHECK (btrim(made_with) <> ''),
    -- The draft's content when the file was made (store.content_sha), so a
    -- file made before the text changed shows as out of date.
    content_sha  text NOT NULL,
    note         text,
    created_at   timestamptz NOT NULL DEFAULT now(),
    created_by   text
);

CREATE INDEX cw_media_draft_idx ON cw_media (draft_id, created_at DESC);
-- THE INDUSTRY AI AGENT (2026-11-20): a separate lane, data about AI in five
-- industries; written by scripts/run_industry_ai.py, read by
-- judge/industry_ai/view.py. Nothing in the evidence pipeline reads these.
-- See contract/migrations/20261120T1000_industry_ai.sql.
CREATE TABLE IF NOT EXISTS iai_run (
  id              text PRIMARY KEY,
  started_at      timestamptz NOT NULL,
  finished_at     timestamptz,
  -- harvest | relabel
  mode            text NOT NULL,
  -- running | ok | error
  status          text NOT NULL,
  domains         text[] NOT NULL,
  platforms       text[] NOT NULL,
  -- contract/industry_ai.yaml `pipeline_version` the run labelled with.
  pipeline_version text NOT NULL,
  -- Requests per platform, and RapidAPI quota as read from response headers.
  requests        jsonb NOT NULL DEFAULT '{}',
  quota           jsonb NOT NULL DEFAULT '{}',
  -- One entry per query: key, domain, platform, query, requests, items,
  -- status (ok | capped | error | skipped), detail.
  queries         jsonb NOT NULL DEFAULT '[]',
  -- The counts by stage, domain, type and platform after this run.
  counts          jsonb NOT NULL DEFAULT '{}',
  detail          text,
  -- The run's printed log (#769, 20261215T1600): counts, source names and notes, cut
  -- at run.log_max_chars. NULL = before this column, or no log kept.
  log             text,
  CONSTRAINT iai_run_mode_ck CHECK (mode IN ('harvest', 'relabel', 'kind_read')),
  CONSTRAINT iai_run_status_ck CHECK (status IN ('running', 'ok', 'error'))
);

CREATE TABLE IF NOT EXISTS iai_item (
  -- '<platform>:<external_id>'.
  id               text PRIMARY KEY,
  -- reddit | x | github | hackernews | devto | bluesky | feeds
  platform         text NOT NULL,
  external_id      text NOT NULL,
  url              text NOT NULL,
  title            text NOT NULL DEFAULT '',
  body             text NOT NULL DEFAULT '',
  -- When it was posted. NULL when the platform does not say (rule 6).
  created_at       timestamptz,
  -- The platform's own stable author id; never shown.
  author_id        text,
  -- The platform's declared language, where it declares one.
  lang             text,
  engagement       jsonb NOT NULL DEFAULT '{}',
  -- The article a post links to, when it links to one.
  link             text,
  -- The raw search page this item was read from (content-hash ref).
  discovery_ref    text,
  -- The domains whose queries found it, and the queries.
  domain_hints     text[] NOT NULL DEFAULT '{}',
  query_keys       text[] NOT NULL DEFAULT '{}',
  first_seen_at    timestamptz NOT NULL DEFAULT now(),
  last_seen_at     timestamptz NOT NULL DEFAULT now(),
  first_run_id     text REFERENCES iai_run(id),
  -- THE RULES' ANSWER, rewritten by every harvest and every `--relabel`.
  verdict          text NOT NULL,
  -- window | sieve | dedupe | filter, and why. NULL exactly when kept.
  drop_stage       text,
  drop_reason      text,
  flags            text[] NOT NULL DEFAULT '{}',
  -- Confirmed domains; EMPTY on a kept item means "domain unconfirmed".
  domains          text[] NOT NULL DEFAULT '{}',
  -- Within confirmed domains, the groups whose terms matched: '<domain>/<group>'.
  groups           text[] NOT NULL DEFAULT '{}',
  -- WHICH TERMS MATCHED, per domain: {"<domain>": {"terms": [...],
  -- "groups": {"<group>": [...]}}}. The value a workflow keyword's count is
  -- counted from (one post can count for several) - kept, not recomputed
  -- (#644 review, point 2). Written for every item the sieve passed. Since iai-17
  -- each domain also has "where": {"<term>": ["title"|"body"|"hashtag"|"media"...]},
  -- and the key "_ai_terms" holds {"where": ...} for the AI terms (never a domain).
  matched_terms    jsonb NOT NULL DEFAULT '{}',
  -- The AI terms the item named.
  ai_terms         text[] NOT NULL DEFAULT '{}',
  content_type     text,
  matched_pattern  text,
  stage_guess      text,
  canonical_of     text,
  share_count      integer NOT NULL DEFAULT 0,
  canonical_url    text,
  pipeline_version text NOT NULL,
  labelled_at      timestamptz NOT NULL DEFAULT now(),
  -- When text retention emptied title and body (contract/industry_ai.yaml
  -- `retention:`); NULL while the text is held. A cleared row is not re-labelled.
  text_cleared_at  timestamptz,
  -- What media the post carries, from the provider's own fields
  -- (collect/industry_ai/media.py; 20261125T1600_iai_item_media_kind.sql). NULL = not
  -- recorded, never 'none' (rule 6). A picture or video with too few words to judge is
  -- stored as drop_stage 'unread' (contract/industry_ai.yaml unread_media_max_chars).
  media_kind       text,
  CONSTRAINT iai_item_media_kind_ck
    CHECK (media_kind IS NULL OR media_kind IN ('none', 'image', 'gallery', 'video', 'link')),
  -- Words the provider sent WITH the post that are not the author's own - alt text, a
  -- quoted post, a Reddit crosspost's original - and which kinds they are
  -- (collect/industry_ai/media.py; 20261126T0900_iai_item_media_text.sql, #679 step
  -- 1). Matched for AI and industry terms, never shown as the author's words. NULL =
  -- none found or not read; '' = cleared by retention with title and body.
  media_text       text,
  media_text_from  text[],
  CONSTRAINT iai_item_media_text_from_ck
    CHECK (media_text_from IS NULL
           OR media_text_from <@ ARRAY['alt_text', 'quoted_post', 'crosspost_parent']::text[]),
  -- TEXT READ FROM A "NOT READABLE" POST'S FIRST PICTURE, shadow mode
  -- (collect/industry_ai/ocr.py; 20261126T1500_iai_item_picture_text.sql, #679 step 3;
  -- CLAUDE.md's fourth fetch exception, #683). Every word Tesseract returned, space
  -- separated, with each word's confidence (0-100) in the same order. NULL = not read;
  -- '' = cleared after retention.clear_text_after_days whatever the label. Decides no
  -- label: it sets the flags `picture_text_would_pass` / `picture_text_only_ai`.
  ocr_text         text,
  ocr_confidence   smallint[],
  -- NULL = not tried (rule 6); never read as "no text".
  ocr_status       text,
  CONSTRAINT iai_item_ocr_status_ck
    CHECK (ocr_status IS NULL
           OR ocr_status IN ('ok', 'no_text', 'failed', 'too_large', 'over_cap', 'refused')),
  -- THE SIGNALS A KEPT POST SHOWED WHEN LABELLED (iai-16, anooj 2026-12-07;
  -- 20261207T1200_iai_item_score_signals.sql): the show bar's and the "most useful
  -- first" order's (collect/industry_ai/score.py). The names, never the points (rule 3):
  -- judge/industry_ai/view.py sums the contract's points inside an ORDER BY. NULL = not
  -- scored (dropped, or labelled before iai-16); '{}' = scored, no signal.
  score_signals    text[],
  -- THE POST THIS ONE REPLIES TO (iai-17, 20261209T1200_iai_item_reply_to_flair.sql): the
  -- parent's item id from the provider's own field. NULL = not a reply, or not
  -- recorded (stored before iai-17); never "not a reply" (rule 6).
  reply_to         text,
  -- A REDDIT POST'S FLAIR as its subreddit set it (iai-17, same migration). '' = the
  -- listing reported no flair; NULL = not recorded.
  flair            text,
  -- Reddit's own `removed_by_category` (20261214T1000): the post was removed by its
  -- moderators, its author or Reddit. '' = Reddit reported it empty (not removed);
  -- NULL = not reported, or not Reddit.
  removed_by       text,
  -- How many X posts this one joins (#768, 20261215T1500): a thread's first post
  -- and the author's own replies under it, read from the timeline. 1 = on its own;
  -- NULL = not read from a timeline.
  thread_parts     integer,
  -- 'instagram' since 2026-11-25 (20261125T1200_iai_item_instagram.sql): the
  -- observer's Instagram arm.
  CONSTRAINT iai_item_platform_ck
    CHECK (platform IN ('reddit', 'x', 'github', 'hackernews', 'devto', 'bluesky', 'feeds',
                        'instagram')),
  CONSTRAINT iai_item_verdict_ck CHECK (verdict IN ('kept', 'dropped')),
  CONSTRAINT iai_item_drop_ck CHECK ((verdict = 'dropped') = (drop_reason IS NOT NULL)),
  CONSTRAINT iai_item_type_ck CHECK (content_type IS NULL OR content_type IN
    ('use_case', 'how_to', 'tool_or_product', 'research', 'news', 'discussion')),
  CONSTRAINT iai_item_stage_ck CHECK (stage_guess IS NULL OR stage_guess IN
    ('deployed', 'pilot', 'first_hand'))
);

CREATE INDEX IF NOT EXISTS iai_item_verdict_idx ON iai_item (verdict);
CREATE INDEX IF NOT EXISTS iai_item_domains_idx ON iai_item USING gin (domains);
-- Searched with `domain_hints @> ARRAY[...]` by a domain page's Filtered-out tab and
-- its "found" count (judge/industry_ai/view.py); without it each read all of
-- iai_item (2026-12-08). Migration 20261208T1200_iai_item_domain_hints_idx.sql.
CREATE INDEX IF NOT EXISTS iai_item_domain_hints_idx ON iai_item USING gin (domain_hints);
CREATE INDEX IF NOT EXISTS iai_item_created_idx ON iai_item (created_at);

-- A DELETED FILTERED-OUT POST, WITHOUT ITS TEXT (#720 review, Parvathi,
-- 2026-12-07): when `retention.delete_dropped` deletes a dropped row from
-- iai_item, this keeps what it was dropped for, and nothing anyone wrote. One row
-- per post, however often a search finds it again and a run deletes it again. It
-- keeps the population countable after the rows are gone (rules 4, 7): a
-- source's yield on AI Watch counts these with the stored rows. Written only by
-- collect/industry_ai/store.py `delete_dropped`, in the statement that deletes.
CREATE TABLE IF NOT EXISTS iai_dropped (
  id               text PRIMARY KEY,
  platform         text NOT NULL,
  url              text NOT NULL,
  query_keys       text[] NOT NULL DEFAULT '{}',
  -- When it was posted. NULL when the platform did not say (rule 6).
  created_at       timestamptz,
  drop_stage       text NOT NULL,
  drop_reason      text,
  -- keyword | watch | none: which agent found it (store.ARM_OF_ROW).
  arm              text NOT NULL,
  -- The rules version that dropped it.
  pipeline_version text NOT NULL,
  -- sha256 of title and body, so a post found again can be recognised as the
  -- same text without keeping the text. NULL when the text was already cleared.
  text_sha256      text,
  first_deleted_at timestamptz NOT NULL,
  last_deleted_at  timestamptz NOT NULL,
  times_deleted    integer NOT NULL DEFAULT 1
);

-- THE AI CODING ECOSYSTEM LANE (PROPOSED 2026-12-11): posts about how coding
-- agents are instructed and set up, kept with their line breaks. Written only by
-- scripts/run_coding_lane.py (collect/coding_lane/store.py); nothing in the
-- evidence pipeline reads it. Migration 20261211T1500_coding_lane.sql.
CREATE TABLE IF NOT EXISTS coding_run (
  id               text PRIMARY KEY,
  started_at       timestamptz NOT NULL,
  finished_at      timestamptz,
  -- running | ok | error
  status           text NOT NULL,
  -- contract/coding_lane.yaml topic key the run filed posts under.
  topic            text NOT NULL,
  platforms        text[] NOT NULL,
  pipeline_version text NOT NULL,
  -- Requests per platform, and provider quota as read from response headers.
  requests         jsonb NOT NULL DEFAULT '{}',
  quota            jsonb NOT NULL DEFAULT '{}',
  -- One entry per query: key, platform, query, requests, got, outside_window,
  -- not_filed, kept, status (ok | capped | rate_limited | error | skipped), detail.
  queries          jsonb NOT NULL DEFAULT '[]',
  detail           text,
  CONSTRAINT coding_run_status_ck CHECK (status IN ('running', 'ok', 'error'))
);

CREATE TABLE IF NOT EXISTS coding_item (
  -- '<platform>:<external_id>'.
  id               text PRIMARY KEY,
  -- reddit | x | hackernews | devto | github | bluesky | arxiv | feeds | forum
  platform         text NOT NULL,
  external_id      text NOT NULL,
  url              text NOT NULL,
  title            text NOT NULL DEFAULT '',
  -- THE POST'S TEXT WITH ITS LINE BREAKS, cut at run.body_max_chars (flag
  -- `body_cut`).
  body             text NOT NULL DEFAULT '',
  -- post | article (dev.to body_markdown) | description (dev.to, not fetched)
  body_source      text NOT NULL,
  -- When it was posted. NULL when the platform does not say (rule 6).
  created_at       timestamptz,
  -- The platform's own stable author id; never shown.
  author_id        text,
  engagement       jsonb NOT NULL DEFAULT '{}',
  -- The article or page a post links to.
  link             text,
  topic            text NOT NULL,
  query_keys       text[] NOT NULL DEFAULT '{}',
  -- body_cut | article_not_fetched | over_fetch_cap
  flags            text[] NOT NULL DEFAULT '{}',
  -- Coding platforms the post names (contract platforms, ambiguity checked).
  coding_platforms text[] NOT NULL DEFAULT '{}',
  -- The topic terms it carries: strong, and general terms that need a platform.
  strong_terms     text[] NOT NULL DEFAULT '{}',
  general_terms    text[] NOT NULL DEFAULT '{}',
  -- rules.SIGNALS that fired. Recorded, never weighted yet (rule 8).
  signals          text[] NOT NULL DEFAULT '{}',
  words            integer NOT NULL,
  pipeline_version text NOT NULL,
  first_seen_at    timestamptz NOT NULL DEFAULT now(),
  last_seen_at     timestamptz NOT NULL DEFAULT now(),
  first_run_id     text NOT NULL REFERENCES coding_run(id),
  last_run_id      text NOT NULL REFERENCES coding_run(id),
  CONSTRAINT coding_item_body_source_ck
    CHECK (body_source IN ('post', 'article', 'description'))
);

CREATE INDEX IF NOT EXISTS coding_item_created_idx ON coding_item (created_at);
CREATE INDEX IF NOT EXISTS coding_item_topic_idx ON coding_item (topic);

-- EACH WATCHED X ACCOUNT'S USER ID (#768, 20261215T1500): looked up once from its
-- handle (lower-cased) and kept, so the timeline is read with no lookup. Written by
-- collect/industry_ai/store.py `save_x_accounts`, read by `x_accounts`.
CREATE TABLE IF NOT EXISTS iai_x_account (
  handle        text PRIMARY KEY,
  user_id       text NOT NULL,
  screen_name   text,
  looked_up_at  timestamptz NOT NULL DEFAULT now()
);

-- STAGE 7, SHADOW (iai-17, 2026-12-09): a decision model's answer to "what kind of
-- post is this?" for a kept AI Watch post (judge/industry_ai/kind_read.py; contract
-- industry_ai.yaml `kind_read`). One row per post: an answered post is never asked
-- again; any other state is asked again on a later run. NOTHING DEPENDS ON IT but
-- the measurement (scripts/measure_iai_kind_read.py). Written by judge/, never read
-- back by collect/.
CREATE TABLE IF NOT EXISTS iai_kind_read (
  item_id          text PRIMARY KEY REFERENCES iai_item(id) ON DELETE CASCADE,
  -- answered | refusal | invalid | failed | over_cap | over_budget
  state            text NOT NULL,
  -- A key of `kind_read.kinds`; NULL unless answered (rule 6).
  kind             text,
  -- The model's confidence in `kind`, 0..1, as it reported it; NULL when it did not.
  -- double precision: as `real`, 0.9 read back as 0.8999999762 and missed the 0.9 floor.
  confidence       double precision,
  -- The model OpenRouter says served the call; NULL when no call was made.
  model            text,
  -- Why it is not answered (an HTTP status, a refusal, an off-list key), cut short.
  detail           text,
  -- Code's content_type when it was asked, so the two can be compared later.
  code_type        text,
  pipeline_version text NOT NULL,
  run_id           text,
  read_at          timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT iai_kind_read_state_ck CHECK (state IN
    ('answered', 'refusal', 'invalid', 'failed', 'over_cap', 'over_budget', 'stopped')),
  CONSTRAINT iai_kind_read_kind_ck CHECK ((state = 'answered') = (kind IS NOT NULL))
);

-- THE YOUTUBE LANE'S APPROVED VIDEO ARTICLES, COPIED FOR BLOGS -> VIDEOS
-- (PROPOSED 2026-12-14, #749; migration 20261214T1500_yt_video_article.sql says
-- what each column holds). Written only by scripts/sync_yt_video_articles.py, run
-- by a person on the lane's machine; read by judge/video_articles.py.
CREATE TABLE IF NOT EXISTS yt_video_article (
    article_id          integer PRIMARY KEY,
    yt_video_id         text NOT NULL CHECK (yt_video_id ~ '^[A-Za-z0-9_-]{11}$'),
    title               text NOT NULL CHECK (title <> ''),
    summary             text,
    body                text NOT NULL CHECK (body <> ''),
    key_takeaways       jsonb NOT NULL CHECK (jsonb_typeof(key_takeaways) = 'array'),
    tags                jsonb NOT NULL CHECK (jsonb_typeof(tags) = 'array'),
    categories          jsonb CHECK (categories IS NULL OR jsonb_typeof(categories) = 'array'),
    topics              jsonb NOT NULL CHECK (jsonb_typeof(topics) = 'array'),
    channel_name        text,
    yt_channel_id       text CHECK (yt_channel_id IS NULL OR yt_channel_id ~ '^[A-Za-z0-9_-]+$'),
    thumbnail_url       text,
    video_published_at  timestamptz,
    lane_updated_at     timestamptz NOT NULL,
    first_published_at  timestamptz NOT NULL DEFAULT now(),
    synced_at           timestamptz NOT NULL DEFAULT now(),
    withdrawn_at        timestamptz,
    withdrawn_reason    text CHECK (withdrawn_reason IN ('lane', 'superseded', 'not_eligible', 'person')),
    withdrawn_note      text,
    -- The lane selection's reading of the video (migration 20261217T1500); NULL
    -- when it gave none: unknown, never "other".
    video_format        text CONSTRAINT yt_video_article_format_ck
                        CHECK (video_format IS NULL
                               OR video_format IN ('podcast', 'interview', 'educational', 'other')),
    -- Whether the lane's importance score reaches home_first.scored_high in
    -- contract/video_articles.yaml (migration 20261222T1600); NULL when the lane
    -- has no score: unknown, never low. The score itself is never stored here.
    scored_high         boolean,
    CHECK ((withdrawn_at IS NULL) = (withdrawn_reason IS NULL)),
    CHECK ((withdrawn_reason IS NOT DISTINCT FROM 'person') = (btrim(coalesce(withdrawn_note, '')) <> ''))
);

CREATE INDEX IF NOT EXISTS yt_video_article_shown
    ON yt_video_article (video_published_at DESC NULLS LAST)
    WHERE withdrawn_at IS NULL;

-- A Kite Pulse slot skipped, on the record (migration 20261214T1600, #752).
CREATE TABLE IF NOT EXISTS kite_pulse_skip (
  id         bigserial PRIMARY KEY,
  -- The content section, as contract/kite_pulse_mix.yaml `sections` names it.
  section    text NOT NULL,
  -- When the skip was recorded; it takes its place in the section's sequence here.
  at         timestamptz NOT NULL DEFAULT clock_timestamp(),
  -- Why no real problem from the sources fitted. Never empty.
  reason     text NOT NULL,
  -- Who skipped (the writer or the person running it).
  skipped_by text NOT NULL,
  CONSTRAINT kite_pulse_skip_section_ck
    CHECK (section IN ('blogs', 'industry_blogs', 'news_reports')),
  CONSTRAINT kite_pulse_skip_reason_ck CHECK (length(btrim(reason)) > 0),
  CONSTRAINT kite_pulse_skip_skipped_by_ck CHECK (length(btrim(skipped_by)) > 0)
);

CREATE INDEX IF NOT EXISTS kite_pulse_skip_section_at_idx ON kite_pulse_skip (section, at);

-- THE YOUTUBE LANE'S ADMIN, COPIED FOR THE DEPLOYED ADMIN (PROPOSED 2026-12-14,
-- feat/lane-admin-on-board; migration 20261214T1800_lane_admin_copy.sql says what
-- each column holds). One row per admin section, replaced on every copy. Written
-- only by scripts/sync_lane_admin.py on the lane's machine; read by
-- judge/lane_admin_copy.py for /admin/lane/*.
CREATE TABLE IF NOT EXISTS lane_admin_copy (
    section    text PRIMARY KEY CHECK (section IN ('overview', 'videos', 'channels',
                                                  'trust_list', 'articles', 'browser',
                                                  'feeds', 'feed_posts', 'feed_accounts')),
    payload    jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    read_at    timestamptz NOT NULL,
    copied_at  timestamptz NOT NULL DEFAULT now()
);

-- APPROVING THE LANE'S ARTICLES FROM THE DEPLOYED ADMIN (PROPOSED 2026-12-15,
-- feat/lane-article-approvals; migration 20261215T1200_lane_article_decision.sql
-- says what each column holds). A person's Approve / Reject, written by
-- POST /admin/lane/articles/{id}/decide (judge/lane_admin_copy.py decide); the
-- lane's machine applies open rows at its next copy (scripts/sync_lane_admin.py)
-- and records the outcome. At most one open row an article.
CREATE TABLE IF NOT EXISTS lane_article_decision (
    decision_id     bigserial PRIMARY KEY,
    article_id      integer NOT NULL CHECK (article_id > 0),
    decision        text NOT NULL CHECK (decision IN ('approve', 'reject')),
    decided_by      text NOT NULL CHECK (length(btrim(decided_by)) > 0),
    note            text,
    decided_at      timestamptz NOT NULL DEFAULT now(),
    applied_at      timestamptz,
    applied_status  text,
    apply_error     text,
    CHECK (applied_at IS NOT NULL OR (applied_status IS NULL AND apply_error IS NULL)),
    CHECK (applied_at IS NULL OR applied_status IS NOT NULL OR apply_error IS NOT NULL)
);

CREATE UNIQUE INDEX IF NOT EXISTS lane_article_decision_open_uq
    ON lane_article_decision (article_id) WHERE applied_at IS NULL;

CREATE INDEX IF NOT EXISTS lane_article_decision_article_idx
    ON lane_article_decision (article_id, decided_at DESC);

-- A PERSON'S DECISIONS ON THE BROWSER SOURCES (PROPOSED 2026-12-15,
-- feat/browser-sources-admin; migration 20261215T1600_lane_decision.sql says what
-- each column holds). Every kind but an article's Approve / Reject, one kind at a
-- time as each is built (post_verdict and account today). Written by POST
-- /admin/lane/decisions (judge/lane_admin_copy.py decide_item); the lane's machine
-- applies open rows at its next copy (scripts/sync_lane_admin.py) and records the
-- outcome. At most one open row an item.
CREATE TABLE IF NOT EXISTS lane_decision (
    decision_id     bigserial PRIMARY KEY,
    kind            text NOT NULL CHECK (kind IN ('post_verdict', 'account')),
    platform        text NOT NULL
                    CHECK (platform IN ('x', 'reddit', 'github', 'dailydev', 'substack', 'medium')),
    target          text NOT NULL CHECK (length(btrim(target)) > 0),
    decision        text NOT NULL,
    decided_by      text NOT NULL CHECK (length(btrim(decided_by)) > 0),
    note            text,
    decided_at      timestamptz NOT NULL DEFAULT now(),
    applied_at      timestamptz,
    applied_status  text,
    apply_error     text,
    CHECK (kind <> 'post_verdict' OR decision IN ('useful', 'not_useful')),
    CHECK (kind <> 'post_verdict' OR position('|' IN target) > 1),
    CHECK (kind <> 'account' OR decision IN ('follow', 'unfollow')),
    CHECK (kind <> 'account' OR position('|' IN target) = 0),
    CHECK (applied_at IS NOT NULL OR (applied_status IS NULL AND apply_error IS NULL)),
    CHECK (applied_at IS NULL OR applied_status IS NOT NULL OR apply_error IS NOT NULL)
);

CREATE UNIQUE INDEX IF NOT EXISTS lane_decision_open_uq
    ON lane_decision (kind, platform, target) WHERE applied_at IS NULL;

CREATE INDEX IF NOT EXISTS lane_decision_target_idx
    ON lane_decision (kind, platform, target, decided_at DESC);

-- A PERSON'S DECISION TO TRUST A YOUTUBE CHANNEL, OR TAKE TRUST AWAY (PROPOSED
-- 2026-12-16, feat/channel-trust-suggestions; migration
-- 20261216T0900_lane_trust_decision.sql says what each column holds). To do
-- suggests it from the channel's approved and rejected articles
-- (contract/lane_trust.yaml, judge/lane_trust.py); POST /admin/lane/trust stores the
-- answer; the lane's machine applies trust / untrust at its next copy
-- (scripts/sync_lane_admin.py, through youtube_lane/port/channel_trust.py). A keep
-- ("Not now") is closed when stored. At most one open row a channel.
CREATE TABLE IF NOT EXISTS lane_trust_decision (
    decision_id     bigserial PRIMARY KEY,
    platform        text NOT NULL
                    CONSTRAINT lane_trust_decision_platform_check CHECK (platform IN ('youtube')),
    target          text NOT NULL
                    CONSTRAINT lane_trust_decision_target_check CHECK (length(btrim(target)) > 0),
    decision        text NOT NULL
                    CONSTRAINT lane_trust_decision_decision_check
                    CHECK (decision IN ('trust', 'untrust', 'keep')),
    approved        integer NOT NULL
                    CONSTRAINT lane_trust_decision_approved_check CHECK (approved >= 0),
    rejected        integer NOT NULL
                    CONSTRAINT lane_trust_decision_rejected_check CHECK (rejected >= 0),
    tag_before      text NOT NULL
                    CONSTRAINT lane_trust_decision_tag_before_check
                    CHECK (length(btrim(tag_before)) > 0),
    decided_by      text NOT NULL
                    CONSTRAINT lane_trust_decision_decided_by_check
                    CHECK (length(btrim(decided_by)) > 0),
    note            text,
    decided_at      timestamptz NOT NULL DEFAULT now(),
    applied_at      timestamptz,
    applied_status  text,
    apply_error     text,
    CONSTRAINT lane_trust_decision_keep_check
        CHECK (decision <> 'keep' OR (applied_at IS NOT NULL AND applied_status = 'kept')),
    CONSTRAINT lane_trust_decision_open_check
        CHECK (applied_at IS NOT NULL OR (applied_status IS NULL AND apply_error IS NULL)),
    CONSTRAINT lane_trust_decision_closed_check
        CHECK (applied_at IS NULL OR applied_status IS NOT NULL OR apply_error IS NOT NULL)
);

CREATE UNIQUE INDEX IF NOT EXISTS lane_trust_decision_open_uq
    ON lane_trust_decision (platform, target) WHERE applied_at IS NULL;

CREATE INDEX IF NOT EXISTS lane_trust_decision_target_idx
    ON lane_trust_decision (platform, target, decided_at DESC);

-- ACCOUNT DISCOVERY (PROPOSED, 20261216T1100_iai_account_discovery.sql): keyword
-- searches find accounts that post their own use of AI in an industry; no post is stored.
-- One row per discovery run: what it asked, what it spent and what each step counted.
CREATE TABLE IF NOT EXISTS iai_discovery_run (
  id               text PRIMARY KEY,
  started_at       timestamptz NOT NULL DEFAULT now(),
  finished_at      timestamptz,
  -- running | finished | failed
  status           text NOT NULL,
  -- run | dry_run (a dry run makes requests and writes no account)
  mode             text NOT NULL,
  pipeline_version text NOT NULL,
  -- A hash of the name of the machine that ran it, never the name.
  machine          text NOT NULL,
  -- Requests per arm (x, x_voice, bluesky, bluesky_voice, x_lookup, bluesky_lookup...).
  requests         jsonb NOT NULL DEFAULT '{}'::jsonb,
  -- Each query: key, arm, domain, status, requests, items, detail. A query's next
  -- window starts at the last FINISHED run in which its status was ok.
  queries          jsonb NOT NULL DEFAULT '[]'::jsonb,
  -- Counts by step and reason.
  counts           jsonb NOT NULL DEFAULT '{}'::jsonb,
  -- Notes, the X quota, the log file's name, an error when it failed.
  detail           jsonb NOT NULL DEFAULT '{}'::jsonb,
  CONSTRAINT iai_discovery_run_status_ck CHECK (status IN ('running', 'finished', 'failed')),
  CONSTRAINT iai_discovery_run_mode_ck CHECK (mode IN ('run', 'dry_run'))
);
CREATE INDEX IF NOT EXISTS iai_discovery_run_started_idx ON iai_discovery_run (started_at);

-- One row per account a search found that was not junk on sight. No post is stored.
CREATE TABLE IF NOT EXISTS iai_candidate (
  platform        text NOT NULL,
  -- The provider's permanent id: X rest_id, Bluesky DID. Never the handle.
  account_id      text NOT NULL,
  handle          text,
  -- queued (waiting for its lookup or its rating) | to_review (the model rated it at
  -- or over judge.keep_min_rating) | verified | rejected (a person) | set_aside
  status          text NOT NULL DEFAULT 'queued',
  -- Its main industry and who said so: the model's listed posts, or a person.
  industry        text,
  industry_from   text,
  on_list         text NOT NULL DEFAULT 'industry',
  -- The model's listed application posts counted by industry: {"healthcare": 3}.
  industries      jsonb NOT NULL DEFAULT '{}'::jsonb,
  -- The industries of the searches that found it: a GUESS, never evidence.
  guessed         text[] NOT NULL DEFAULT '{}',
  -- Labels shown to the person (news_account, follow_farm, emerging...): never a drop.
  labels          text[] NOT NULL DEFAULT '{}',
  -- How search found it: {"first_person": bool, "queries": [keys], "posts": n}.
  found           jsonb NOT NULL DEFAULT '{}'::jsonb,
  -- The lookup's counts, "also mentions" by industry, the facts told to the model
  -- and the public profile (bio cut to 500 characters). NULL until looked up.
  counts          jsonb,
  -- Failed lookups in a row, and model calls made that gave no valid answer.
  lookup_failures integer NOT NULL DEFAULT 0,
  asks            integer NOT NULL DEFAULT 0,
  first_seen_run  text NOT NULL,
  first_seen_at   timestamptz NOT NULL DEFAULT now(),
  last_seen_run   text NOT NULL,
  last_seen_at    timestamptz NOT NULL DEFAULT now(),
  looked_up_at    timestamptz,
  lookup_run      text,
  -- A hash of the name of the machine that wrote the row, never the name.
  machine         text NOT NULL,
  PRIMARY KEY (platform, account_id),
  CONSTRAINT iai_candidate_platform_ck CHECK (platform IN ('x', 'bluesky')),
  CONSTRAINT iai_candidate_status_ck CHECK (status IN
    ('queued', 'to_review', 'verified', 'rejected', 'set_aside')),
  CONSTRAINT iai_candidate_industry_from_ck CHECK (industry_from IS NULL OR industry_from IN
    ('model', 'person')),
  -- Which list it is on (2026-12-18): an industry list, rated by the model; or the AI
  -- experts list, put on To review by code alone (enough.ai_experts) with no rating.
  CONSTRAINT iai_candidate_on_list_ck CHECK (on_list IN ('industry', 'ai_experts'))
);
CREATE INDEX IF NOT EXISTS iai_candidate_status_idx ON iai_candidate (status);

-- One row per account set aside, with the step, the reasons and the counts they were
-- read from. `final`: never looked at again (junk, a second low rating). Otherwise
-- `recheck_after` says when a search finding it again may queue it once more.
CREATE TABLE IF NOT EXISTS iai_set_aside (
  platform      text NOT NULL,
  account_id    text NOT NULL,
  handle        text,
  -- search (junk seen in the search results) | lookup (failed too often) | junk |
  -- enough (too few posts, no industry post) | model (rated under the keep rating)
  step          text NOT NULL,
  reasons       text[] NOT NULL,
  -- Cut down to '{}' after retention.set_aside_days; the row itself stays.
  counts        jsonb NOT NULL DEFAULT '{}'::jsonb,
  run_id        text NOT NULL,
  set_aside_at  timestamptz NOT NULL DEFAULT now(),
  final         boolean NOT NULL,
  recheck_after timestamptz,
  -- Drawn for that run's audit list (rule 8): a person looks at it.
  audit         boolean NOT NULL DEFAULT false,
  PRIMARY KEY (platform, account_id),
  CONSTRAINT iai_set_aside_platform_ck CHECK (platform IN ('x', 'bluesky')),
  CONSTRAINT iai_set_aside_step_ck CHECK (step IN ('search', 'lookup', 'junk', 'enough', 'model')),
  CONSTRAINT iai_set_aside_reasons_ck CHECK (cardinality(reasons) > 0),
  CONSTRAINT iai_set_aside_recheck_ck CHECK (final OR recheck_after IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS iai_set_aside_run_idx ON iai_set_aside (run_id, step);

-- The account model's answer, one row per account and run. An invalid, refused or
-- failed call is a row too, with why; it says nothing about the account.
CREATE TABLE IF NOT EXISTS iai_discovery_rating (
  platform    text NOT NULL,
  account_id  text NOT NULL,
  run_id      text NOT NULL,
  -- answered | invalid | refused | failed
  state       text NOT NULL,
  rating      integer,
  category    text,
  -- The posts it listed as substantive: [{"n": 2, "kind": "own_use", "industry": "legal"}].
  listed      jsonb NOT NULL DEFAULT '[]'::jsonb,
  -- Taken by CODE from the first listed posts: [{"text", "url", "industry"}], the
  -- text cut to judge.evidence_chars. The only post text discovery stores.
  evidence    jsonb NOT NULL DEFAULT '[]'::jsonb,
  -- What it was sent: {"ai": n, "sample": n, "ids": [post ids in number order]}.
  posts_sent  jsonb NOT NULL DEFAULT '{}'::jsonb,
  reason      text,
  model       text,
  usd         numeric,
  detail      text,
  -- The model's main industry for the account: a board industry, or general_ai
  -- (disc-6). Beside code's count it traces the industry keyword -> code -> model.
  main_industry  text,
  -- Whether the model says its posts read as generated rather than written from
  -- experience (disc-6). A label for the person; it moves nothing.
  reads_generated  boolean,
  rated_at    timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (platform, account_id, run_id),
  CONSTRAINT iai_discovery_rating_state_ck CHECK (state IN
    ('answered', 'invalid', 'refused', 'failed')),
  CONSTRAINT iai_discovery_rating_rating_ck CHECK (rating IS NULL OR rating BETWEEN 1 AND 5),
  CONSTRAINT iai_discovery_rating_answered_ck CHECK (state <> 'answered' OR rating IS NOT NULL)
);

-- A person's decision on an account: verified or rejected from "To review", or what
-- they said of an audit draw (audit_keep: they would keep it; audit_agree: rightly
-- set aside). Append-only; the newest row per account is the one in force.
CREATE TABLE IF NOT EXISTS iai_decision (
  id          bigserial PRIMARY KEY,
  platform    text NOT NULL,
  account_id  text NOT NULL,
  decision    text NOT NULL,
  -- The industry the person filed it under, when they changed it.
  industry    text,
  reason      text,
  decided_by  text NOT NULL,
  decided_at  timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT iai_decision_decision_ck CHECK (decision IN
    ('verified', 'rejected', 'audit_keep', 'audit_agree')),
  CONSTRAINT iai_decision_reason_ck CHECK
    (decision <> 'rejected' OR btrim(coalesce(reason, '')) <> '')
);
CREATE INDEX IF NOT EXISTS iai_decision_acct_idx
  ON iai_decision (platform, account_id, decided_at DESC);

-- REDDIT COMMUNITY DISCOVERY (comm-2, Parvathi 2026-12-18): one row per subreddit the
-- run's Reddit searches found or the industries' config lists. Evidence only: post
-- ids, hashed author ids and days per industry, never post text or a username.
CREATE TABLE IF NOT EXISTS iai_community (
  platform        text NOT NULL DEFAULT 'reddit',
  -- Lower case, without "r/".
  name            text NOT NULL,
  -- candidate (found, not read yet) | to_review | set_aside | verified | rejected
  status          text NOT NULL DEFAULT 'candidate',
  -- On To review: industry | general_ai
  on_list         text,
  industry        text,
  reasons         text[] NOT NULL DEFAULT '{}',
  -- {"search": {"keywords": [...], "found_for": {industry: industry|ai_pair}},
  --  "ai": [[post id, author hash, day]...], "industries": {industry: [...]}},
  --  added to over runs; the post lists from listings, capped per list.
  found           jsonb NOT NULL DEFAULT '{}'::jsonb,
  -- {"meta": its search fields, "tier", "tier_industry", "labels", "step":
  --  search|r2|listing, "evidence": {...}, "listing": {...}} (comm-3).
  counts          jsonb NOT NULL DEFAULT '{}'::jsonb,
  -- Unused since comm-3 (no seed list); kept false.
  seeded          boolean NOT NULL DEFAULT false,
  first_seen_run  text NOT NULL,
  first_seen_at   timestamptz NOT NULL DEFAULT now(),
  last_seen_run   text NOT NULL,
  last_seen_at    timestamptz NOT NULL DEFAULT now(),
  checked_run     text,
  checked_at      timestamptz,
  PRIMARY KEY (platform, name),
  CONSTRAINT iai_community_platform_ck CHECK (platform IN ('reddit')),
  CONSTRAINT iai_community_name_ck CHECK (name = lower(name) AND name !~ '^r/'),
  CONSTRAINT iai_community_status_ck CHECK (status IN
    ('candidate', 'to_review', 'set_aside', 'verified', 'rejected')),
  CONSTRAINT iai_community_list_ck CHECK (on_list IS NULL OR on_list IN ('industry', 'likely')),
  CONSTRAINT iai_community_review_ck CHECK (status <> 'to_review' OR on_list IS NOT NULL),
  CONSTRAINT iai_community_aside_ck CHECK (status <> 'set_aside' OR cardinality(reasons) > 0)
);
CREATE INDEX IF NOT EXISTS iai_community_status_idx ON iai_community (status, checked_at);

-- migration 20261223T1200_iai_community_decision.sql (PROPOSED, feat/iai-account-discovery).
-- REDDIT COMMUNITY DISCOVERY: A PERSON'S DECISION (Parvathi, 2026-12-23; for Anooj's
-- review with the account discovery PR). A person verifies or rejects a community on
-- To review, as they do an account (iai_decision), or (2026-12-24) records what they
-- read of a set-aside on the audit list: audit_keep (a genuine community) or
-- audit_agree (rightly set aside), which moves nothing. Append-only; the newest
-- verify or reject per community is the one in force, and iai_community.status
-- carries it. Discovery only: a verified community is added to no list.
CREATE TABLE IF NOT EXISTS iai_community_decision (
  id          bigserial PRIMARY KEY,
  platform    text NOT NULL,
  name        text NOT NULL,
  decision    text NOT NULL,
  -- The industry the person filed it under.
  industry    text,
  reason      text,
  decided_by  text NOT NULL,
  decided_at  timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT iai_community_decision_ck CHECK (decision IN
    ('verified', 'rejected', 'audit_keep', 'audit_agree')),
  CONSTRAINT iai_community_decision_reason_ck CHECK
    (decision <> 'rejected' OR btrim(coalesce(reason, '')) <> ''),
  CONSTRAINT iai_community_decision_community_fk FOREIGN KEY (platform, name)
    REFERENCES iai_community (platform, name)
);
CREATE INDEX IF NOT EXISTS iai_community_decision_idx
  ON iai_community_decision (platform, name, decided_at DESC);

-- THE LATEST DISCUSSIONS PAGE (PROPOSED 2026-12-21, feat/public-discussions;
-- migration 20261221T1600_feed_discussion.sql says what each column holds).
-- Candidates written by scripts/sync_lane_admin.py on the feeds' machine; picks,
-- strikes and withdrawals by the board's Admin (judge/feed_discussions.py).
-- daily.dev joined with migration 20261221T1900_feed_discussion_dailydev.sql
-- (PROPOSED 2026-12-21, feat/discussions-dailydev): its platform, its time
-- source, and a picked row whose author daily.dev did not name.
CREATE TABLE IF NOT EXISTS feed_discussion (
    platform            text NOT NULL CHECK (platform IN ('x', 'reddit', 'substack', 'github', 'dailydev')),
    post_id             text NOT NULL CHECK (btrim(post_id) <> ''),
    url                 text NOT NULL CHECK (url LIKE 'https://%'),
    posted_at           timestamptz,
    posted_at_from      text CHECK (posted_at_from IN ('x_post_id', 'feed_record', 'rss', 'github_api', 'dailydev_api')),
    session_id          text NOT NULL,
    selected_at         timestamptz NOT NULL,
    importance          double precision,
    official_title      text,
    official_author     text,
    official_source_name text,
    official_fetched_at timestamptz,
    -- daily.dev only: the original article's link, shown beside "via daily.dev"
    -- (its terms, 18.3(vi)); migration 20261221T1900
    official_source_url text CHECK (official_source_url IS NULL OR official_source_url LIKE 'https://%'),
    candidate_reason    text,
    candidate_excerpt   text CHECK (char_length(candidate_excerpt) <= 280),
    state               text NOT NULL CHECK (state IN ('candidate', 'picked', 'struck',
                                                       'withdrawn', 'no_official_source')),
    no_source_reason    text,
    decided_by          text,
    decided_at          timestamptz,
    note                text,
    written_at          timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (platform, post_id),
    CHECK ((posted_at IS NULL) = (posted_at_from IS NULL)),
    CHECK ((state = 'no_official_source') = (no_source_reason IS NOT NULL)),
    -- nothing reaches the page without its time and, for Substack and GitHub,
    -- all of its official fields; for daily.dev all but the author, which
    -- daily.dev often does not name (rule 12: no fallback that succeeds on the
    -- wrong input), plus the original article's link; or, past the page's
    -- window, all four blanked together (daily.dev's terms: no standing copy)
    CHECK (state <> 'picked' OR (
        posted_at IS NOT NULL
        AND (platform IN ('x', 'reddit')
             OR (platform = 'dailydev' AND official_fetched_at IS NOT NULL
                 AND ((official_title IS NOT NULL AND official_source_name IS NOT NULL
                       AND official_source_url IS NOT NULL)
                      OR (official_title IS NULL AND official_author IS NULL
                          AND official_source_name IS NULL AND official_source_url IS NULL)))
             OR (official_title IS NOT NULL AND official_author IS NOT NULL
                 AND official_source_name IS NOT NULL AND official_fetched_at IS NOT NULL)))),
    CHECK (state IN ('candidate', 'no_official_source') OR decided_at IS NOT NULL),
    CHECK (state <> 'withdrawn' OR btrim(coalesce(note, '')) <> '')
);

CREATE INDEX IF NOT EXISTS feed_discussion_state_posted
    ON feed_discussion (state, posted_at DESC);

CREATE TABLE IF NOT EXISTS feed_discussion_session (
    session_id      text PRIMARY KEY,
    platform        text NOT NULL CHECK (platform IN ('x', 'reddit', 'substack', 'github', 'dailydev')),
    started_at      timestamptz NOT NULL,
    outcome         text NOT NULL,
    posts_read      integer NOT NULL CHECK (posts_read >= 0),
    posts_selected  integer NOT NULL CHECK (posts_selected >= 0 AND posts_selected <= posts_read),
    written_at      timestamptz NOT NULL DEFAULT now()
);
