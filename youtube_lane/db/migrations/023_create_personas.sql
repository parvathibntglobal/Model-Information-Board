-- Migration 023: Create personas table and seed initial records

BEGIN;

CREATE TABLE IF NOT EXISTS personas (
    id SERIAL PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    description TEXT,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    icon TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Seed initial personas
INSERT INTO personas (slug, name, description, icon)
VALUES
    ('founder_ceo', 'Founder / CEO', 'Focus: High-level strategy, product roadmap, and monetization. They''ll discuss competition, hiring talent, building an "AI-first" company culture, operational efficiency, and their macro perspective on global AI trends and regulations.', 'founder_ceo.svg'),
    ('investor_financial_advisor', 'Investor / Financial Advisor', 'Focus: The business of AI. Topics include market trends, which AI sectors are overhyped vs. underfunded, investment theses, major funding rounds, and the impact of AI advancements on public markets and portfolio strategy.', 'investor_financial_advisor.svg'),
    ('designer_artist', 'Designer / Artist', 'Focus: Generative AI tools and creative workflows. They will cover image, video, 3D, music, and audio generation, the impact on creative jobs, ethical debates on copyright, and the future of digital art and media.', 'designer_artist.svg'),
    ('marketing_sales_growth_consultant', 'Marketing / Sales / Growth Consultant', 'Focus: Using AI for customer acquisition and retention. This includes AI-powered personalization, ad optimization, generative AI for copy and visuals, lead scoring, sales automation, and analyzing customer data to drive growth.', 'marketing_sales_growth_consultant.svg'),
    ('researcher_scientist_industry_expert', 'Researcher / Scientist / Industry Expert', 'Focus: The technical frontier of AI. They''ll discuss new research papers, open-source models, the path to AGI, alignment and safety research, ethics, and summaries from major academic or industry conferences.', 'researcher_scientist_industry_expert.svg'),
    ('gamers', 'Gamers', 'Focus: AI''s impact on interactive entertainment. This profile will talk about advanced AI-driven NPCs, procedural content generation (creating endless worlds), how AI is used in game development, and its effect on the esports landscape.', 'gamers.svg'),
    ('developers_testers', 'Developers and Testers', 'Focus: The hands-on, "in the trenches" view of building with AI. Topics include AI-powered coding assistants, MLOps, fine-tuning models, API integrations, and how AI is changing software testing and quality assurance.', 'developers_testers.svg'),
    ('recruiter_hr_manager', 'Recruiter / HR Manager', 'Focus: AI and the workforce. They will discuss using AI for screening candidates, the new job roles being created (and those being automated), the "AI skills gap," and corporate strategies for upskilling employees.', 'recruiter_hr_manager.svg'),
    ('teacher_educator_parent', 'Teacher / Educator / Parent', 'Focus: The social and developmental impact of AI. This group will cover AI in the classroom (as a tool vs. a cheating device), personalized learning, parental concerns over misinformation and deepfakes, and how to educate the next generation for an AI-driven world.', 'teacher_educator_parent.svg'),
    ('student', 'Student', 'Focus: Practical application and learning. They''ll provide demos, workflows for using AI in studying and projects, career anxieties or opportunities, and the "digital native" perspective on self-growth and community in the age of AI.', 'student.svg'),
    ('policymaker_government_official', 'Policymaker / Government Official', 'Focus: Regulation, security, and ethics. They will discuss national AI strategies, data privacy laws (like the EU AI Act), national security implications, international competition, and the challenge of regulating "black box" algorithms.', 'policymaker_government_official.svg'),
    ('researcher', 'Researcher', 'Academic or industry researcher focused on AI/ML.', 'researcher.svg'),
    ('marketer', 'Marketer', 'Marketing professional leveraging AI for growth.', 'marketer.svg')
ON CONFLICT (slug) DO UPDATE SET
    name = EXCLUDED.name,
    description = EXCLUDED.description,
    icon = EXCLUDED.icon;

COMMIT;