# Industry AI category map: what we follow, what to add, and the six domains that are off

**Status:** proposal (anooj, 2026-11-30), for Parvathi's review. It answers the team's
list of categories. It changes no contract value yet: each addition is a contract PR
after we agree here.

**Decided by anooj, 2026-11-30:**
- **The four easy domains go on now** (a contract PR, opened separately).
- **Trading is a fourth group inside Finance,** not a domain of its own (section 2.2).
- **Listed companies come from every global stock index whose constituents are openly
  published** (section 2.3).

All counts are read-only from the shared DB and `contract/industry_ai.yaml` on main
(2026-11-30). "Kept" is kept posts labelled iai-9, filed under that domain; a post can be
filed under several.

## 1. The team's categories against what we follow

| Team's category | Our domain today | Coverage | Gap |
|---|---|---|---|
| **Finance**: tax, CFO, bookkeeping | Finance & Banking (`finance`), **on**; 1,829 kept | tax (9 terms), bookkeeping (4) and CFO (2) are domain terms | **Queries barely ask for them.** Finance has 7 query strings in all (Reddit 2, one each on X, GitHub, Hacker News, dev.to and Bluesky), with keywords clubbed inside. Of those, 2 mention tax, 1 bookkeeping and none CFO. |
| **Trading**: algo trading, quant, prediction markets | inside `finance`'s definition only | "trading" is an *ambiguous* term (it needs a context word); "hedge fund" and "stock" appear once each | **Not followed:** no query and no term for algo trading, quant, backtesting or prediction markets |
| **Logistics and supply chain** | Manufacturing, Supply Chain & Logistics (`supply_chain`), **on**; 1,262 kept | logistics, freight, warehousing, supply chain | none: followed |
| **Marketing** | Marketing, Content & SEO (`marketing`), **on**; 1,942 kept | | none: followed |
| **Medicine, hospitals** | Healthcare & Life Sciences (`healthcare`), **on**; 1,541 kept | medicine (9 terms, 11 queries), hospitals (4, 4), pharma | none: followed |
| **Insurance** | inside `finance` | insurance, insurer, underwriting and claims processing are terms; 1 query | **Thin:** no group and almost no queries; health insurance (payers) is not named |
| **Large non-IT listed companies** | none | | **Not followed, and not an industry.** It's a kind of company that cuts across our industries (a bank, a retailer, a shipping line), so it needs its own axis (section 2.3) |

## 2. What to add

### 2.1 Finance: four groups, with queries of their own

