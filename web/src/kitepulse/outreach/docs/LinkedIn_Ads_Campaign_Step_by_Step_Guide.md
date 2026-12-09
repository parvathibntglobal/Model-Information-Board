# Kite Pulse – LinkedIn Ads Campaign Creation Guide

## 1. Purpose

This document explains how to create and launch LinkedIn Ads for Kite Pulse.

It is the LinkedIn partner of the
[Google Search Ads guide](kite_pulse_google_search_ads_guide.md). The two
channels reach people differently:

| | Google Search | LinkedIn |
|---|---|---|
| **Who sees the ad** | People **searching** for a problem right now | People who **match a job profile**, whether or not they are looking |
| **What you target** | Keywords | Job title, function, seniority, company size |
| **Starting point** | Ads Keywords sheet (keyword → page) | Audience sheet in section 3 (audience → message → page) |
| **Best first offer** | The product page that answers the search | Something useful (guide, article) before asking for a demo |

So the Google plan begins from **what people type**. The LinkedIn plan begins
from **who the buyer is and what problem they have**.

---

## 2. Overall Workflow

```text
AUDIENCE SHEET (section 3)
           │
           ▼
1. INSTALL INSIGHT TAG + CONVERSIONS   ← before any spend
           │
           ▼
2. CREATE CAMPAIGN GROUP
           │
           ▼
3. CREATE ONE CAMPAIGN PER AUDIENCE
           │
           ▼
4. SET TARGETING + EXCLUSIONS
           │
           ▼
5. TURN OFF AUDIENCE EXPANSION + LAN
           │
           ▼
6. SET BUDGET, SCHEDULE AND BID
           │
           ▼
7. CREATE ADS (copy from section 3)
           │
           ▼
8. CONNECT THE MAPPED LANDING PAGE (with UTM tags)
           │
           ▼
9. REVIEW AND PUBLISH
           │
           ▼
10. RETARGET VISITORS (when the audience is big enough)
           │
           ▼
11. MONITOR AND OPTIMIZE
```

---

## 3. The Audience Sheet

This table plays the role that the Ads Keywords Excel sheet plays for Google.
Each row becomes **one LinkedIn campaign**. LinkedIn sets the audience per
campaign, so one campaign cannot serve two audiences.

The problems and landing pages come from the existing keyword sheet
(`shared/data/sheet.json`, groups *Engineering Intelligence*, *Cost*,
*Limits*, *Privacy & Self-hosted*). Every page listed is built in the
internal preview.

| # | Campaign | Who | Their problem | Message | First offer | Landing page |
|---|---|---|---|---|---|---|
| 1 | **Engineering Managers** | Engineering Managers, Directors of Engineering | Team codes with AI agents in sessions they never see | Know what your team works on and where it is stuck | Page visit | `/solutions/engineering-managers` |
| 2 | **AI Spend** | CTO, VP Engineering, Finance leads at software companies | The AI coding bill arrives as one line | See AI spend tool by tool, per developer | Interactive guide | `/ai-cost-tracking` |
| 3 | **Plan Limits** | Engineering leads, Platform / DevEx leads | Developers hit Claude plan limits mid-task | See who is close to a limit, worst first | Feature page | `/plan-headroom` |
| 4 | **Self-hosted** | Security-minded engineering leads, Heads of Platform | Cannot send coding data to another SaaS tool | Runs on a machine you choose; data stays there | Trust page | `/self-hosted` |

**Start with campaign 1.** Campaigns 2–4 have their copy written only after
campaign 1 has run for its test period (section 6) and the team has seen what
LinkedIn delivers.

---

## 4. Step-by-Step Campaign Creation

### Step 1: Install the Insight Tag and Conversions (before any spend)

Open LinkedIn Campaign Manager:

https://www.linkedin.com/campaignmanager/

