# Outreach list: pharmacies near M1R (Wexford / Maryvale, Scarborough)

`pharmacies_m1r.csv` holds independent and owner-operated banner pharmacies
within roughly 3–4 km of the Lawrence Ave E corridor around Warden Ave. It was
compiled in December 2026 from public directory listings (web search results).

**Verify before using.** Listings disagree on hours, and some are over a year
old. Confirm the address, phone and current name on your first call or visit.

- **Priority A:** single-store or owner-operated banner pharmacies (Pharmasave,
  PharmaChoice, Guardian, I.D.A., Remedy'sRx are banners whose stores are
  owned by pharmacists). Best targets.
- **Priority B:** small multi-store groups, or a bit farther away.
- **Priority C:** found on a banner website but location not confirmed.
- **Left out on purpose:** chain stores, where the decision maker isn't in the
  store: Shoppers Drug Mart (Parkway Mall), Costco (1411 Warden Ave), Loblaw and
  Walmart (Eglinton Ave E), Rexall.

## Columns

`status` / `contacted_on` / `reply` / `next_step` / `opted_out`: update after
each contact. `owner_name`: fill in from the store sign or the Ontario College
of Pharmacists public register, looked up one at a time (no bulk scraping).

## Rules

- **No published emails were found** in the listings, so `published_email` is
  empty. Only add an email if the pharmacy itself publishes it (its website or
  Google listing) with no "no solicitation" note. Never guess addresses or buy
  lists. Walk-ins and phone calls are the main channel for this list.
- **Never use the pharmacy's fax line for outreach.** It's for prescriptions,
  and unsolicited faxes have their own rules.
- If anyone says "no thanks", set `opted_out` to `yes` and never contact them again.
- Business contact details only. Never record patient information here.
- Email templates and anti-spam (CASL) rules: [docs/interview-kit.md](../docs/interview-kit.md#4-email-and-phone-outreach).
