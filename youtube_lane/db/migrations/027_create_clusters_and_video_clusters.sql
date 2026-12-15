-- 027_create_clusters_and_video_clusters.sql
-- Adds:
--   1) clusters: predefined cluster catalog (unique by lower(name))
--   2) video_clusters: mapping from video to cluster with unique (cluster_id, yt_video_id)

BEGIN;

-- 1) Predefined clusters catalog
CREATE TABLE IF NOT EXISTS clusters (
    id SERIAL PRIMARY KEY,
    name TEXT NOT NULL,
    slug TEXT,
    description TEXT,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Unique name case-insensitive
CREATE UNIQUE INDEX IF NOT EXISTS uniq_clusters_name_ci
    ON clusters (LOWER(name));

-- Optional unique slug (case-insensitive) when provided
CREATE UNIQUE INDEX IF NOT EXISTS uniq_clusters_slug_ci
    ON clusters (LOWER(slug))
    WHERE slug IS NOT NULL AND slug <> '';

-- Seed predefined categories (idempotent)
INSERT INTO clusters (name, slug, description, is_active)
SELECT 'AI Coding Tools', 'ai-coding-tools', 'Tools and workflows for coding with AI (assistants, IDEs, copilots).', TRUE
WHERE NOT EXISTS (SELECT 1 FROM clusters WHERE LOWER(name) = LOWER('AI Coding Tools'));

INSERT INTO clusters (name, slug, description, is_active)
SELECT 'LLM Research', 'llm-research', 'Papers, benchmarks, architectures, and ablations for large language models.', TRUE
WHERE NOT EXISTS (SELECT 1 FROM clusters WHERE LOWER(name) = LOWER('LLM Research'));

INSERT INTO clusters (name, slug, description, is_active)
SELECT 'Agentic Frameworks', 'agentic-frameworks', 'Agents, planning, tools, multi-step reasoning and orchestration frameworks.', TRUE
WHERE NOT EXISTS (SELECT 1 FROM clusters WHERE LOWER(name) = LOWER('Agentic Frameworks'));

INSERT INTO clusters (name, slug, description, is_active)
SELECT 'Education & Learning', 'education-learning', 'Tutorials, how-tos, and learning resources for students and practitioners.', TRUE
WHERE NOT EXISTS (SELECT 1 FROM clusters WHERE LOWER(name) = LOWER('Education & Learning'));

INSERT INTO clusters (name, slug, description, is_active)
SELECT 'Product Launches', 'product-launches', 'Announcements, demos, and release overviews for new AI products and features.', TRUE
WHERE NOT EXISTS (SELECT 1 FROM clusters WHERE LOWER(name) = LOWER('Product Launches'));

INSERT INTO clusters (name, slug, description, is_active)
SELECT 'Market & Strategy', 'market-strategy', 'Business strategy, market analysis, leadership insights, and ecosystem trends.', TRUE
WHERE NOT EXISTS (SELECT 1 FROM clusters WHERE LOWER(name) = LOWER('Market & Strategy'));

INSERT INTO clusters (name, slug, description, is_active)
SELECT 'Data & Evaluation', 'data-evaluation', 'Datasets, evaluation methods, leaderboards, and measurement practices.', TRUE
WHERE NOT EXISTS (SELECT 1 FROM clusters WHERE LOWER(name) = LOWER('Data & Evaluation'));

INSERT INTO clusters (name, slug, description, is_active)
SELECT 'Vision & Multimodal', 'vision-multimodal', 'Vision, audio, video, and multimodal models and applications.', TRUE
WHERE NOT EXISTS (SELECT 1 FROM clusters WHERE LOWER(name) = LOWER('Vision & Multimodal'));

INSERT INTO clusters (name, slug, description, is_active)
SELECT 'Safety & Governance', 'safety-governance', 'AI safety, ethics, governance, policy, and risk management.', TRUE
WHERE NOT EXISTS (SELECT 1 FROM clusters WHERE LOWER(name) = LOWER('Safety & Governance'));

INSERT INTO clusters (name, slug, description, is_active)
SELECT 'MLOps & Deployment', 'mlops-deployment', 'Ops, tooling, evaluation in production, monitoring, and infrastructure.', TRUE
WHERE NOT EXISTS (SELECT 1 FROM clusters WHERE LOWER(name) = LOWER('MLOps & Deployment'));

INSERT INTO clusters (name, slug, description, is_active)
SELECT 'AI in Education', 'ai-in-education', 'Use of AI in classrooms, study tools, pedagogy, and academic workflows.', TRUE
WHERE NOT EXISTS (SELECT 1 FROM clusters WHERE LOWER(name) = LOWER('AI in Education'));

INSERT INTO clusters (name, slug, description, is_active)
SELECT 'AI in Healthcare', 'ai-in-healthcare', 'Clinical and bio applications of AI, diagnostics, and health data.', TRUE
WHERE NOT EXISTS (SELECT 1 FROM clusters WHERE LOWER(name) = LOWER('AI in Healthcare'));

-- 2) Many-to-many mapping of videos to clusters
CREATE TABLE IF NOT EXISTS video_clusters (
    cluster_id INT NOT NULL REFERENCES clusters (id) ON DELETE CASCADE,
    yt_video_id TEXT NOT NULL REFERENCES videos (yt_video_id) ON DELETE CASCADE,
    source TEXT DEFAULT 'ENRICHMENT_AGENT',
    confidence NUMERIC(4,3),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (cluster_id, yt_video_id)
);

-- Helpful indexes
CREATE INDEX IF NOT EXISTS idx_video_clusters_video ON video_clusters (yt_video_id);
CREATE INDEX IF NOT EXISTS idx_video_clusters_cluster ON video_clusters (cluster_id);

COMMIT;