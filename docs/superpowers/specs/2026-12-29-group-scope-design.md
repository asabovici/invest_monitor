# Group scope in the Rayfin app

Status: draft for approval. Date: 2026-12-29. Part of the Rayfin front-end spec
(`2026-12-27-rayfin-frontend-design.md`), checklist row "Group filter and combined view".

## Intent

Streamlit lets the dashboard be limited to one portfolio group, and optionally
merged into a "combined" portfolio (`src/app.py:661-799`). The new app should be
able to look at a group the same way it looks at one portfolio or at All.

## Decided by the user

- A group is a **third kind of scope** in the rail, next to All and the single
  portfolios, honoured by every screen that can take it. There is no separate
  "combined" toggle: a group scope already adds its members up, as All does.
- **Approach A:** the server filters holdings to the group's members. Holdings
  keep their account, so per-portfolio detail survives.

## Approaches considered

- **A. Filter holdings to the members (chosen).** One helper resolves a group to
  its member names; the services that already accept `portfolio` keep rows whose
  portfolio is in that set. Smallest change, keeps the account column.
- **B. Merge members into one made-up portfolio, as Streamlit does.** Would also
  serve Attribution, Correlation and Stress, but loses which account holds what and
  puts merge logic on every path. Not chosen; may come back later for those three.
- **C. Client fetches each member and sums.** Financial logic in TypeScript, which
  the spec forbids. Rejected.

## Goals

- `group=` query parameter on `/dashboard`, `/exposure`, `/risk` (and therefore
  the Projection screen), `/income` and `/performance`.
- The rail lists groups under Scope; Dashboard, Holdings, Exposure, Risk,
  Projection, Income and Performance work scoped to a group.
- Group scope is deep-linkable: `#risk?group=Taxable`.

## Non-goals

- Attribution, Correlation and Stress on a group (they need approach B). They show
  the "Pick a portfolio" card for a group, as they do for All.
- Trades and Positions on a group: both act on one portfolio, and show the same card.
- The cross-portfolio risk comparison table (its own checklist row).

## Anti-goals

- A group screen that silently shows All, or a portfolio's numbers, under a group's name.
- Group membership logic duplicated in the client.

## Behaviour (my calls; change any)

1. **API.** `group` and `portfolio` together is a 400. An unknown group is a 404,
   worded like the unknown-portfolio error so `src/api/errors.py` maps it the same way.
   Matching is exact, as for portfolios (group names are already unique ignoring case).
2. **Empty group.** A group with no members, or only empty portfolios, returns the
   same empty result a real-but-empty portfolio does today, not an error.
3. **Rail.** Groups are listed under their own "Groups" label below the portfolios,
   left out when they have no non-empty member (empty portfolios are left out of the
   rail today for the same reason). The scope chip reads `Group: Taxable (3)`.
4. **Routing.** The hash carries either `portfolio=` or `group=`, never both. A
   dataset switch resets a group scope, as it does a portfolio scope. Deleting the
   scoped group, or any change on the Groups screen, refetches the rail; a deleted
   scoped group falls back to All.
5. **Where it lives.** The member lookup goes in `src/services/groups.py`; the
   snapshot, income and performance services take `portfolios: list[str] | None`
   internally, with the routers turning `portfolio` or `group` into that list.

## Left to the builder

Exact helper names, how the route type represents the scope (e.g. a tagged
`{kind, name}`), test layout, and the scratch-dataset browser check in the style of
the earlier plans (checksum `data/` and `data_demo/` before and after).
