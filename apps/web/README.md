# Formula Strategy Sim — Web App

The interface of Formula Strategy Sim: Next.js 15, React 19, TypeScript, Tailwind CSS and zustand. Charts and the track map are drawn with plain SVG and Canvas.

## Run
Start the API on port 8000 first (see the [main README](../../README.md)), then:

```powershell
cd apps/web
npm install
npm run dev
```

The app opens at `http://localhost:3000`. `NEXT_PUBLIC_API_URL` in `.env.local` points it to another API address.

Type check: `npx tsc --noEmit`

## Where things are
- `src/app/page.tsx`: the page, the replay clock and the tabs
- `src/components/`: one file per view or panel; `charts/` holds the race and strategy charts
- `src/lib/`: replay buffer, live car positions, running order, game mode, address bar, translations
- `src/store/useRaceStore.ts`: shared state
- `src/types/api.ts`: types of the API answers
- `src/styles/tokens.css`: colours and other design tokens

Every text shown to the user exists in Turkish and English: `pick(tr, en)` from `src/lib/i18n.ts`.
