# Kite Pulse – Google Search Ads Campaign Creation Guide

## 1. Purpose

This document explains how to create and launch Google Search Ads for Kite Pulse using the existing SEO Keyword Excel Sheet.

The Excel sheet already contains:
- Target keywords
- Keyword intent
- Mapped website pages
- Page URLs
- Keyword priorities

The goal is to use this existing keyword and page mapping to create relevant Google Search Ads.

---

## 2. Overall Workflow

```text
EXISTING EXCEL KEYWORD SHEET
           │
           ▼
1. SELECT TARGET KEYWORDS
           │
           ▼
2. GROUP KEYWORDS BY INTENT
           │
           ▼
3. MAP KEYWORDS TO AD GROUPS
           │
           ▼
4. CREATE GOOGLE ADS CAMPAIGN
           │
           ▼
5. CONFIGURE CAMPAIGN SETTINGS
           │
           ▼
6. CREATE AD GROUPS
           │
           ▼
7. ADD KEYWORDS
           │
           ▼
8. CREATE SEARCH ADS
           │
           ▼
9. CONNECT MAPPED LANDING PAGES
           │
           ▼
10. CONFIGURE CONVERSION TRACKING
           │
           ▼
11. REVIEW AND PUBLISH
           │
           ▼
12. MONITOR AND OPTIMIZE
```

---

## 3. Step-by-Step Campaign Creation

### Step 1: Select Target Keywords from Excel

Open the existing keyword Excel sheet.

Select the keywords that are suitable for paid advertising.

Consider:
- Keyword relevance to Kite Pulse
- Search intent
- Business value
- Landing page availability
- Advertising budget

Not every SEO keyword needs to become a paid keyword.

Prioritize keywords with commercial or high-intent relevance.

### Step 2: Group Keywords by Search Intent

Group closely related keywords together.

Example:

| Keyword | Intent |
|---|---|
| AI coding analytics | Commercial |
| AI coding analytics tools | Commercial |
| AI coding assistant analytics | Commercial |

These keywords may belong to the same ad group if they share the same intent and landing page.

Avoid combining unrelated keywords in one ad group.

### Step 3: Identify the Correct Landing Page

Use the existing Excel page mapping.

Example:

| Keyword | Mapped Page |
|---|---|
| AI coding analytics | Homepage |
| AI coding team analytics | Features page |
| Claude Code rate limits team | Plan Headroom page |
| Self hosted developer analytics | Self-hosted page |

The ad should lead users to the page that best answers their search.

Do not send every ad to the homepage.

### Step 4: Create a Google Ads Campaign

Open Google Ads:

https://ads.google.com/

1. Sign in to Google Ads.
2. Click **Create** or **New Campaign**.
3. Select the appropriate campaign objective.
4. Choose **Search** as the campaign type.
5. Select the website conversion goal or other appropriate objective.
6. Enter the Kite Pulse website URL.
7. Continue to campaign settings.

For a first campaign, Search Ads are the preferred starting point.

### Step 5: Configure Campaign Settings

Configure the following:

**Campaign name**

Example:

`Kite Pulse – Search – AI Analytics`

**Networks**

Start with Google Search Network. Consider disabling Display Network expansion for a more controlled Search-only test.

**Locations**

Select the countries or locations where Kite Pulse wants to acquire customers.

**Languages**

Select languages relevant to the target audience.

**Budget**

Set an initial daily budget based on the advertising experiment.

**Bidding**

Choose a bidding strategy appropriate to the campaign objective and available conversion data.

For a new account, the bidding strategy should be selected carefully because conversion data may not yet exist.

### Step 6: Create Ad Groups

Create separate ad groups for closely related keyword themes.

Example:

Campaign: Kite Pulse – Search

| Ad Group | Keyword Theme |
|---|---|
| AI Coding Analytics | AI coding analytics |
| Team AI Usage | AI coding team analytics |
| Claude Plan Limits | Claude Code rate limits team |
| Self Hosted Analytics | Self hosted developer analytics |

Each ad group should have:
- A clear keyword theme
- Relevant keywords
- Matching ad copy
- An appropriate landing page

### Step 7: Add Keywords

Add the selected Excel keywords to their corresponding ad groups.

Google Ads supports different keyword match types.

**Exact Match**

Targets searches closely related to the keyword's meaning.

**Phrase Match**

Targets searches that include the meaning of the keyword phrase.

**Broad Match**

Can reach a wider range of related searches.

