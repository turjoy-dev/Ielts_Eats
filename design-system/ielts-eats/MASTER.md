# IELTS Eats design system

The tokens live in `apps/web/src/app/globals.css`. If this file and the code disagree, the code is right.

## Idea
IELTS has four skills. A tiffin carrier has four stacked tiers. Each skill owns one tier and one enamel colour, and a tier fills as the band score rises. The tiffin on the dashboard (`src/components/Tiffin.tsx`) is the one showpiece. Everything around it stays quiet steel.

## Colour
The world is a brass tiffin on a porcelain table, with peacock teal behind it.

| Role | Token | Value |
| --- | --- | --- |
| Page | `slate-50` | `#f4f5f2` |
| Text | `slate-900` | `#141d1a` |
| Secondary text | `slate-600` | `#47524c` |
| Primary action, selected state | `indigo-600` (peacock) | `#0f6470` |
| Sidebar, dark panels | `indigo-950` / `indigo-900` | `#062429` / `#0b363d` |
| "You are here", tiffin metal | `brass-300` | `#ddb865` |
| Listening | `--skill-listening` | `#e2a12c` |
| Reading | `--skill-reading` | `#4c9230` |
| Writing | `--skill-writing` | `#3553a4` |
| Speaking | `--skill-speaking` | `#c6412f` |

- The Tailwind colour names are kept but remapped: `indigo`, `violet`, `sky`, `blue` and `purple` are all peacock, `orange` is marigold and `red` is vermilion.
- A skill colour always means that skill. Import it from `src/lib/skills.ts`.
- Text lighter than `slate-500` fails contrast on white. Do not use it for words.
- The only gradient is the light on the brass tiffin.

## Type
- Anek Latin and Anek Bangla, self-hosted so the app works offline. One family for both scripts.
- Page titles 30px, dashboard headline 48px (36px on phones), body 16px, smallest text 13px.
- Sentence case everywhere. No all-caps labels.

## Shape
Controls 8 to 10px radius, cards 14px. Cards have a border and no shadow. Shadows are only for things that float, such as menus.

## Motion
- `src/components/PageMotion.tsx` gives every page its entrance: blocks rise in a short stagger and reveal on scroll. It leaves no transform behind, so menus and sticky headers keep working.
- Global CSS adds press feedback, menus that pop from their button, progress fills that grow and icons that tilt on hover.
- The tiffin stacks itself once (Anime.js). The sidebar highlight and phone menu use Motion, charts use Bklit.
- Animate transform and opacity only. All of it turns off under `prefers-reduced-motion`.

## Words
Name things the way a learner would: "Listening", "Mistakes", "Submit test". Do not mention databases, engines or model internals. An empty screen says what to do next.
