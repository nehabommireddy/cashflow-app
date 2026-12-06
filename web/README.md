# web

Next.js front end for the cash flow forecaster. Run it through `make demo` at the repo
root, or on its own:

```bash
npm install
npm run dev            # http://localhost:3000, expects the API on :8000
NEXT_PUBLIC_USE_FIXTURES=1 npm run dev   # no API needed, serves web/fixtures
```

- `lib/api.ts` is the only place that talks to the API. Shapes are in `lib/types.ts` and
  `docs/contract.md`.
- `lib/store.tsx` holds the dashboard state shared by the chart, the runway header, and
  the chat panel.
- `lib/format.ts` formats money and dates. Nothing in the front end computes figures.
- Design tokens are in `app/globals.css`.
