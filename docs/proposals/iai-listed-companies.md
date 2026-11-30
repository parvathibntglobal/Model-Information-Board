# Large listed companies outside tech: who is using AI, and for what

**Status:** design agreed (anooj, 2026-11-30; Parvathi's review on #698 the same day). It
is step 3 of the category map (#695). The code and the contract change come in the steps
below, each in its own PR.

**Decided (anooj, 2026-11-30):** the company list comes from **every global stock index
whose constituents are openly published**, non-IT companies only.

## What it is for

The team wants to see which large, publicly listed companies outside tech are using AI,
and for what: a bank's claims assistant, a retailer's demand forecasting, a shipping
line's routing. That is a view across industries, not one more industry: a bank is
already Finance, a retailer Retail, a shipping line Supply chain. So this is a **tag on
posts**, set from a list of companies, and **a view on the page**, not a domain.

## 1. The company list

### Which indices

Every index with an openly published constituent list. To start, the major national and
regional ones:

| Region | Indices |
|---|---|
| Americas | S&P 500, Dow Jones Industrial Average, S&P/TSX 60, Bovespa, S&P/BMV IPC |
| Europe | FTSE 100, DAX 40, CAC 40, Euro Stoxx 50, AEX, IBEX 35, FTSE MIB, SMI, OMX Stockholm 30 |
| Asia-Pacific | Nikkei 225, TOPIX Core 30, Hang Seng, SSE 50, KOSPI 50, Nifty 50, BSE Sensex, S&P/ASX 200, STI |
| Middle East and Africa | Tadawul (TASI) top constituents, JSE Top 40 |

**What "every available" means in practice:** the index providers' own files (S&P Dow
Jones, MSCI, FTSE Russell, Stoxx) are licensed data, so we don't use them. We use what is
published openly: the constituent lists on Wikipedia, read through its official API.
- **An index with no open list is named in the list's header as left out,** never silently
  missing (rule 4).
- **MSCI World, MSCI ACWI and the Russell 1000 are the obvious examples.** Their
  constituent files are licensed. Their large members are mostly already in the national
  indices above.

### Non-IT only

- **Each list's own sector column decides it.** For example, GICS "Information
  Technology" is left out on the S&P 500.
- **"Communication Services" is not left out as a sector** (Parvathi, #698 review). On the
  S&P 500 it holds Disney, Comcast, Verizon, AT&T and Netflix beside Alphabet and Meta,
  and media and telecoms are exactly the big companies outside tech the team means. So
  the internet platforms in it are left out **by name**, and the names are listed in the
  file's header so the reviewer sees each one.
- **Where a list has no sector column,** the company is listed with sector *unknown*. It
  is not dropped and not guessed (rule 6). A person classifies it in the PR that adds the
  list.

### What each company row holds

- **The name as listed**, and a **common name** without the legal suffix ("JPMorgan
  Chase" from "JPMorgan Chase & Co.").
- **Aliases** people actually write (JPMorgan, JPM, Chase), and the **ticker** (`$JPM`).
- **Country, the sector as the list gives it, and every index it is in.** A company in
  several indices is one row.

### Where it lives and how it is made

- **The list is `contract/listed_companies.yaml`.** It is a contract file, so every change
  is reviewed.
- **Each index block carries:** its source URL, the Wikipedia revision id it was read from,
  the date read, and the licence (CC BY-SA; we keep names and tickers, which are facts,
  with attribution).
- **A generator script builds the file:** `scripts/build_listed_companies.py`, which reads
  each list through the MediaWiki API.
  - Wikipedia is a new source, so it first needs a terms ruling in
    `contract/sources.yaml`.
  - The script is run by hand, and its output goes into a PR. The list changes when the
    indices rebalance, so once a quarter is enough. Nothing fetches it at run time.
- **Size:** a few thousand companies. The exact count is measured when the first list is
  built, not estimated here.

## 2. Tagging posts

- **Which posts:** a kept post that names a listed company **and** an AI term gets the
  flag `company:<id>`, like the `person:<key>` flags today.
  - It goes in the existing `flags` column, so no migration is needed.
  - Its filing under industries is unchanged: the tag adds a view and moves nothing.
- **Names that are everyday words need context.** "Target", "Shell", "Next", "Gap",
  "Coach", "Ford" and "Visa" decide nothing on their own (rule 10).
  - **Such a name counts only beside a company signal:** its ticker (`$TGT`), a legal
    suffix (Inc, plc, AG, SA), "CEO", "shares", "stock", "earnings", or the company's
    industry words.
  - **Which names need context is decided by a rule, not by eye.** The generator checks
    every name and alias against an English word list and a first-names list, plus anything
    of three characters or fewer. Each hit is marked `needs_context: true` in the file, so
    the reviewer sees the list.
- **Speed:** thousands of names per post would be slow if each were asked separately. So
  the matcher uses the first-word pre-filter `ai_terms_found` uses since #690: only the
  names whose first word appears in the post are asked.
- **Rule 8:** the tag is a label, never a filter. Nothing is dropped for naming, or not
  naming, a company.

## 3. Finding more of these posts: queries

- **Tagging alone only sees posts our other queries found.** To find more, the largest
  companies get their own queries.
  - **Which companies:** the top few hundred by market value, taken from an openly
    published ranking. We'd use Wikipedia's list of the largest public companies, read the
    same way.
  - **The shape:** "(company OR company OR …) (AI OR ChatGPT OR Claude OR LLM)" on X,
    clubbing about eight companies a query, and the same companies on Reddit search.
- **Their own budget and their own rotation,** so they never starve the industry queries.
  - Three hundred companies at eight a query is about 38 X queries. Each clubbed query
    reads 5 pages, so that's about 190 requests, nearly half of X's 420 daily cap.
  - So the companies are split into **seven groups, one per weekday**: about 27 X requests
    a day, each company asked once a week.
- **Measured before widening:** each company query's kept posts, and the share that are
  about using AI rather than news about the company's stock, go in the run log (as #694
  proposes for every query). A company whose queries bring only market chatter is flagged
  first, then dropped from the query list.

## 4. The page: "Big companies"

A view on AI in industries (and AI Watch, for posts the observer found):
- **By company:** kept posts that name it, by industry and content type (use case, how-to,
  news and so on), newest first, with links.
- **Filters:** index, country, industry and content type.
- **Counts only (rule 3):** posts and authors per company, never a score. A company with
  no posts is shown as "no posts yet", distinct from one we don't track (rule 4).
- **Market chatter is counted apart** (Parvathi, #698 review). A cashtag is a company
  signal, and also the market-chatter signal: `$TGT` beside "AI" on X is mostly stock
  talk. The tag is still set, but each company's count shows posts flagged
  `market_chatter` apart from the rest, and the list shows the rest first. Otherwise the
  view would mostly show stock commentary. This is the page's side of the yield measure
  in section 3, which makes the same split for queries.

## 5. Rules check

- **Rule 3:** counts only.
- **Rule 4 and rule 6:** an index left out is named; a sector we don't know stays
  unknown; a company with no posts is "no posts yet".
- **Rule 7:** every count says over what population and when.
- **Rule 8:** a tag and a view, no filter. Market-chatter posts stay tagged and visible,
  counted in their own column.
- **Rule 9:** `company:<id>` is read by the page's company view and its filter. The
  company list is read by the tagger and the query builder.
- **Rule 10:** names that are words need context, decided by a written rule.
- **Sources:** Wikipedia is read through its official API, robots.txt is respected, and
  it gets its own terms ruling before the generator runs.

## 6. Steps

1. **The generator and the first list,** for 3–4 indices (S&P 500, FTSE 100, DAX 40,
   Nifty 50). Measure the count, the `needs_context` share and the unknown sectors, and
   review the file.
2. **Tagging:** the `company:` flag with the context rule, measured on stored kept posts
   (how many posts each company gets, read a sample) before any page.
3. **The page view.**
4. **The rest of the indices.**
5. **Company queries,** on their weekly rotation, measured for a week before widening.

## Answered (Parvathi, #698 review, 2026-11-30)

1. **A `company:<id>` flag in `flags`,** like `person:<key>`. No migration.
2. **Weekly rotation for company queries:** agreed, about 27 X requests a day.
3. **The four starting indices stay:** S&P 500, FTSE 100, DAX 40 and Nifty 50.