Groups (the contract's optional `groups:` inside a domain) give each sub-area its own
terms, queries and a line on the page, without a new domain.

- **`tax_accounting`:** tax, tax preparation, tax returns, bookkeeping, accounting,
  accounts payable and receivable, reconciliation, month-end close, audit (already an
  ambiguous term, with its context).
- **`cfo_fpa`:** CFO, FP&A, financial planning, forecasting, budgeting, treasury, cash
  flow, board reporting. "Forecasting" is generic, so it goes in `ambiguous_terms` with
  finance context words.
- **`insurance`:** insurance, insurer, underwriting, claims (already ambiguous), actuarial,
  policyholder, broker, health insurance, payer, prior authorization (the last two are
  the healthcare overlap the team named).
- **Each group gets queries on each platform,** in the intent register #694 proposes ("how
  I use AI for month-end close", "AI for tax prep", "claims automation with AI").

### 2.2 Trading & Investing: a fourth Finance group (`trading_investing`; decided 2026-11-30)

It sits inside Finance with the three groups above, not as a domain of its own. So it
shares Finance's rotation day and budget, and gets its own line under Finance on the
page.

- **Definition:** AI used in trading, investing and markets: algorithmic and quant
  trading, backtesting, portfolio and wealth management, research for investors, and
  prediction markets.
- **Terms:** algo trading, algorithmic trading, quant trading, quantitative trading,
  backtesting, trading bot, trading strategy, portfolio management, robo-advisor, wealth
  management, hedge fund, prediction market, Polymarket, Kalshi.
- **Two words need context**, because both are common in AI posts in another sense:
  - **"quant"** on r/LocalLLaMA usually means a quantised model ("Q4 quant").
  - **"prediction"** is everyday ML vocabulary.

  So both go in `ambiguous_terms`, counting only near a trading word (trade, trading,
  fund, alpha, portfolio, market, odds, bet).
- **Spam:** crypto trading spam is common on X. The existing `spam_patterns` and `promo`
  filters apply; we read the first run's drops before trusting it (rule 8).
- **Queries:** its own, in Finance's rotation group `b`. The finance groups PR (step 2)
  carries all four groups.

### 2.3 Large non-IT listed companies: a tag, not a domain

What the team wants to see is *which big companies outside tech are using AI, and for
what*. That is a filter across industries, not one more industry. The proposal:

- **A company list in the contract, from every global index we can source openly**
  (decided 2026-11-30):
  - **Which indices:** the major national and regional indices, for example S&P 500,
    Dow Jones, FTSE 100, DAX 40, CAC 40, Euro Stoxx 50, AEX, IBEX 35, FTSE MIB, SMI,
    OMX 30, Nikkei 225, TOPIX Core 30, Hang Seng, SSE 50, KOSPI 50, Nifty 50, Sensex,
    ASX 200, S&P/TSX 60, Bovespa, IPC, JSE Top 40, Tadawul and STI.
  - **Only the non-IT constituents,** by each list's own sector column. IT and
    communication services are left out.
  - **Each list carries its source and the date it was read.** Companies listed on
    several indices appear once.
  - **Licensing:** the index providers' own files (S&P, MSCI, FTSE Russell, Stoxx) are
    licensed data. We use the constituent lists that are published openly (Wikipedia's
    lists, the exchanges' own pages), so "every index" means every one with an open list.
    A licensed-only index is named as left out, never silently dropped.
  - **Size:** this is a few thousand companies, so tagging and querying differ:
    - **every name tags a post** that names it with an AI term;
    - **queries cover only the largest names,** from their own budget, since a few
      thousand "<company> AI" queries would spend a month's requests in a day.
- **A post that names a listed company and an AI term** gets a tag
  (`listed_company:<ticker>`). It is filed under its industry as usual, and the page gets
  a "Big companies" view: by company, by industry, and what for.
- **Names that are everyday words need context** (rule 10's lesson: a name that is also
  a word decides nothing on its own). Target, Shell, Visa, Ford, Gap, Coach and Next all
  count only beside a company signal: the ticker (`$TGT`), "Inc", "CEO", "shares",
  "stock", "earnings", or the industry's words.
  - With thousands of names across many languages, there will be many such names. The
    list is generated, so each name is checked against an English word list, and every
    hit goes in the context-gated set by rule, not by eye.
- **Queries:** "<company> AI" for the largest names on X and Reddit (by market value,
  the top few hundred), from their own budget so they do not starve the industry
  queries.

It is new code (a tag set from a list, plus a page view), so it comes after 2.1 and 2.2.

## 3. Why six domains are switched off, and how each comes back

**One reason for all six** (contract comment, 2026-11-25): each has domain keywords that
are AI terms by themselves. A post saying only "voice cloning" would pass the AI test and
the film test with one phrase, and general AI talk would be filed under Film (the #645
rule, pinned by `test_no_active_domain_term_is_an_ai_term_by_itself`). The rotation
shipped with the other 14 on, and these six were left to follow once their keywords were
moved. That move never happened.

Recounted 2026-11-30 against the current 768 AI terms:

| Domain | Keywords that are AI terms | How it comes back |
|---|---|---|
| Hospitality, Travel & Food | 2: hotel chatbot, concierge chatbot | **Easy: drop the two phrases.** "Chatbot" is already an AI term and "hotel"/"concierge" are domain words, so such a post still matches. |
| Automotive | 1: dealership chatbot | Easy, as above |
| Sales & Customer Support | 2: support chatbot, sentiment analysis | Easy for "support chatbot". "Sentiment analysis" became an AI term in #690, so drop it from the domain (the AI side already catches it). |
| Film Industry | 2: text-to-video, voice cloning | Easy: drop both. The AI side catches them, and film words ("film", "VFX", "dubbing") carry the domain. |
| Engineering | 7: RAG pipeline, coding agent, vibe coding, prompt engineering, model fine-tuning, LLM evaluation (and a plural) | **A design question.** Its `software_ai` group is *about building with AI*, so every AI-developer post would be filed under Engineering. Either drop `software_ai` (AI Watch already covers AI building) and keep `physical` (mechanical, civil, electrical), or keep it with these as context-gated terms. |
| Governance & Public Sector | 30: AI governance, AI policy, AI Act, responsible AI, AI ethics, AI compliance, AI audit… | **A design question.** Its `ai_policy` group is AI talking about AI. The `public_sector` group (government, councils, agencies) can come on now. `ai_policy` needs the context-gated tier the AI-terms work proposed (count only near a policy or organisation word), or stays off. |

**Proposed:**
- **Switch on four domains now:** hospitality, automotive, sales and film, after dropping
  their 1–2 phrases each. That's one contract PR, and the domain-overlap test passes.
- **Engineering:** on with `physical` only.
- **Governance:** on with `public_sector` only.
- **The two AI-about-AI groups** (`software_ai`, `ai_policy`) wait for the context-gated
  tier.

**Cost:** each domain adds its queries to its rotation group's day.
- **Group `b`** holds five of the six (hospitality, automotive, film, engineering,
  governance), so its days go from 5 active domains to 10.
- **Group `a`** holds sales, so it goes from 9 to 10.
- **Requests:** the workflow file estimates up to about 800 for a full group of ten.
  That's an estimate, not a measurement; the first group `b` run's log gives the real
  figure against the caps.

## Order

1. **Switch on** the four easy domains (contract PR open). Engineering/`physical` and
   governance/`public_sector` follow when you agree.
2. **Finance's four groups,** trading included, with queries (one contract PR). Read the
   trading group's first run's drops before trusting it.
3. **Listed companies:** a design PR first, covering the index lists with their sources,
   the tag, the context-gated names and the page view.

## Questions for you

1. Engineering and governance on with one group each (`physical`, `public_sector`)?
2. Anything to add to or take off the index list in 2.3?
