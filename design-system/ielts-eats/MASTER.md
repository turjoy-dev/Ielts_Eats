# IELTS Eats design system

The tokens live in `apps/web/src/app/globals.css`. If this file and the code disagree, the code is right.

## Idea
IELTS has four skills. A tiffin carrier has four stacked tiers. Each skill owns one tier and one enamel colour, and a tier fills as the band score rises. The tiffin on the dashboard (`src/components/Tiffin.tsx`) is the one showpiece. Everything around it stays quiet steel.

## Colour
| Role | Token | Value |
| --- | --- | --- |
| Page | `slate-50` | `#f4f6f7` |
| Text | `slate-900` | `#151e27` |
| Secondary text | `slate-600` | `#47535d` |
| Border | `slate-200` | `#dae0e4` |
| Primary action, selected state | `indigo-600` | `#1a4fa3` |
| Listening | `--skill-listening` | `#e9a820` |
| Reading | `--skill-reading` | `#35884d` |
| Writing | `--skill-writing` | `#1a4fa3` |
| Speaking | `--skill-speaking` | `#c8443a` |

- The Tailwind colour names are kept but remapped. `violet`, `sky`, `blue` and `purple` all resolve to cobalt, `orange` to mustard and `red` to chilli.
- A skill colour always means that skill. Import it from `src/lib/skills.ts`; do not pick a new one.
- Text lighter than `slate-500` fails contrast on white. Do not use it for words.
- No gradients, glows or glass. The steel on the tiffin is the only exception.

## Type
- Anek Latin and Anek Bangla, self-hosted so the app works offline. One family for both scripts.
- Page titles 30px, dashboard headline 48px (36px on phones), body 16px, smallest text 13px.
- Sentence case everywhere. No all-caps labels.

## Shape
Controls 8 to 10px radius, cards 14px. Cards have a border and no shadow. Shadows are only for things that float, such as menus.

## Motion
- One load animation: the tiffin stacks and fills (Anime.js).
- Other motion answers an action: the sidebar highlight and phone menu (Motion), charts (Bklit).
- Use one animation library per component. Animate transform and opacity only. Turn it off under `prefers-reduced-motion`.

## Words
Name things the way a learner would: "Listening", "Mistakes", "Submit test". Do not mention databases, engines or model internals. An empty screen says what to do next.