For the initial controlled campaign, Exact and Phrase Match are useful starting points.

Also configure negative keywords to prevent irrelevant searches from consuming budget.

### Step 8: Create Search Ads

Create a Responsive Search Ad for each ad group.

A Responsive Search Ad contains:
- Headlines
- Descriptions
- Final URL

Google combines different headlines and descriptions to test suitable combinations.

Example:

**Ad Group:** AI Coding Analytics

Possible headlines:
- AI Coding Analytics for Teams
- Understand AI Coding Usage
- Track AI Coding Costs
- Monitor Developer AI Activity
- Kite Pulse Team Analytics

Possible descriptions:
- Understand AI coding assistant usage, costs, projects and team activity in one dashboard.
- Get visibility into how your engineering team uses AI coding assistants.

Ad copy should be relevant to the keywords and landing page.

Use only product claims that Kite Pulse can actually support.

### Step 9: Connect the Mapped Landing Page

Use the Final URL from the existing Excel page mapping.

Example:

Keyword: AI coding analytics

Mapped page: Homepage

Final URL:

`https://kitepulse.com/`

Keyword: Claude Code rate limits team

Mapped page: Plan Headroom

Final URL:

`https://kitepulse.com/plan-headroom`

The actual URL should match the published website structure.

Before launching, ensure the landing page:
- Is publicly accessible
- Loads correctly
- Works on mobile
- Explains the advertised product or feature
- Has a clear CTA
- Supports conversion tracking

**Important:** Kite Pulse's preview website is currently noindex. Before launching real ads, confirm the final public website and advertising landing pages are ready.

### Step 10: Configure Conversion Tracking

Before spending money, configure conversion tracking.

Possible conversions:
- Book a demo
- Submit a contact form
- Download the product
- Sign up
- Complete another meaningful business action

Use Google Ads conversion tracking or Google Analytics 4 integration.

Do not rely only on clicks.

The goal is to understand whether advertisements generate valuable business actions.

### Step 11: Review and Publish

Before publishing, review:
- Campaign objective
- Budget
- Locations
- Networks
- Bidding
- Ad groups
- Keywords
- Negative keywords
- Headlines
- Descriptions
- Final URLs
- Conversion tracking

Check Google's policy and ad approval status.

Publish the campaign only after reviewing the complete setup.

---

## 4. After Publishing: Monitor and Optimize

Once the campaign is running, monitor:

| Metric | What It Tells You |
|---|---|
| Impressions | How often ads appear |
| Clicks | How often people click |
| CTR | How relevant ads are to searches |
| CPC | Average cost per click |
| Conversions | Valuable actions completed |
| Conversion Rate | Percentage of clicks that convert |
| Cost per Conversion | Cost of acquiring a conversion |

Use the search terms report to identify:
- Relevant search queries
- Irrelevant searches
- New keyword opportunities
- Negative keyword opportunities

Optimize keywords, ads, landing pages and bidding based on actual results.

---

## 5. How the Excel Sheet Is Used

The Excel keyword sheet remains the source for keyword and page mapping.

Google Ads uses that information to create:
- Campaign keyword themes
- Ad groups
- Target keywords
- Ad copy themes
- Final landing page URLs

The Excel sheet does not automatically create the campaign. It guides the campaign structure and setup.

---

## 6. Final Campaign Structure Example

```text
Google Ads
│
└── Campaign: Kite Pulse – Search
    │
    ├── Ad Group: AI Coding Analytics
    │   ├── Keywords
    │   ├── Search Ads
    │   └── Homepage URL
    │
    ├── Ad Group: Team AI Usage
    │   ├── Keywords
    │   ├── Search Ads
    │   └── Features Page URL
    │
    ├── Ad Group: Claude Plan Limits
    │   ├── Keywords
    │   ├── Search Ads
    │   └── Plan Headroom URL
    │
    └── Ad Group: Self Hosted Analytics
        ├── Keywords
        ├── Search Ads
        └── Self-Hosted Page URL
```

---

## 7. Future Advertising Campaigns

After learning and testing Search Ads, Kite Pulse can explore:
- Google Display Ads – image banners on websites and apps
- YouTube Ads – video advertising
- Demand Gen – visual advertising across eligible Google surfaces

These campaigns have different targeting and creative requirements.

Search Ads should be the first practical learning and implementation stage.

---

**Document purpose:** Practical Google Search Ads campaign creation using the existing Kite Pulse SEO keyword and page mapping Excel sheet.