1. Create the ad account (or use the company's), and link it to the Kite
   Pulse **LinkedIn Page**. Ads run under the Page's name.
2. Go to **Data → Insight Tag** and add the tag to every page of the Kite
   Pulse site.
3. Go to **Data → Conversion tracking** and create conversions:

| Conversion | When it counts |
|---|---|
| Demo request | Demo form submitted |
| Sign-up / download | Sign-up completed or installer downloaded |
| Key page view | Visit to `/pricing` (an early sign of interest) |

The tag is also what makes retargeting possible (Step 10), including people
who first arrived from Google ads.

Do not rely only on clicks. LinkedIn clicks are expensive; the question is
whether they turn into demo requests or sign-ups.

### Step 2: Create a Campaign Group

Create one campaign group for the test:

`Kite Pulse – LinkedIn – Test 1`

All four campaigns live inside it, so results can be compared side by side.

### Step 3: Create One Campaign per Audience

For campaign 1:

| Setting | Value |
|---|---|
| Campaign name | `KP – LI – Engineering Managers` |
| Objective | **Website visits** |
| Ad format | Single image ad |

Why *Website visits* and not *Lead generation* for the first test: the landing
pages already exist, and the team learns more from watching what visitors do
on the site than from a form inside LinkedIn. Lead Gen Forms can be tested
later on campaign 2 or 4.

### Step 4: Set Targeting and Exclusions

**Location:** the countries where Kite Pulse wants customers. Start with one
region so the results are not spread thin.

**Targeting for campaign 1:**

| Attribute | Value |
|---|---|
| Job titles | Engineering Manager, Senior Engineering Manager, Director of Engineering, Head of Engineering |
| Job function | Engineering |
| Company industry | Software Development; IT Services and IT Consulting |
| Company size | 11–50, 51–200, 201–500 |

Company size matters: Kite Pulse is a team product, so one-person companies
and very large enterprises are left out of the first test.

**Exclusions (every campaign):**

- Our own company page(s), so our staff do not see or click the ads
- Competitor companies (LinearB, Jellyfish, DX, Swarmia, Faros AI)
- Seniority: Unpaid, Training (students and interns)

Check the **estimated audience size** in the right-hand panel. If it is very
small, remove one restriction at a time instead of adding broad ones.

### Step 5: Turn Off Audience Expansion and LinkedIn Audience Network

For the first test, turn **both off**:

- **Audience expansion** would show ads to people *similar* to the target,
  which makes results harder to read.
- **LinkedIn Audience Network (LAN)** shows ads on partner apps and sites
  outside LinkedIn. Results from the feed alone are easier to judge.

Either can be tested later, one at a time.

### Step 6: Set Budget, Schedule and Bid

| Setting | Value |
|---|---|
| Budget | Daily budget per campaign. Use the minimum Campaign Manager allows, or slightly above, for the first test |
| Schedule | Run continuously for **at least 2 weeks** before judging |
| Bid | The recommended (automated) bid while learning |

Confirm the currency and billing method before launch. A budget is a limit,
not a guarantee of daily spend.

**What counts as success** (decide before launch, write it in the campaign
notes):

- Click-through rate high enough to show the message lands
- Visitors who view a second page or `/pricing`
- At least one demo request or sign-up from the campaign

### Step 7: Create the Ads

Create **two or three ads per campaign** with different images or headlines,
so LinkedIn can show which one works.

Each single image ad contains:

| Field | Guidance |
|---|---|
| Introductory text | Shown above the image. Put the point in the first line; the rest may be cut off behind "see more" |
| Image | Dashboard screenshot from the matching page |
| Headline | Short, below the image |
| Destination URL | The mapped page, with UTM tags (Step 8) |
| CTA button | *Learn more* for a page visit |

Use only claims the landing page itself makes. Ads are labelled *Promoted* by
LinkedIn, so the source is always disclosed.

**Campaign 1 – Engineering Managers – worked example**

*Ad A – the problem*

> **Introductory text:** Your team codes with AI agents in sessions you never
> see. Kite Pulse shows what each person is working on and where AI work is
> stuck, from the session history their AI tools already keep. Nobody fills
> in a status update.
>
> **Headline:** Know what your team works on with AI
>
> **Image:** The Office, with each person's desk and status
>
> **CTA:** Learn more

*Ad B – the stuck work*

> **Introductory text:** Whose AI work is stuck, while there is still time to
> help? Kite Pulse marks stuck work and near plan limits on each person's
> desk in The Office.
>
> **Headline:** See where AI coding work is stuck
>
> **Image:** The Office, with stuck-work and plan-limit markers
>
> **CTA:** Learn more

*Ad C – the weekly routine*

> **Introductory text:** A weekly AI routine for engineering managers: what
> each person worked on, where work got stuck and who needs support, read
> from ten AI coding tools. No keystroke logging, no screenshots.
>
> **Headline:** AI tools for engineering managers
>
> **Image:** Weekly team report
>
> **CTA:** Learn more

Every sentence above is taken from `/solutions/engineering-managers` (the
lede, the stuck-work section, the weekly routine and the "what a manager will
not see" FAQ). Before launch, check again against the live page. If the page
no longer says it, remove it from the ad.

### Step 8: Connect the Mapped Landing Page

Use the page from the audience sheet, with UTM tags so visits show up
separately in analytics:

```text
https://kitepulse.com/solutions/engineering-managers?utm_source=linkedin&utm_medium=paid_social&utm_campaign=li_test1_eng_managers&utm_content=ad_a
```

Change `utm_content` for each ad (`ad_a`, `ad_b`, `ad_c`).

Before launching, make sure the landing page:

- Is publicly accessible
- Loads correctly and works on mobile (most LinkedIn use is on phones)
- Says the same thing as the ad
- Has a clear CTA (demo request or sign-up)
- Fires the Insight Tag

**Important:** Kite Pulse's website is still the internal preview and is
noindex. No page is public yet. Real ads need the Kite Pulse domain live first.

### Step 9: Review and Publish

Before publishing, check:

- [ ] Insight Tag installed and conversions showing as *Active*
- [ ] Campaign group and campaign names
- [ ] Objective: Website visits
- [ ] Location, job titles, function, industry, company size
- [ ] Exclusions: own staff, competitors, students
- [ ] Audience expansion **off**, LAN **off**
- [ ] Daily budget, schedule, bid
- [ ] 2–3 ads, each previewed on desktop and mobile
- [ ] Every claim appears on the landing page
- [ ] Destination URLs work and carry UTM tags
- [ ] Billing set up

Launch only when the campaign is approved and billing is ready. Otherwise save
it as a draft.

### Step 10: Retarget Visitors

Once the Insight Tag has collected enough visitors (LinkedIn needs a minimum
matched-audience size before it will run ads to it; Campaign Manager shows the
current count), create:

1. **Matched audience:** website visitors in the last 90 days, excluding
   anyone who already requested a demo.
2. **Campaign:** `KP – LI – Retarget`, objective *Website visits* or *Lead
   generation*, offer: **book a demo**.

This catches people who visited from Google ads, LinkedIn ads or organic
outreach, and asks them for the next step only after they know the product.

---

## 5. After Publishing: Monitor and Optimize

| Metric | What It Tells You |
|---|---|
| Impressions | How often ads appear |
| CTR | Whether the message interests this audience |
| CPC | Average cost per click |
| Landing page engagement | Whether visitors read on (from site analytics, by UTM) |
| Conversions | Demo requests, sign-ups, pricing views |
| Cost per conversion | What a real result costs |
| Demographics report | Which job titles and companies actually clicked |

Use the **Demographics** report (Analyze → Demographics) the way the Google
guide uses the search terms report:

- Titles or companies that click but never convert → exclude them
- Titles that convert well → give them their own campaign
- Ad with clearly lower CTR after 2 weeks → pause it, write a new one

Judge on two weeks of data, not on the first few days.

---

## 6. How LinkedIn and Google Work Together

- **Google tells LinkedIn which messages to test.** Search terms that convert
  on Google show which problem people care about; use that wording in the
  LinkedIn introductory text.
- **LinkedIn retargets Google visitors.** The Insight Tag counts every
  visitor, so people who came from a Google ad can see a LinkedIn demo ad
  later.
- **Same landing pages.** Both channels send people to the pages mapped in the
  keyword sheet, so a page improvement helps both.

---

## 7. Final Campaign Structure

```text
LinkedIn Campaign Manager
│
└── Campaign Group: Kite Pulse – LinkedIn – Test 1
    │
    ├── Campaign: KP – LI – Engineering Managers      ← run first
    │   ├── Targeting: EM / Director / Head of Eng, 11–500 staff
    │   ├── Ads A, B, C
    │   └── /solutions/engineering-managers
    │
    ├── Campaign: KP – LI – AI Spend                  ← after test 1
    │   ├── Targeting: CTO / VP Eng / Finance
    │   ├── Ads (to write)
    │   └── /ai-cost-tracking
    │
    ├── Campaign: KP – LI – Plan Limits               ← after test 1
    │   ├── Targeting: Eng leads / Platform / DevEx
    │   ├── Ads (to write)
    │   └── /plan-headroom
    │
    ├── Campaign: KP – LI – Self-hosted               ← after test 1
    │   ├── Targeting: Security-minded eng / Platform leads
    │   ├── Ads (to write)
    │   └── /self-hosted
    │
    └── Campaign: KP – LI – Retarget                  ← when audience is big enough
        ├── Audience: website visitors, last 90 days
        ├── Ad: book a demo
        └── /pricing or demo page
```

---

**Note:** Campaign Manager screens, field names and limits change. Confirm
the options shown in your account before launch.

**Document purpose:** Practical LinkedIn Ads campaign creation for Kite Pulse,
using the audience sheet in section 3 and the landing pages from the existing
keyword sheet.
